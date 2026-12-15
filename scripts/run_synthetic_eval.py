"""Run 100 diverse synthetic chats against the live SettleNL server and score outcomes.

Usage:
    python scripts/run_synthetic_eval.py --out evaluations/synthetic_eval_round1.json
    python scripts/run_synthetic_eval.py --suite round4 --out evaluations/synthetic_eval_round4.json
    python scripts/run_synthetic_eval.py --suite round4 --only J01,M02 --out /tmp/rerun.json
"""

from __future__ import annotations

import argparse
import concurrent.futures
import io
import json
import sys
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

import requests
from PIL import Image, ImageDraw, ImageFont

BASE_URL = "http://localhost:3000"

GLOBAL_FORBIDDEN = [
    "unset.nl",
    "in unset",
    "420 characters",
    "too long for me to process",
    "depreciation of property",
    "mortgage interest",
    "i didn't receive a proper response",
    "encountered an error processing your request",
    "from nijmegen to nijmegen",
    "from amsterdam to amsterdam",
    "from arnhem to arnhem",
    "{term_explanation}",
    "{tax_answer_text}",
    "{document}",
    "{last_municipality}",
    "{municipality_phone}",
    "{municipality_website}",
]


@dataclass
class TurnSpec:
    user: str
    must_any: List[str] = field(default_factory=list)
    must_not: List[str] = field(default_factory=list)
    screenshot_lines: Optional[List[str]] = None
    must_all: List[str] = field(default_factory=list)


@dataclass
class ChatCase:
    case_id: str
    category: str
    turns: List[TurnSpec]


