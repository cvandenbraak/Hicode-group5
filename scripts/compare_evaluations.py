"""Export simulated persona transcripts and compare them with real pilot transcripts.

Supports the Sub-assignment 6 feedback on mitigating simulated-user bias by
inspecting realism and systematically comparing simulated interactions against
real December 2 pilot participant transcripts exported from the SettleNL UI.

Usage:
    python scripts/compare_evaluations.py --export-simulated
    python scripts/compare_evaluations.py
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Set

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tests.calm_simulator import CalmSimulator  # noqa: E402
from tests.test_personas import TestRealisticPersonas  # noqa: E402

SIM_DIR = ROOT / "evaluations" / "simulated"
PILOT_DIR = ROOT / "evaluations" / "pilot"


def _run_and_capture_personas() -> Dict[str, List[Dict[str, str]]]:
    """Run every persona test while capturing its full transcript."""
    captured: Dict[str, List[Dict[str, str]]] = {}
    orig_maybe_print = TestRealisticPersonas._maybe_print

    def _capturing_hook(self, title: str, sim: CalmSimulator, audit: dict) -> None:
        slug = re.sub(r"[^a-z0-9]+", "_", title.lower()).strip("_")
        captured[slug] = [
            {"sender": role, "text": text} for role, text in sim.transcript
        ]
        orig_maybe_print(self, title, sim, audit)

    TestRealisticPersonas._maybe_print = _capturing_hook
    try:
        for name in sorted(dir(TestRealisticPersonas)):
            if name.startswith("test_"):
                case = TestRealisticPersonas(name)
                getattr(case, name)()
    finally:
        TestRealisticPersonas._maybe_print = orig_maybe_print
    return captured


def export_simulated_transcripts(out_dir: Path = SIM_DIR) -> List[Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    captured = _run_and_capture_personas()
    written: List[Path] = []
    for slug, messages in captured.items():
        path = out_dir / f"{slug}.json"
        payload = {
            "source": "simulated_persona",
            "session_id": f"sim_{slug}",
            "messages": messages,
        }
        path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
        written.append(path)
    return written


def _load_transcripts(directory: Path) -> List[Dict[str, Any]]:
    if not directory.exists():
        return []
    records = []
    for path in sorted(directory.glob("*.json")):
        records.append(json.loads(path.read_text(encoding="utf-8")))
    return records


def _tokens(text: str) -> List[str]:
    return re.findall(r"[a-z0-9']+", text.lower())


def summarize_group(label: str, records: List[Dict[str, Any]]) -> Dict[str, Any]:
    if not records:
        return {"label": label, "sessions": 0}

    user_msgs: List[str] = []
    bot_msgs: List[str] = []
    rephrase_hits = 0
    unknown_term_hits = 0
    referral_hits = 0
    scope_hits = 0
    vocab: Set[str] = set()

    for rec in records:
        for msg in rec.get("messages", []):
            sender = msg.get("sender")
            text = msg.get("text", "")
            if sender == "user":
                user_msgs.append(text)
                vocab.update(_tokens(text))
            elif sender == "bot":
                bot_msgs.append(text)
                low = text.lower()
                if "could you rephrase" in low:
                    rephrase_hits += 1
                if "didn't recognise that term" in low:
                    unknown_term_hits += 1
                if "having trouble understanding" in low or "still don't recognise" in low:
                    referral_hits += 1
                if "can't help with that specific request" in low:
                    scope_hits += 1

    avg_turns = len(user_msgs) / len(records)
    avg_words = (
        sum(len(_tokens(m)) for m in user_msgs) / len(user_msgs) if user_msgs else 0.0
    )
    return {
        "label": label,
        "sessions": len(records),
        "user_turns": len(user_msgs),
        "avg_turns_per_session": round(avg_turns, 2),
        "avg_user_words": round(avg_words, 2),
        "user_vocab": vocab,
        "rephrase_prompts": rephrase_hits,
        "unknown_term_prompts": unknown_term_hits,
        "referrals": referral_hits,
        "out_of_scope_hits": scope_hits,
    }


def print_comparison(sim_stats: Dict[str, Any], pilot_stats: Dict[str, Any]) -> None:
    print("=== SettleNL Evaluation Comparison (Simulated vs. Pilot Study) ===")
    for st in (sim_stats, pilot_stats):
        if st["sessions"] == 0:
            print(f"\n[{st['label']}] No transcripts found.")
            continue
        print(
            f"\n[{st['label']}] sessions={st['sessions']}, "
            f"user_turns={st['user_turns']}, "
            f"avg_turns/session={st['avg_turns_per_session']}, "
            f"avg_words/user_turn={st['avg_user_words']}, "
            f"unique_user_words={len(st['user_vocab'])}"
        )
        print(
            f"  rephrase_prompts={st['rephrase_prompts']}, "
            f"unknown_term_prompts={st['unknown_term_prompts']}, "
            f"referrals={st['referrals']}, "
            f"out_of_scope_hits={st['out_of_scope_hits']}"
        )

    if sim_stats["sessions"] > 0 and pilot_stats["sessions"] > 0:
        sim_v = sim_stats["user_vocab"]
        pil_v = pilot_stats["user_vocab"]
        overlap = sorted(sim_v & pil_v)
        pilot_only = sorted(pil_v - sim_v)
        sim_only = sorted(sim_v - pil_v)
        jaccard = len(overlap) / max(1, len(sim_v | pil_v))
        print("\n--- Overlap & Divergence ---")
        print(f"Vocabulary Jaccard similarity: {jaccard:.2f}")
        print(f"Shared words ({len(overlap)}): {', '.join(overlap[:25])}")
        print(f"Pilot-only words ({len(pilot_only)}): {', '.join(pilot_only[:25])}")
        print(f"Simulated-only words ({len(sim_only)}): {', '.join(sim_only[:25])}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--export-simulated",
        action="store_true",
        help="Regenerate evaluations/simulated/*.json from tests/test_personas.py",
    )
    args = parser.parse_args()

    if args.export_simulated or not list(SIM_DIR.glob("*.json")):
        written = export_simulated_transcripts()
        print(f"Exported {len(written)} simulated transcripts to {SIM_DIR}")

    sim_records = _load_transcripts(SIM_DIR)
    pilot_records = _load_transcripts(PILOT_DIR)
    print_comparison(
        summarize_group("Simulated Personas", sim_records),
        summarize_group("Pilot Participants", pilot_records),
    )


if __name__ == "__main__":
    main()
