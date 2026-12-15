"""Hybrid multimodal image analysis for SettleNL.

Priority order (configurable via VISION_PROVIDER=auto|gemini|openai|ocr):
1. Vision LLM (Gemini if GEMINI_API_KEY / GOOGLE_API_KEY is set, or OpenAI if
   OPENAI_API_KEY is set) — full visual understanding of letters, forms, tables,
   screenshots of Dutch portals, etc., grounded in SettleNL's glossary.
2. Local macOS Vision OCR (Apple VNRecognizeTextRequest with nl-NL & en-US) —
   works offline with zero API keys on macOS, then hands extracted text to Rasa.
3. Optional Tesseract CLI fallback on non-macOS systems if installed.
"""

from __future__ import annotations

import base64
import io
import json
import logging
import os
import platform
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import requests
from PIL import Image, ImageOps

logger = logging.getLogger(__name__)

BASE_DIR = Path(__file__).resolve().parent
GLOSSARY_PATH = BASE_DIR / "data" / "glossary.json"
OCR_CACHE_DIR = BASE_DIR / ".rasa"
OCR_BINARY_PATH = OCR_CACHE_DIR / "macos_vision_ocr"

MAX_IMAGE_BYTES = 10 * 1024 * 1024  # 10 MB
MAX_IMAGE_DIM = 2048
# Rasa's hosted tutorial-llm rejects messages longer than 420 characters.
MAX_RASA_MESSAGE_CHARS = 380

SWIFT_OCR_SOURCE = r"""
import Foundation
import Vision
import AppKit

guard CommandLine.arguments.count > 1 else {
    fputs("Usage: macos_vision_ocr <image_path>\n", stderr)
    exit(2)
}

let imagePath = CommandLine.arguments[1]
guard let nsImage = NSImage(contentsOfFile: imagePath) else {
    fputs("Failed to load image\n", stderr)
    exit(1)
}

var rect = NSRect(origin: .zero, size: nsImage.size)
guard let cgImage = nsImage.cgImage(forProposedRect: &rect, context: nil, hints: nil) else {
    fputs("Failed to convert image to CGImage\n", stderr)
    exit(1)
}

let semaphore = DispatchSemaphore(value: 0)
var extractedLines: [String] = []
var ocrError: Error?

let request = VNRecognizeTextRequest { req, err in
    if let err = err {
        ocrError = err
        semaphore.signal()
        return
    }
    if let observations = req.results as? [VNRecognizedTextObservation] {
        // Vision returns top-to-bottom already, but sort explicitly by y (desc) then x (asc)
        // for cleaner multi-column reading order.
        let sorted = observations.sorted { a, b in
            let ay = a.boundingBox.origin.y
            let by = b.boundingBox.origin.y
            if abs(ay - by) > 0.015 {
                return ay > by
            }
            return a.boundingBox.origin.x < b.boundingBox.origin.x
        }
        for obs in sorted {
            if let top = obs.topCandidates(1).first {
                let text = top.string.trimmingCharacters(in: .whitespacesAndNewlines)
                if !text.isEmpty {
                    extractedLines.append(text)
                }
            }
        }
    }
    semaphore.signal()
}

request.recognitionLevel = .accurate
request.usesLanguageCorrection = true
request.recognitionLanguages = ["nl-NL", "en-US"]

let handler = VNImageRequestHandler(cgImage: cgImage, options: [:])
do {
    try handler.perform([request])
    semaphore.wait()
} catch {
    fputs("Vision request failed: \(error.localizedDescription)\n", stderr)
    exit(1)
}

if let err = ocrError {
    fputs("OCR error: \(err.localizedDescription)\n", stderr)
    exit(1)
}

print(extractedLines.joined(separator: "\n"))
"""


def _load_glossary() -> Dict[str, Dict[str, Any]]:
    try:
        with open(GLOSSARY_PATH, "r", encoding="utf-8") as fh:
            return json.load(fh)
    except Exception as exc:
        logger.warning("Could not load glossary for multimodal context: %s", exc)
        return {}