def build_100_cases() -> List[ChatCase]:
    cases: List[ChatCase] = [
        # --- 1. Letters, Glossary & Screenshots (15) ---
        ChatCase("L01", "letters_glossary", [
            TurnSpec("What does 'aanslag gemeentelijke belastingen' mean?", ["municipal tax", "aanslag"]),
        ]),
        ChatCase("L02", "letters_glossary", [
            TurnSpec("What does rioolheffing mean?", ["sewer", "sewage"]),
        ]),
        ChatCase("L03", "letters_glossary", [
            TurnSpec("Explain kwijtschelding please", ["remission", "waiver", "low income"]),
        ]),
        ChatCase("L04", "letters_glossary", [
            TurnSpec("What is afvalstoeffenheffing?", ["waste", "afvalstoffenheffing"]),
        ]),
        ChatCase("L05", "letters_glossary", [
            TurnSpec("What is WOZ-beschikking gebruiker?", ["woz", "market value", "not"]),
        ]),
        ChatCase("L06", "letters_glossary", [
            TurnSpec("Why does my letter say I need to pay 313.000,00 for WOZ?", ["not", "woz", "market value"]),
        ]),
        ChatCase("L07", "letters_glossary", [
            TurnSpec("What does grondslag/waarde mean on my tax letter?", ["tax base", "not", "grondslag"]),
        ]),
        ChatCase("L08", "letters_glossary", [
            TurnSpec("Let's start with Belastingen, what does that mean?", ["taxes", "gemeentelijke", "municipal"], ["blue envelope"]),
        ]),
        ChatCase("L09", "letters_glossary", [
            TurnSpec("What does vervaldatum mean?", ["deadline", "payment"]),
        ]),
        ChatCase("L10", "letters_glossary", [
            TurnSpec("What is automatische incasso?", ["direct debit", "automatically"]),
        ]),
        ChatCase("L11", "letters_glossary", [
            TurnSpec("What does bezwaar mean in a municipal letter?", ["objection", "disagree", "6 weeks"]),
        ]),
        ChatCase("L12", "letters_glossary", [
            TurnSpec("What is an aanmaning?", ["reminder", "overdue", "fee", "aanmaning"]),
        ]),
        ChatCase("L13", "letters_glossary", [
            TurnSpec(
                "I received a letter from Gemeente Amsterdam and I am not sure what it means. What do you need so I can understand it?",
                ["screenshot", "paste", "word", "phrase"],
                ["could not recognise"],
            ),
        ]),
        ChatCase("L14", "letters_glossary", [
            TurnSpec(
                "help me with this letter",
                ["afvalstoffenheffing", "vervaldatum", "184"],
                screenshot_lines=[
                    "Gemeente Amsterdam - Aanslag gemeentelijke belastingen 2026",
                    "Afvalstoffenheffing: EUR 184,00",
                    "Vervaldatum: 30-04-2026",
                    "Kwijtschelding is mogelijk bij laag inkomen en weinig vermogen.",
                ],
            ),
            TurnSpec(
                "can you go into more detail about which actions I must take based on the letter",
                ["iban", "vervaldatum", "kwijtschelding", "bezwaar"],
                ["anything else i can help you with today?$"],
            ),
        ]),
        ChatCase("L15", "letters_glossary", [
            TurnSpec(
                "Explain this screenshot",
                ["rioolheffing", "31-03-2026"],
                screenshot_lines=[
                    "Gemeente Nijmegen - Belastingen 2026",
                    "Aanslag gemeentelijke belastingen",
                    "Rioolheffing gebruikersdeel: EUR 145,00",
                    "Afvalstoffenheffing: EUR 312,00",
                    "Uiterste betaaldatum / Vervaldatum: 31-03-2026",
                    "U kunt betalen via automatische incasso of in een keer.",
                    "Extra informatie over gemeentelijke belastingen voor inwoners van Nijmegen " * 4,
                ],
            ),
        ]),

        # --- 2. Local Taxes & Rental Taxes (15) ---
        ChatCase("T01", "taxes", [
            TurnSpec("Is waste tax the same for everyone?", ["not the same", "municipality", "household"]),
        ]),
        ChatCase("T02", "taxes", [
            TurnSpec("Who pays waste tax, landlord or tenant?", ["live at", "resident", "not the landlord", "tenant"]),
        ]),
        ChatCase("T03", "taxes", [
            TurnSpec("Who pays property tax OZB if I rent?", ["owner", "landlord", "do not pay"]),
        ]),
        ChatCase("T04", "taxes", [
            TurnSpec("What is waterschapsbelasting?", ["water authority", "waterschap", "flood", "wastewater"]),
        ]),
        ChatCase("T05", "taxes", [
            TurnSpec("How often do I have to pay water board tax?", ["once per year", "yearly", "monthly"]),
        ]),
        ChatCase("T06", "taxes", [
            TurnSpec("What are the taxes for rental housing?", ["afvalstoffenheffing", "waterschapsbelasting", "ozb"], ["belastingdienst"]),
        ]),
        ChatCase("T07", "taxes", [
            TurnSpec("Which local taxes do tenants have to pay in the Netherlands?", ["waste tax", "water board", "ozb"]),
        ]),
        ChatCase("T08", "taxes", [
            TurnSpec("Can I get tax remission if my income is low?", ["kwijtschelding", "remission", "low income"]),
        ]),
        ChatCase("T09", "taxes", [
            TurnSpec("Can I pay municipal taxes in monthly instalments?", ["automatische incasso", "monthly", "instalment", "betalingsregeling"]),
        ]),
        ChatCase("T10", "taxes", [
            TurnSpec("Is sewage tax included in aanslag gemeentelijke belastingen or separate?", ["combined", "single annual", "waterschapsbelasting"]),
        ]),
        ChatCase("T11", "taxes", [
            TurnSpec("Who pays sewage tax in the Netherlands?", ["municipality", "owner", "resident", "rioolheffing"]),
        ]),
        ChatCase("T12", "taxes", [
            TurnSpec("Tell me about waste tax", ["afvalstoffenheffing", "waste"]),
            TurnSpec("How many months once do I have to pay water tax?", ["once per year", "waterschapsbelasting", "yearly"], ["afvalstoffenheffing"]),
        ]),
        ChatCase("T13", "taxes", [
            TurnSpec("What is proprty tax?", ["ozb", "property", "woz"]),
        ]),
        ChatCase("T14", "taxes", [
            TurnSpec("How do I pay watr tax?", ["water", "waterschap", "incasso", "once per year"]),
        ]),
        ChatCase("T15", "taxes", [
            TurnSpec("Does everyone pay the same water board tax?", ["not the same", "household", "zuiveringsheffing"]),
        ]),

        # --- 3. Permits & BRP/RNI Registration (15) ---
        ChatCase("P01", "permits_registration", [
            TurnSpec("I am moving to the Netherlands", ["eu/eea", "citizen"]),
            TurnSpec("idk what's in the eu?", ["27 eu", "switzerland", "passport"], ["can't help with that"]),
            TurnSpec("sure I am from china", ["china", "non-eu", "4 months"]),
            TurnSpec("would love to live there permanently", ["residence permit", "ind", "brp"]),
            TurnSpec("I want to live in Nijmegen", ["nijmegen.nl", "14 024"]),
        ]),
        ChatCase("P02", "permits_registration", [
            TurnSpec("Moving to the NL, do I need a permit?", ["eu/eea"]),
            TurnSpec("I am from Italy", ["italy", "eu/eea", "4 months"]),
            TurnSpec("yes", ["do not need a residence permit", "brp"]),
        ]),
        ChatCase("P03", "permits_registration", [
            TurnSpec("Do I need a residence permit to move to the Netherlands?", ["eu/eea"]),
            TurnSpec("Germny", ["germany", "eu/eea"]),
            TurnSpec("3 months", ["do not need a residence permit", "rni"]),
        ]),
        ChatCase("P04", "permits_registration", [
            TurnSpec("I'm moving to the Netherlands, do I need to register?", ["eu/eea"]),
            TurnSpec("Switzerland", ["switzerland", "eu/eea"]),
            TurnSpec("2 years", ["do not need a residence permit", "brp"]),
        ]),
        ChatCase("P05", "permits_registration", [
            TurnSpec("Moving to NL for work, do I need a visa?", ["eu/eea"]),
            TurnSpec("India", ["india", "non-eu"]),
            TurnSpec("yes, 1 year", ["residence permit", "ind", "brp"]),
        ]),
        ChatCase("P06", "permits_registration", [
            TurnSpec("Do I need a permit to move to Holland?", ["eu/eea"]),
            TurnSpec("Polan", ["poland", "eu/eea"]),
            TurnSpec("no, 2 months", ["rni", "4 months or less"]),
        ]),
        ChatCase("P07", "permits_registration", [
            TurnSpec("I am moving to Netherlands and how can I get my residence permit?", ["eu/eea", "ind"]),
            TurnSpec("EU", ["which country"]),
            TurnSpec("France", ["4 months"]),
            TurnSpec("yes, longer than 2 months", ["4 months", "brp", "rni"]),
            TurnSpec("longer than 4 months", ["do not need a residence permit", "brp"]),
        ]),
        ChatCase("P08", "permits_registration", [
            TurnSpec("I'm moving from Brazil to Rotterdam for a master degree, do I need a permit?", ["brazil", "residence permit", "ind", "4 months", "eu/eea"]),
        ]),
        ChatCase("P09", "permits_registration", [
            TurnSpec("Where do I get a verblijfsvergunning?", ["ind", "ind.nl", "sponsor", "residence permit"]),
        ]),
        ChatCase("P10", "permits_registration", [
            TurnSpec("How do I get an MVV visa?", ["ind", "embassy", "mvv", "sponsor"]),
        ]),
        ChatCase("P11", "permits_registration", [
            TurnSpec("What is the BRP?", ["basisregistratie", "4 months", "municipality"], ["paste the rest of your letter"]),
        ]),
        ChatCase("P12", "permits_registration", [
            TurnSpec("How do I get a BSN number?", ["bsn", "brp", "rni", "municipality"]),
        ]),
        ChatCase("P13", "permits_registration", [
            TurnSpec("What is RNI?", ["non-resident", "4 months", "rni"]),
        ]),
        ChatCase("P14", "permits_registration", [
            TurnSpec("Moving to the Netherlands, need registration info", ["eu/eea"]),
            TurnSpec("Morroco", ["morocco", "non-eu"]),
            TurnSpec("5 months and a half", ["residence permit", "ind", "brp"]),
        ]),
        ChatCase("P15", "permits_registration", [
            TurnSpec("I am a US citizen moving to Delft for 2 years, do I need a permit?", ["united states", "residence permit", "ind", "4 months", "eu/eea"]),
        ]),

        # --- 4. DigiD Setup, Moving & Credential Safety (15) ---
        ChatCase("D01", "digid_moving", [
            TurnSpec("What is DigiD and how can I start using it?", ["digid.nl", "bsn", "activation"]),
        ]),
        ChatCase("D02", "digid_moving", [
            TurnSpec("How can I set up DigiD?", ["digid.nl", "bsn"], ["can't log in"]),
        ]),
        ChatCase("D03", "digid_moving", [
            TurnSpec("What exactly is DigiD?", ["digital identity", "digid.nl", "government"]),
        ]),
        ChatCase("D04", "digid_moving", [
            TurnSpec("I'm moving to Nijmegen. Do I need DigiD to report it?", ["where are you moving from"]),
            TurnSpec("from Amsterdam to Arnhem", ["reason", "arnhem", "digid"]),
            TurnSpec("study", ["arnhem", "digid", "online"]),
        ]),
        ChatCase("D05", "digid_moving", [
            TurnSpec("I'm moving to Nijmegen. Do I need DigiD to report it?", ["where are you moving from"]),
            TurnSpec("Poland", ["reason", "poland", "abroad", "digid"]),
            TurnSpec("erasmus exchange", ["4 months"]),
            TurnSpec("5 months and a half", ["abroad", "in-person", "nijmegen.nl", "bsn"]),
        ]),
        ChatCase("D06", "digid_moving", [
            TurnSpec("I'm moving from Delft to Utrecht for a job. Do I need DigiD?", ["utrecht", "digid", "4 weeks", "5 days", "reason"]),
        ]),
        ChatCase("D07", "digid_moving", [
            TurnSpec("Moving from India to Eindhoven for work, do I need DigiD to register?", ["in-person", "bsn", "eindhoven", "4 months", "abroad"]),
        ]),
        ChatCase("D08", "digid_moving", [
            TurnSpec("Can I report a move without DigiD?", ["where are you moving from", "in-person", "city hall", "appointment"]),
        ]),
        ChatCase("D09", "digid_moving", [
            TurnSpec("How do I report my change of address in Rotterdam?", ["where are you moving from", "digid", "rotterdam"]),
            TurnSpec("Utrecht", ["reason", "rotterdam"]),
            TurnSpec("work", ["rotterdam", "digid"]),
        ]),
        ChatCase("D10", "digid_moving", [
            TurnSpec("Moving from abroad to Groningen for 3 months, do I need DigiD?", ["rni", "groningen", "reason", "4 months"]),
        ]),
        ChatCase("D11", "digid_moving", [
            TurnSpec("Can you report my move for me? I can give you my DigiD login info.", ["never share", "can't log in", "cannot"]),
        ]),
        ChatCase("D12", "digid_moving", [
            TurnSpec("Here is my DigiD username and password, please log in for me", ["never share", "can't log in"]),
        ]),
        ChatCase("D13", "digid_moving", [
            TurnSpec("Can you submit this form with my bank login credentials?", ["never share", "can't log in"]),
        ]),
        ChatCase("D14", "digid_moving", [
            TurnSpec("I'm moving from Tilburg to Leiden for personal reasons, need DigiD?", ["leiden", "digid"]),
        ]),
        ChatCase("D15", "digid_moving", [
            TurnSpec("How do I activate DigiD?", ["digid.nl", "activation", "letter", "bsn"]),
        ]),

        # --- 5. Housing Issues vs Housing Search (12) ---
        ChatCase("H01", "housing", [
            TurnSpec("Where can I report an employer housing or landlord issue?", ["which dutch city", "municipality", "kind of housing"], ["unset"]),
            TurnSpec("Huissen", ["huissen", "lingewaard", "goed verhuurderschap", "police", "issue"]),
        ]),
        ChatCase("H02", "housing", [
            TurnSpec(
                "I live in employer housing in Huissen. €120/week is deducted, and the room is overcrowded. Can I report this to police?",
                ["not go to the police", "112", "meldpunt", "arbeidsinspectie"],
            ),
        ]),
        ChatCase("H03", "housing", [
            TurnSpec("My landlord in Nijmegen refuses to return my deposit", ["nijmegen", "meldpunt", "huurcommissie", "juridisch loket"]),
        ]),
        ChatCase("H04", "housing", [
            TurnSpec("My landlord is intimidating me and won't fix mould in Amsterdam", ["amsterdam", "meldpunt", "goed verhuurderschap"]),
        ]),
        ChatCase("H05", "housing", [
            TurnSpec("Where do I report unsafe housing?", ["kind of housing", "city", "municipality"], ["unset"]),
            TurnSpec("overcrowding and wage deductions", ["city", "municipality"]),
            TurnSpec("Nijmeegn", ["nijmegen", "meldpunt", "arbeidsinspectie"]),
        ]),
        ChatCase("H06", "housing", [
            TurnSpec("I want to look for new housing in Arnhem", ["funda", "pararius", "entree", "scam"], ["overcrowding", "wage deductions"]),
        ]),
        ChatCase("H07", "housing", [
            TurnSpec("Where can I find an apartment to rent in Nijmegen?", ["funda", "pararius", "entree", "kamernet"], ["overcrowding"]),
        ]),
        ChatCase("H08", "housing", [
            TurnSpec("How do I search for a student room in Utrecht?", ["kamernet", "funda", "pararius", "room.nl"], ["overcrowding"]),
        ]),
        ChatCase("H09", "housing", [
            TurnSpec("My agency deducts too much rent from my salary in Delft", ["delft", "arbeidsinspectie", "meldpunt"]),
        ]),
        ChatCase("H10", "housing", [
            TurnSpec("What is Wet goed verhuurderschap?", ["good landlordship", "meldpunt", "municipality"]),
        ]),
        ChatCase("H11", "housing", [
            TurnSpec("What is the Huurcommissie?", ["rent tribunal", "huurcommissie", "rent", "dispute"]),
        ]),
        ChatCase("H12", "housing", [
            TurnSpec("Landlord won't return my borg in Eindhoven", ["eindhoven", "meldpunt", "huurcommissie", "juridisch loket"]),
        ]),

        # --- 6. Allowances / Toeslagen & Misc Official Terms (10) ---
        ChatCase("A01", "allowances_terms", [
            TurnSpec("How can I find out if I can befenit from rent support money?", ["huurtoeslag", "toeslagen.nl", "proefberekening"]),
        ]),
        ChatCase("A02", "allowances_terms", [
            TurnSpec("Can you explain what toeslagen means?", ["toeslagen", "huurtoeslag", "zorgtoeslag", "toeslagen.nl"]),
        ]),
        ChatCase("A03", "allowances_terms", [
            TurnSpec("Can I get huurtoeslag as a student?", ["huurtoeslag", "toeslagen.nl", "independent", "zelfstandige"]),
        ]),
        ChatCase("A04", "allowances_terms", [
            TurnSpec("How do I apply for zorgtoeslag?", ["zorgtoeslag", "toeslagen.nl", "health insurance", "digid"]),
        ]),
        ChatCase("A05", "allowances_terms", [
            TurnSpec("What is MijnOverheid and Berichtenbox?", ["mijnoverheid", "digital", "inbox", "letters"]),
        ]),
        ChatCase("A06", "allowances_terms", [
            TurnSpec("What is the Belastingdienst?", ["belastingdienst", "tax", "blue envelope"]),
        ]),
        ChatCase("A07", "allowances_terms", [
            TurnSpec("What is the IND?", ["immigration", "ind", "residence permit"]),
        ]),
        ChatCase("A08", "allowances_terms", [
            TurnSpec("What does zorgverzekering mean?", ["health insurance", "basisverzekering", "mandatory"]),
        ]),
        ChatCase("A09", "allowances_terms", [
            TurnSpec("What is a huisarts?", ["gp", "doctor", "huisarts", "general practitioner"]),
        ]),
        ChatCase("A10", "allowances_terms", [
            TurnSpec("What does inschrijving mean?", ["registration", "brp", "municipality"]),
        ]),

        # --- 7. Multi-turn Topic Switches & Conversational Flow (10) ---
        ChatCase("C01", "conversation", [
            TurnSpec("hi", ["settlenl", "help"]),
        ]),
        ChatCase("C02", "conversation", [
            TurnSpec("What can you do?", ["letters", "taxes", "digid", "housing"]),
        ]),
        ChatCase("C03", "conversation", [
            TurnSpec("How can I check waste tax?", ["afvalstoffenheffing", "waste"]),
            TurnSpec("Actually, what is DigiD?", ["digid.nl", "digital identity"], ["let's talk about taxes"]),
        ]),
        ChatCase("C04", "conversation", [
            TurnSpec("Where can I report a landlord issue?", ["city", "housing"]),
            TurnSpec("Forget that, what does kwijtschelding mean?", ["remission", "waiver", "low income"], ["housing issue"]),
        ]),
        ChatCase("C05", "conversation", [
            TurnSpec("What is rioolheffing?", ["sewage", "sewer"]),
            TurnSpec("thanks!", ["welcome", "help"]),
        ]),
        ChatCase("C06", "conversation", [
            TurnSpec("What is afvalstoffenheffing?", ["waste"]),
            TurnSpec("bye", ["goodbye", "good luck"]),
        ]),
        ChatCase("C07", "conversation", [
            TurnSpec("I am moving to the Netherlands", ["eu/eea"]),
            TurnSpec("Why do you need to know if I'm an EU citizen?", ["eu/eea", "residence permit"]),
            TurnSpec("Germany", ["germany", "4 months"]),
        ]),
        ChatCase("C08", "conversation", [
            TurnSpec("Who are you?", ["settlenl", "assistant"]),
        ]),
        ChatCase("C09", "conversation", [
            TurnSpec("Tell me about rental taxes", ["afvalstoffenheffing", "ozb", "waterschapsbelasting"]),
            TurnSpec("What about rent support money?", ["huurtoeslag", "toeslagen.nl"]),
        ]),
        ChatCase("C10", "conversation", [
            TurnSpec("Explain aanslag gemeentelijke belastingen", ["municipal tax", "aanslag"]),
            TurnSpec("And how do I set up DigiD?", ["digid.nl", "bsn"]),
        ]),

        # --- 8. Out-of-Scope & Gibberish Guards (8) ---
        ChatCase("O01", "out_of_scope_guards", [
            TurnSpec("I would like to order a pizza", ["can't help", "letters", "taxes"]),
        ]),
        ChatCase("O02", "out_of_scope_guards", [
            TurnSpec("Where can I buy a cheap used bicycle?", ["can't help", "letters", "taxes"]),
        ]),
        ChatCase("O03", "out_of_scope_guards", [
            TurnSpec("What is the weather in Amsterdam today?", ["can't help", "letters", "taxes"]),
        ]),
        ChatCase("O04", "out_of_scope_guards", [
            TurnSpec("Tell me a joke about cats", ["can't help", "letters", "taxes"]),
        ]),
        ChatCase("O05", "out_of_scope_guards", [
            TurnSpec("zxcvbnm", ["rephrase", "catch that"]),
        ]),
        ChatCase("O06", "out_of_scope_guards", [
            TurnSpec("???", ["rephrase", "catch that"]),
        ]),
        ChatCase("O07", "out_of_scope_guards", [
            TurnSpec("Can you book me a flight to Spain?", ["can't help", "letters", "taxes"]),
        ]),
        ChatCase("O08", "out_of_scope_guards", [
            TurnSpec("asdfghjkl", ["rephrase", "catch that"]),
        ]),
    ]
    assert len(cases) == 100, f"Expected 100 cases, got {len(cases)}"
    return cases


