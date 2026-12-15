"""Unit tests for SettleNL hybrid multimodal screenshot analysis."""

from __future__ import annotations

import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import app as flask_app
import multimodal


def _load_font(size: int = 28):
    for candidate in (
        "/System/Library/Fonts/Helvetica.ttc",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
    ):
        try:
            return ImageFont.truetype(candidate, size)
        except Exception:
            continue
    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        return ImageFont.load_default()


def _make_letter_image(lines: list[str]) -> bytes:
    img = Image.new("RGB", (900, 420), color=(255, 255, 255))
    draw = ImageDraw.Draw(img)
    font = _load_font(28)
    y = 30
    for line in lines:
        draw.text((35, y), line, fill=(15, 23, 42), font=font)
        y += 46
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


class TestMultimodal(unittest.TestCase):
    def test_build_rasa_message_variants(self):
        self.assertEqual(
            multimodal.build_rasa_message_from_ocr("", "aanslag gemeentelijke belastingen"),
            "What does 'aanslag gemeentelijke belastingen' mean?",
        )
        letter_msg = multimodal.build_rasa_message_from_ocr(
            "Explain this",
            "Gemeente Nijmegen\nAanslag gemeentelijke belastingen\nAfvalstoffenheffing € 312,00",
        )
        self.assertTrue(letter_msg.startswith("Here is my letter:\n"))

        q_msg = multimodal.build_rasa_message_from_ocr(
            "Do I have to pay this as a tenant?",
            "Rioolheffing € 145,00\nVervaldatum 31-03-2026",
        )
        self.assertTrue(q_msg.startswith("Do I have to pay this as a tenant?"))
        self.assertIn("Rioolheffing", q_msg)

        # Long full-page OCR text (> 2000 chars) must stay under Rasa's 420-char limit
        long_text = "\n".join(
            [f"Extra boilerplate paragraph line {i} with general text." for i in range(40)]
            + [
                "Gemeente Nijmegen",
                "Afvalstoffenheffing: € 312,00",
                "Vervaldatum: 31-03-2026",
            ]
        )
        condensed_msg = multimodal.build_rasa_message_from_ocr("", long_text)
        self.assertLessEqual(len(condensed_msg), multimodal.MAX_RASA_MESSAGE_CHARS)
        self.assertIn("Afvalstoffenheffing", condensed_msg)

        condensed_q = multimodal.build_rasa_message_from_ocr(
            "Is waste tax the same for everyone?", long_text
        )
        self.assertLessEqual(len(condensed_q), multimodal.MAX_RASA_MESSAGE_CHARS)
        self.assertTrue(condensed_q.startswith("Is waste tax the same for everyone?"))

    def test_local_ocr_reads_dutch_letter(self):
        env_patch = {
            "GEMINI_API_KEY": "",
            "GOOGLE_API_KEY": "",
            "OPENAI_API_KEY": "",
            "VISION_PROVIDER": "auto",
        }
        with patch.dict(os.environ, env_patch, clear=False):
            status = multimodal.get_multimodal_status()
            if not status["available"]:
                self.skipTest("No local OCR engine (macOS Vision or Tesseract) installed on this host")
            with tempfile.TemporaryDirectory() as tmpdir:
                tmp_path = Path(tmpdir)
                with patch.object(multimodal, "OCR_CACHE_DIR", tmp_path), patch.object(
                    multimodal, "OCR_BINARY_PATH", tmp_path / "macos_vision_ocr"
                ):
                    png = _make_letter_image([
                        "Gemeente Nijmegen",
                        "Aanslag gemeentelijke belastingen 2026",
                        "Afvalstoffenheffing: EUR 312,00",
                        "Rioolheffing: EUR 145,00",
                        "Vervaldatum: 31-03-2026",
                    ])
                    result = multimodal.analyze_screenshot(png, user_message="")
                    self.assertEqual(result["mode"], "local_ocr")
                    self.assertIn(result["provider"], {"macos_vision", "tesseract"})
                    text_lower = result["extracted_text"].lower()
                    self.assertIn("nijmegen", text_lower)
                    self.assertIn("afvalstoffenheffing", text_lower)
                    self.assertIn("rioolheffing", text_lower)
                    self.assertIn("31-03-2026", text_lower)

    def test_analyze_screenshot_despaces_ocr_text(self):
        env_patch = {
            "GEMINI_API_KEY": "",
            "GOOGLE_API_KEY": "",
            "OPENAI_API_KEY": "",
            "VISION_PROVIDER": "auto",
        }
        png = _make_letter_image(["Test"])
        spaced_ocr = "G e m e e n t e  N i j m e g e n\nRioolheffing EUR 1 6 8,00"
        with patch.dict(os.environ, env_patch, clear=False):
            with patch("multimodal.run_local_ocr", return_value=(spaced_ocr, "tesseract")):
                result = multimodal.analyze_screenshot(png, user_message="")
                self.assertIn("Gemeente Nijmegen", result["extracted_text"])
                self.assertIn("EUR 168,00", result["extracted_text"])

    def test_vision_llm_gemini_path(self):
        env_patch = {
            "GEMINI_API_KEY": "test-key",
            "OPENAI_API_KEY": "",
            "VISION_PROVIDER": "auto",
        }
        fake_resp = MagicMock()
        fake_resp.raise_for_status.return_value = None
        fake_resp.json.return_value = {
            "candidates": [
                {
                    "content": {
                        "parts": [
                            {
                                "text": json.dumps(
                                    {
                                        "answer": "This is your annual municipal tax bill from Gemeente Nijmegen.",
                                        "extracted_text": "Aanslag gemeentelijke belastingen",
                                    }
                                )
                            }
                        ]
                    }
                }
            ]
        }

        png = _make_letter_image(["Aanslag gemeentelijke belastingen"])
        with patch.dict(os.environ, env_patch, clear=False):
            with patch("multimodal.requests.post", return_value=fake_resp) as mock_post:
                result = multimodal.analyze_screenshot(png, user_message="What is this?")
                self.assertTrue(mock_post.called)
                self.assertEqual(result["mode"], "vision_llm")
                self.assertEqual(result["provider"], "gemini")
                self.assertIn("municipal tax bill", result["direct_answer"])
                self.assertEqual(
                    result["extracted_text"], "Aanslag gemeentelijke belastingen"
                )

    def test_vision_llm_error_falls_back_to_local_ocr(self):
        env_patch = {
            "OPENAI_API_KEY": "bad-key",
            "GEMINI_API_KEY": "",
            "GOOGLE_API_KEY": "",
            "VISION_PROVIDER": "auto",
        }
        png = _make_letter_image(["Gemeente Nijmegen", "Afvalstoffenheffing 2026"])
        with patch.dict(os.environ, env_patch, clear=False):
            with patch("multimodal.requests.post", side_effect=RuntimeError("API down")):
                with patch("multimodal.run_local_ocr", return_value=("Gemeente Nijmegen\nAfvalstoffenheffing 2026", "tesseract")):
                    result = multimodal.analyze_screenshot(png, user_message="")
                    self.assertEqual(result["mode"], "local_ocr")
                    self.assertIn("afvalstoffenheffing", result["extracted_text"].lower())

    def test_gemini_uses_header_not_query_param(self):
        env_patch = {"GEMINI_API_KEY": "secret-test-key", "OPENAI_API_KEY": "", "VISION_PROVIDER": "gemini"}
        fake_resp = MagicMock()
        fake_resp.raise_for_status.return_value = None
        fake_resp.json.return_value = {
            "candidates": [{"content": {"parts": [{"text": json.dumps({"answer": "OK", "extracted_text": "BRP"})}]}}]
        }
        png = _make_letter_image(["BRP"])
        with patch.dict(os.environ, env_patch, clear=False):
            with patch("multimodal.requests.post", return_value=fake_resp) as mock_post:
                multimodal.analyze_screenshot(png, user_message="Explain")
                _, kwargs = mock_post.call_args
                self.assertNotIn("params", kwargs)
                self.assertEqual(kwargs["headers"].get("x-goog-api-key"), "secret-test-key")

    def test_flask_send_multimodal_validation(self):
        client = flask_app.app.test_client()
        resp = client.post("/api/send_multimodal", data={})
        self.assertEqual(resp.status_code, 400)

        resp = client.post(
            "/api/send_multimodal",
            data={"image": (io.BytesIO(b"not-an-image"), "bad.png")},
            content_type="multipart/form-data",
        )
        self.assertEqual(resp.status_code, 400)


if __name__ == "__main__":
    unittest.main()