def get_multimodal_status() -> Dict[str, Any]:
    """Return which multimodal backend is currently active."""
    pref = os.environ.get("VISION_PROVIDER", "auto").strip().lower()
    gemini_key = os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")
    openai_key = os.environ.get("OPENAI_API_KEY")

    if pref in ("auto", "gemini") and gemini_key:
        return {
            "available": True,
            "mode": "vision_llm",
            "provider": "gemini",
            "label": "Gemini Vision",
        }
    if pref in ("auto", "openai") and openai_key:
        return {
            "available": True,
            "mode": "vision_llm",
            "provider": "openai",
            "label": "OpenAI Vision",
        }
    if platform.system() == "Darwin" and shutil.which("swiftc"):
        return {
            "available": True,
            "mode": "local_ocr",
            "provider": "macos_vision",
            "label": "Local macOS OCR",
        }
    if shutil.which("tesseract"):
        return {
            "available": True,
            "mode": "local_ocr",
            "provider": "tesseract",
            "label": "Local Tesseract OCR",
        }
    return {
        "available": False,
        "mode": "none",
        "provider": None,
        "label": "Not configured",
    }


def normalize_image(raw_bytes: bytes) -> Tuple[bytes, str, Tuple[int, int]]:
    """Validate, orient, resize if huge, and return normalized PNG bytes + mime + size."""
    if not raw_bytes:
        raise ValueError("Uploaded image is empty.")
    if len(raw_bytes) > MAX_IMAGE_BYTES:
        raise ValueError("Image is too large (maximum 10 MB).")

    try:
        with Image.open(io.BytesIO(raw_bytes)) as img:
            img = ImageOps.exif_transpose(img)
            if img.mode not in ("RGB", "RGBA"):
                img = img.convert("RGB")
            if max(img.size) > MAX_IMAGE_DIM:
                img.thumbnail((MAX_IMAGE_DIM, MAX_IMAGE_DIM), Image.Resampling.LANCZOS)
            size = img.size
            out = io.BytesIO()
            img.save(out, format="PNG", optimize=True)
            return out.getvalue(), "image/png", size
    except Exception as exc:
        raise ValueError(f"Could not read image file: {exc}") from exc


def _ensure_macos_ocr_binary() -> Path:
    """Compile the tiny Swift Vision OCR helper once and cache it in .rasa/."""
    if OCR_BINARY_PATH.exists() and os.access(OCR_BINARY_PATH, os.X_OK):
        return OCR_BINARY_PATH

    swiftc = shutil.which("swiftc")
    if not swiftc:
        raise RuntimeError("Swift compiler not available on this Mac.")

    OCR_CACHE_DIR.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        mode="w", suffix=".swift", delete=False, encoding="utf-8"
    ) as src_file:
        src_file.write(SWIFT_OCR_SOURCE)
        src_path = Path(src_file.name)

    tmp_bin = OCR_CACHE_DIR / f"macos_vision_ocr.{os.getpid()}.tmp"
    try:
        logger.info("Compiling local macOS Vision OCR helper...")
        proc = subprocess.run(
            [swiftc, str(src_path), "-o", str(tmp_bin)],
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
        )
        if proc.returncode != 0:
            raise RuntimeError(f"Failed to compile macOS OCR helper: {proc.stderr.strip()}")
        tmp_bin.replace(OCR_BINARY_PATH)
        return OCR_BINARY_PATH
    finally:
        src_path.unlink(missing_ok=True)
        if tmp_bin.exists():
            tmp_bin.unlink(missing_ok=True)


def run_local_ocr(png_bytes: bytes) -> Tuple[str, str]:
    """Extract text locally using macOS Vision (or Tesseract fallback).

    Returns (extracted_text, provider_name).
    """
    with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as tmp_img:
        tmp_img.write(png_bytes)
        img_path = Path(tmp_img.name)

    try:
        if platform.system() == "Darwin" and shutil.which("swiftc"):
            binary = _ensure_macos_ocr_binary()
            proc = subprocess.run(
                [str(binary), str(img_path)],
                capture_output=True,
                text=True,
                timeout=30,
                check=False,
            )
            if proc.returncode != 0:
                raise RuntimeError(f"macOS Vision OCR failed: {proc.stderr.strip()}")
            return proc.stdout.strip(), "macos_vision"

        tesseract = shutil.which("tesseract")
        if tesseract:
            proc = subprocess.run(
                [tesseract, str(img_path), "stdout", "-l", "nld+eng"],
                capture_output=True,
                text=True,
                timeout=30,
                check=False,
            )
            if proc.returncode != 0:
                # Fallback to default English if Dutch language pack isn't installed
                proc = subprocess.run(
                    [tesseract, str(img_path), "stdout"],
                    capture_output=True,
                    text=True,
                    timeout=30,
                    check=False,
                )
            if proc.returncode != 0:
                raise RuntimeError(f"Tesseract OCR failed: {proc.stderr.strip()}")
            return proc.stdout.strip(), "tesseract"

        raise RuntimeError(
            "No local OCR engine available and no GEMINI_API_KEY or OPENAI_API_KEY is configured."
        )
    finally:
        img_path.unlink(missing_ok=True)