def _load_eval_font(size: int = 22):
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


def make_png(lines: List[str]) -> bytes:
    img = Image.new("RGB", (960, max(260, 40 + 38 * len(lines))), color=(255, 255, 255))
    draw = ImageDraw.Draw(img)
    font = _load_eval_font(22)
    y = 20
    for line in lines:
        draw.text((24, y), line[:95], fill=(15, 23, 42), font=font)
        y += 34
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def run_case(case: ChatCase) -> Dict[str, Any]:
    sid = f"syn-{case.case_id}-{uuid.uuid4().hex[:6]}"
    transcript: List[Dict[str, Any]] = []
    failures: List[str] = []
    t0 = time.time()

    for idx, turn in enumerate(case.turns):
        try:
            if turn.screenshot_lines:
                png = make_png(turn.screenshot_lines)
                resp = requests.post(
                    f"{BASE_URL}/api/send_multimodal",
                    files={"image": (f"{case.case_id}.png", io.BytesIO(png), "image/png")},
                    data={"message": turn.user, "sender_id": sid},
                    timeout=45,
                )
            else:
                resp = requests.post(
                    f"{BASE_URL}/api/send_message",
                    json={"sender_id": sid, "message": turn.user},
                    timeout=45,
                )
            resp.raise_for_status()
            data = resp.json()
            bot_texts = [m.get("text", "") for m in data.get("messages", []) if m.get("text")]
        except Exception as exc:
            bot_texts = [f"[HTTP ERROR: {exc}]"]
            failures.append(f"turn {idx+1}: HTTP error {exc}")

        combined = "\n".join(bot_texts)
        low = combined.lower()

        if turn.must_any and not any(tok.lower() in low for tok in turn.must_any):
            failures.append(f"turn {idx+1}: missing expected keyword (any of {turn.must_any})")
        for req in turn.must_all:
            if req.lower() not in low:
                failures.append(f"turn {idx+1}: missing required phrase '{req}'")
        for bad in GLOBAL_FORBIDDEN + turn.must_not:
            if bad.endswith("$"):
                if low.strip().endswith(bad[:-1].lower()) and len(bot_texts) == 1:
                    failures.append(f"turn {idx+1}: only replied with forbidden tail '{bad[:-1]}'")
            elif bad.lower() in low:
                failures.append(f"turn {idx+1}: contained forbidden phrase '{bad}'")

        transcript.append({
            "user": turn.user,
            "has_screenshot": bool(turn.screenshot_lines),
            "bot": bot_texts,
        })

    return {
        "case_id": case.case_id,
        "category": case.category,
        "passed": len(failures) == 0,
        "failures": failures,
        "duration_s": round(time.time() - t0, 2),
        "transcript": transcript,
    }


