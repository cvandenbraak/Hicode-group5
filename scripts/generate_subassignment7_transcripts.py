"""Generate live Happy Path & Repair Path transcripts for Sub-assignment 7.

Runs real multi-turn conversations against the running SettleNL Flask/Rasa
server (http://localhost:3000) and saves formatted Markdown transcripts to
docs/subassignment7_transcripts.md for inclusion in the Sub-assignment 7 report.

Usage:
    python scripts/generate_subassignment7_transcripts.py
"""

from __future__ import annotations

import json
import urllib.request
import uuid
from pathlib import Path
from typing import Dict, List, Tuple

ROOT = Path(__file__).resolve().parent.parent
OUT_PATH = ROOT / "docs" / "subassignment7_transcripts.md"
API_URL = "http://localhost:3000/api/send_message"


def run_live_session(turns: List[str]) -> List[Tuple[str, List[str]]]:
    sid = "sub7_" + uuid.uuid4().hex[:8]
    history: List[Tuple[str, List[str]]] = []
    for user_msg in turns:
        req = urllib.request.Request(
            API_URL,
            data=json.dumps(
                {
                    "sender_id": sid,
                    "message": user_msg,
                    "context": {"session_id": sid},
                }
            ).encode("utf-8"),
            headers={"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(req, timeout=30) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        bot_texts = [m.get("text", "").strip() for m in data.get("messages", []) if m.get("text")]
        history.append((user_msg, bot_texts))
    return history


SCENARIOS: List[Tuple[str, str, List[str]]] = [
    (
        "Happy Path 1 — Moving to NL (Permit & BRP Registration, Dialogue 1)",
        "Demonstrates EU status, nationality capture, stay duration branching, and Nijmegen registration guide.",
        [
            "Moving to the NL, do I need a permit?",
            "Yes",
            "Italy",
            "Longer than 4 months",
            "Yes, Nijmegen",
            "No, that's all",
        ],
    ),
    (
        "Happy Path 2 — Official Letter Term, Tax Fairness & Pasted Letter (Dialogue 2)",
        "Demonstrates explaining 'aanslag gemeentelijke belastingen', answering waste tax fairness, pasting a letter, and polite closing.",
        [
            "I got a letter with 'aanslag gemeentelijke belastingen', what does that mean?",
            "Is waste tax the same for everyone?",
            "Ah now it's clear thnx",
            "Yes",
            "Here is my letter: Gemeente Nijmegen Aanslag gemeentelijke belastingen € 312,00 en rioolheffing € 184,50 Vervaldatum 31-03-2026",
            "No, that's all",
        ],
    ),
    (
        "Happy Path 3 — Housing Issue Referral to Municipality (Dialogue 4)",
        "Demonstrates routing an employer-housing complaint in Huissen to Lingewaard's Meldpunt Goed Verhuurderschap instead of the police.",
        [
            "I live in employer housing in Huissen. €120/week is deducted, and the room is overcrowded. Can I report this to police?",
            "No, I'll look at the website myself",
            "No, that's all",
        ],
    ),
    (
        "Repair Path 1 — Typo Tolerance & Conceptual Suggestion Confirmation",
        "Demonstrates fuzzy matching ('afvalstofenhefing') and conceptual suggestion confirmation ('underground container card' -> 'afvalpas').",
        [
            "What does 'afvalstofenhefing' mean?",
            "What is an underground container card?",
            "Yes, that one",
        ],
    ),
    (
        "Repair Path 2 — Mid-Flow Clarification & Wrong-Answer Recovery",
        "Demonstrates interrupting a slot question with 'Why do you need to know...', recovering from a wrong EU answer via nationality, and declining the guide.",
        [
            "Moving to the NL, do I need a permit?",
            "Why do you need to know if I'm an EU citizen?",
            "No",
            "Italy",
            "Longer than 4 months",
            "No thanks",
        ],
    ),
    (
        "Repair Path 3 — Safety Boundary (Refusing DigiD Credentials) & Out-of-Scope",
        "Demonstrates refusing DigiD credentials mid-move inquiry, declining guidance politely, and explaining scope on an out-of-scope question.",
        [
            "Can you report my move for me? I can give you my DigiD login info.",
            "No thanks",
            "Where can I buy a used bicycle?",
        ],
    ),
    (
        "Repair Path 4 — Unknown Term Retries, Gibberish Rephrase & Municipal Referrals",
        "Demonstrates handling >2 unrecognised terms (referring to sender) and repeated gibberish inputs (rephrase -> referral).",
        [
            "???",
            "asdf",
            "blabla",
            "What does 'qwertyuiop' mean?",
            "zxcvbnm",
            "mnbvcxz",
        ],
    ),
]


def main() -> None:
    sections: List[str] = [
        "# Sub-assignment 7 — Live Happy & Repair Path Transcripts\n",
        "Generated directly against the live SettleNL Rasa Pro + Flask server (`http://localhost:3000`).\n",
    ]
    for title, desc, turns in SCENARIOS:
        print(f"Running: {title}...")
        history = run_live_session(turns)
        sections.append(f"## {title}\n")
        sections.append(f"_{desc}_\n")
        sections.append("```text")
        for user_msg, bot_texts in history:
            sections.append(f"User: {user_msg}")
            for b in bot_texts:
                sections.append(f"Bot : {b}")
        sections.append("```\n")

    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUT_PATH.write_text("\n".join(sections), encoding="utf-8")
    print(f"Wrote {OUT_PATH}")


if __name__ == "__main__":
    main()