def _build_vision_system_prompt() -> str:
    glossary = _load_glossary()
    glossary_lines: List[str] = []
    for key, entry in glossary.items():
        expl = entry.get("explanation", "")
        if expl:
            glossary_lines.append(f"- {key}: {expl}")
    glossary_block = "\n".join(glossary_lines)

    return (
        "You are SettleNL, a helpful, practical assistant for international newcomers living in "
        "or moving to the Netherlands. You help with Dutch official letters, municipal/local taxes, "
        "BRP/RNI registration, residence permits (IND), DigiD, and housing/landlord issues.\n\n"
        "The user uploaded a screenshot or photo (for example, a Dutch letter, tax bill, "
        "municipality webpage, DigiD screen, or housing message).\n"
        "Instructions:\n"
        "1. Carefully inspect the image — including Dutch text, headings, amounts, deadlines, "
        "sender logos/names, buttons, and layout.\n"
        "2. Answer the user's question directly in clear, plain English. If they didn't ask a "
        "specific question, explain what the screenshot/document is, summarize the key points "
        "(sender, official Dutch terms in English, amounts, deadlines/action required), and give "
        "safe next steps.\n"
        "3. Safety rules: NEVER ask the user to share DigiD usernames/passwords, SMS codes, or "
        "full BSN numbers. Note clearly that you can explain official terms and general rules, "
        "but cannot legally verify personal amounts or account-specific decisions.\n"
        "4. If the screenshot is clearly unrelated to living/settling in the Netherlands, politely "
        "note what you see briefly and mention what SettleNL specializes in.\n"
        "5. Respond as a JSON object with keys:\n"
        '   - "answer": string (markdown formatted, concise and easy to scan with bullet points)\n'
        '   - "extracted_text": string (short transcription of the key visible text, max ~600 chars)\n\n'
        f"Verified SettleNL glossary references:\n{glossary_block}"
    )


def _parse_vision_json(raw_text: str) -> Tuple[str, str]:
    text = (raw_text or "").strip()
    if text.startswith("```"):
        # Strip markdown code fences if the model wrapped JSON
        lines = text.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        text = "\n".join(lines).strip()
    try:
        parsed = json.loads(text)
        if isinstance(parsed, dict) and parsed.get("answer"):
            return str(parsed["answer"]).strip(), str(parsed.get("extracted_text", "")).strip()
    except json.JSONDecodeError:
        pass
    return text, ""


def _call_gemini_vision(png_bytes: bytes, user_message: str) -> Tuple[str, str]:
    api_key = os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")
    model = os.environ.get("GEMINI_VISION_MODEL", "gemini-2.5-flash")
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"

    prompt = (
        f"User question: {user_message}"
        if user_message
        else "Please explain this screenshot/document and what I should know or do next."
    )
    payload = {
        "system_instruction": {"parts": [{"text": _build_vision_system_prompt()}]},
        "contents": [
            {
                "parts": [
                    {"text": prompt},
                    {
                        "inline_data": {
                            "mime_type": "image/png",
                            "data": base64.b64encode(png_bytes).decode("ascii"),
                        }
                    },
                ]
            }
        ],
        "generationConfig": {
            "temperature": 0.2,
            "responseMimeType": "application/json",
        },
    }
    resp = requests.post(
        url,
        headers={"x-goog-api-key": api_key, "Content-Type": "application/json"},
        json=payload,
        timeout=45,
    )
    resp.raise_for_status()
    data = resp.json()
    candidates = data.get("candidates") or []
    parts = (candidates[0].get("content", {}).get("parts") or []) if candidates else []
    raw_text = "".join(p.get("text", "") for p in parts if isinstance(p, dict))
    if not raw_text.strip():
        raise RuntimeError("Gemini returned an empty response.")
    return _parse_vision_json(raw_text)