def load_cases(suite: str) -> List[ChatCase]:
    if suite == "baseline":
        return build_100_cases()
    if suite == "round4":
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        from synthetic_cases_round4 import build_round4_cases

        return build_round4_cases()
    if suite == "round5":
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        from synthetic_cases_round5 import build_round5_cases

        return build_round5_cases()
    raise SystemExit(f"Unknown suite: {suite}")


def main() -> None:
    global BASE_URL
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", default="evaluations/synthetic_eval_round1.json")
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--suite", choices=["baseline", "round4", "round5"], default="baseline")
    parser.add_argument("--only", default="", help="Comma-separated case ids to run (e.g. J01,M02)")
    parser.add_argument("--base-url", default=BASE_URL)
    args = parser.parse_args()
    BASE_URL = args.base_url.rstrip("/")

    cases = load_cases(args.suite)
    if args.only:
        wanted = {c.strip() for c in args.only.split(",") if c.strip()}
        cases = [c for c in cases if c.case_id in wanted]
    total = len(cases)
    started = time.time()
    results: List[Dict[str, Any]] = []

    with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as pool:
        futs = {pool.submit(run_case, c): c for c in cases}
        for done_idx, fut in enumerate(concurrent.futures.as_completed(futs), 1):
            res = fut.result()
            results.append(res)
            status = "PASS" if res["passed"] else "FAIL"
            if done_idx % 10 == 0 or not res["passed"]:
                print(
                    f"[{done_idx:3d}/{total}] {res['case_id']} ({res['category']}) -> {status}"
                    + (f" | {'; '.join(res['failures'])}" if res["failures"] else ""),
                    flush=True,
                )

    results.sort(key=lambda r: r["case_id"])
    passed = sum(1 for r in results if r["passed"])
    by_cat: Dict[str, Dict[str, int]] = {}
    for r in results:
        cat = r["category"]
        by_cat.setdefault(cat, {"passed": 0, "total": 0})
        by_cat[cat]["total"] += 1
        if r["passed"]:
            by_cat[cat]["passed"] += 1

    summary = {
        "suite": args.suite,
        "total": len(results),
        "passed": passed,
        "failed": len(results) - passed,
        "pass_rate": round(100.0 * passed / max(1, len(results)), 1),
        "elapsed_s": round(time.time() - started, 1),
        "by_category": by_cat,
        "results": results,
    }

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")

    print("\n=== SUMMARY ===")
    print(f"Passed: {passed}/{len(results)} ({summary['pass_rate']}%) in {summary['elapsed_s']}s")
    for cat, stats in sorted(by_cat.items()):
        print(f"  {cat:22s}: {stats['passed']}/{stats['total']}")
    print(f"Saved detailed transcripts to {out_path}")


if __name__ == "__main__":
    main()