def _call_openai_vision(png_bytes: bytes, user_message: str) -> Tuple[str, str]:
    api_key = os.environ.get("OPENAI_API_KEY")
    model = os.environ.get("OPENAI_VISION_MODEL", "gpt-4o-mini")
    b64_img = base64.b64encode(png_bytes).decode("ascii")
    prompt = (
        f"User question: {user_message}"
        if user_message
        else "Please explain this screenshot/document and what I should know or do next."
    )
    payload = {
        "model": model,
        "temperature": 0.2,
        "response_format": {"type": "json_object"},
        "messages": [
            {"role": "system", "content": _build_vision_system_prompt()},
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": prompt},
                    {
                        "type": "image_url",
                        "image_url": {"url": f"data:image/png;base64,{b64_img}"},
                    },
                ],
            },
        ],
    }
    resp = requests.post(
        "https://api.openai.com/v1/chat/completions",
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        },
        json=payload,
        timeout=45,
    )
    resp.raise_for_status()
    data = resp.json()
    choices = data.get("choices") or []
    raw_text = choices[0]["message"]["content"] if choices else ""
    if not raw_text.strip():
        raise RuntimeError("OpenAI returned an empty response.")
    return _parse_vision_json(raw_text)


GENERIC_SCREENSHOT_PHRASES = {
    "",
    "explain",
    "explain this",
    "explain this screenshot",
    "explain this image",
    "explain this letter",
    "what is this",
    "what is this?",
    "what does this say",
    "what does this say?",
    "what does this mean",
    "what does this mean?",
    "help",
    "help with this",
    "can you explain this",
    "can you explain this?",
    "read this",
    "translate this",
}


DOMAIN_HINT_WORDS = (
    "aanslag",
    "belasting",
    "afvalstoffenheffing",
    "rioolheffing",
    "ozb",
    "onroerendezaakbelasting",
    "woz",
    "waterschap",
    "zuiveringsheffing",
    "kwijtschelding",
    "betalingsregeling",
    "vervaldatum",
    "aanmaning",
    "dwangbevel",
    "bezwaar",
    "gemeente",
    "belastingdienst",
    "digid",
    "bsn",
    "brp",
    "rni",
    "ind",
    "verblijfsvergunning",
    "verhuizing",
    "huur",
    "verhuurder",
    "mijnoverheid",
    "toeslag",
    "zorgverzekering",
    "€",
    "eur",
)


def is_generic_screenshot_prompt(user_message: str) -> bool:
    clean_user = (user_message or "").strip().lower().rstrip(".!? ")
    return clean_user in {p.rstrip(".!? ") for p in GENERIC_SCREENSHOT_PHRASES}


def condense_text_for_rasa(extracted_text: str, max_chars: int = 340) -> str:
    """Select the most domain-relevant lines from OCR text while staying <= max_chars."""
    clean = " ".join((extracted_text or "").split())
    if len(clean) <= max_chars:
        return (extracted_text or "").strip()

    raw_lines = [ln.strip() for ln in (extracted_text or "").splitlines() if ln.strip()]
    if not raw_lines:
        return clean[:max_chars].rsplit(" ", 1)[0]

    glossary_keys = [k.lower() for k in _load_glossary().keys()]

    scored: List[Tuple[int, int, str]] = []
    for idx, line in enumerate(raw_lines):
        low = line.lower()
        score = 0
        if idx < 2:
            score += 2  # letter header / sender
        for key in glossary_keys:
            if key in low:
                score += 6
        for hint in DOMAIN_HINT_WORDS:
            if hint in low:
                score += 2
        if any(ch.isdigit() for ch in line):
            score += 1
        scored.append((score, idx, line))

    # Pick highest-signal lines, then restore their original reading order
    ranked = sorted(scored, key=lambda x: (-x[0], x[1]))
    chosen_indices: List[int] = []
    total_len = 0
    for _score, idx, line in ranked:
        sep = 1 if chosen_indices else 0
        if total_len + sep + len(line) <= max_chars:
            chosen_indices.append(idx)
            total_len += sep + len(line)

    if chosen_indices:
        chosen_indices.sort()
        return "\n".join(raw_lines[i] for i in chosen_indices)

    # Single very long line fallback
    return clean[: max(20, max_chars - 3)].rsplit(" ", 1)[0] + "..."


_SPACED_LINE_RE = re.compile(r"(?:\b\w\b ){3,}")


def despace_ocr(text: str) -> str:
    """Join letters that OCR read with spaces between them ("G e m e e n t e" -> "Gemeente").

    Only lines with a run of single characters are touched; gaps of 2+ spaces stay word breaks.
    """
    lines = []
    for line in (text or "").splitlines():
        if _SPACED_LINE_RE.search(line):
            chunks = re.split(r"\s{2,}", line.strip())
            fixed = []
            for chunk in chunks:
                chunk = re.sub(r"(\d) (?=\d)", r"\1", chunk)
                prev = None
                while prev != chunk:
                    prev, chunk = chunk, re.sub(r"\b([A-Za-z]) (?=[A-Za-z]\b)", r"\1", chunk)
                fixed.append(chunk)
            line = " ".join(fixed)
        # "EUR 1 6 8,00" -> "EUR 168,00"
        line = re.sub(r"\b\d(?: \d)+(?=,\d\d\b)", lambda m: m.group(0).replace(" ", ""), line)
        lines.append(_join_split_words(line))
    return "\n".join(lines)


def _ocr_vocabulary() -> set:
    try:
        from actions.knowledge import GLOSSARY
    except Exception:  # noqa: BLE001 - the vocabulary is only a nicety
        return set()
    return {w for key in GLOSSARY for w in key.lower().split() if len(w) >= 6}


_VOCAB: Optional[set] = None


def _join_split_words(line: str) -> str:
    """Re-join a known Dutch word that OCR split in two ("Rioolhef fing" -> "Rioolheffing")."""
    global _VOCAB
    if _VOCAB is None:
        _VOCAB = _ocr_vocabulary()
    tokens = line.split(" ")
    out = []
    i = 0
    while i < len(tokens):
        if i + 1 < len(tokens) and tokens[i] and tokens[i + 1] and (tokens[i] + tokens[i + 1]).lower() in _VOCAB:
            out.append(tokens[i] + tokens[i + 1])
            i += 2
        else:
            out.append(tokens[i])
            i += 1
    return " ".join(out)


def build_rasa_message_from_ocr(
    user_message: str,
    extracted_text: str,
    max_chars: int = MAX_RASA_MESSAGE_CHARS,
) -> str:
    """Turn OCR text + optional user prompt into a concise Rasa message (<= max_chars)."""
    clean_user = (user_message or "").strip()
    clean_ocr = despace_ocr((extracted_text or "").strip())
    is_generic = is_generic_screenshot_prompt(clean_user)

    if clean_user and not is_generic:
        prefix = f"{clean_user}\nScreenshot text: "
        if len(clean_user) >= max_chars - 30:
            return clean_user[:max_chars]
        remaining = max_chars - len(prefix)
        excerpt = condense_text_for_rasa(clean_ocr, max_chars=remaining)
        return (prefix + excerpt)[:max_chars]

    # Short single-phrase screenshot (e.g., cropped Dutch term) -> term lookup
    if (
        len(clean_ocr) < 60
        and "\n" not in clean_ocr
        and not any(ch.isdigit() for ch in clean_ocr)
    ):
        return f"What does '{clean_ocr}' mean?"[:max_chars]

    prefix = "Here is my letter:\n"
    excerpt = condense_text_for_rasa(clean_ocr, max_chars=max_chars - len(prefix))
    return (prefix + excerpt)[:max_chars]


def analyze_screenshot(raw_bytes: bytes, user_message: str = "") -> Dict[str, Any]:
    """Analyze an uploaded screenshot using the best available backend.

    Returns a dict with:
      - mode: "vision_llm" | "local_ocr"
      - provider: "gemini" | "openai" | "macos_vision" | "tesseract"
      - extracted_text: str
      - direct_answer: Optional[str] (populated when Vision LLM answered directly)
      - rasa_message: Optional[str] (populated when routing OCR text through Rasa)
      - image_size: [w, h]
    """
    png_bytes, _mime, size = normalize_image(raw_bytes)
    status = get_multimodal_status()

    if status["mode"] == "vision_llm":
        provider = status["provider"]
        try:
            if provider == "gemini":
                answer, extracted = _call_gemini_vision(png_bytes, user_message)
            else:
                answer, extracted = _call_openai_vision(png_bytes, user_message)
            return {
                "mode": "vision_llm",
                "provider": provider,
                "label": status["label"],
                "extracted_text": extracted,
                "direct_answer": answer,
                "rasa_message": None,
                "image_size": list(size),
            }
        except Exception as exc:
            logger.warning(
                "Vision LLM (%s) failed (%s), falling back to local OCR", provider, type(exc).__name__
            )

    # Local OCR fallback (or default when no API key is set)
    raw_ocr_text, ocr_provider = run_local_ocr(png_bytes)
    extracted_text = despace_ocr(raw_ocr_text) if raw_ocr_text else ""
    label = "Local macOS OCR" if ocr_provider == "macos_vision" else "Local Tesseract OCR"
    rasa_msg = (
        build_rasa_message_from_ocr(user_message, extracted_text)
        if extracted_text
        else None
    )
    return {
        "mode": "local_ocr",
        "provider": ocr_provider,
        "label": label,
        "extracted_text": extracted_text,
        "direct_answer": None,
        "rasa_message": rasa_msg,
        "image_size": list(size),
    }
