"""Deterministic free-text router: answers clear in-scope questions when the LLM punts."""

from __future__ import annotations

import re
from typing import Any, List, Optional

from .nlp import OFF_TOPIC_KEYWORDS, has_strong_off_topic, is_gibberish, normalise
from .knowledge import (
    AMOUNT_RE,
    GLOSSARY,
    NON_NATIONALITY_COUNTRIES,
    TAX_LETTER_TERMS,
    extract_dutch_city,
    find_terms_in_text,
    infer_tax_question_type,
    infer_tax_type,
    normalize_municipality,
    resolve_country,
)
from .classify import (
    EU_UNCERTAINTY_RE,
    GOODBYE_SHORT_RE,
    GRATITUDE_RE,
    GREET_RE,
    GUIDE_INTENT_RE,
    HOUSING_PROBLEM_RE,
    NEW_QUESTION_RE,
    NON_PAYMENT_RE,
    OBJECTION_CUE_RE,
    PAY_IN_PARTS_RE,
    PROCEDURAL_TERM_RE,
    REMISSION_CUE_RE,
    SMALL_TALK_RE,
    TOESLAGEN_CUE_RE,
    VERIFY_LETTER_RE,
    YES_NO_START_RE,
    has_off_topic_override,
    is_scam_report,
    mentions_distress,
    mentions_violence,
)
from .content import (
    DISTRESS_SUPPORT_TEXT,
    GOODBYE_TEXT,
    GREET_TEXT,
    HOUSING_GENERAL_TEXT,
    NEAR_SCOPE_RULES,
    NON_PAYMENT_TEXT,
    PROCEDURAL_TERM_GUIDES,
    SCAM_WARNING_TEXT,
    SETTLENL_SCOPE_TEXT,
    SHORT_SCOPE_TAIL,
    TOESLAGEN_TEXT,
    VERIFY_LETTER_TEXT,
    VIOLENCE_SAFETY_TEXT,
    build_housing_desk_text,
    build_tax_answer,
    housing_issue_label,
)


def richest_letter_text(tracker: Any) -> str:
    """The richer of letter_content / uploaded_letter_text (the LLM sometimes overwrites letter_content)."""
    candidates = [
        (tracker.get_slot("letter_content") or "").strip(),
        (tracker.get_slot("uploaded_letter_text") or "").strip(),
    ]
    candidates = [c for c in candidates if c]
    return max(
        candidates,
        key=lambda c: (len(find_terms_in_text(c)) + len(AMOUNT_RE.findall(c)), len(c)),
        default="",
    )


def llm_started_flow(tracker: Any) -> bool:
    """True if the command generator also started a new flow this turn (that flow will answer)."""
    commands = (getattr(tracker, "latest_message", None) or {}).get("commands") or []
    return any(isinstance(c, dict) and c.get("command") == "start flow" for c in commands)


def near_scope_referral(text: Optional[str]) -> Optional[str]:
    """Return a short referral for common newcomer questions that are outside SettleNL's scope."""
    norm = normalise(text)
    if not norm:
        return None
    for pattern, reply in NEAR_SCOPE_RULES:
        if pattern.search(norm):
            return reply + SHORT_SCOPE_TAIL
    return None


def tax_flow_redirect(text: Optional[str]) -> Optional[str]:
    """Answer for messages that landed in the local-tax flow but are really about something else."""
    clean = (text or "").strip()
    norm = normalise(clean)
    if not norm or is_gibberish(clean):
        return None
    if is_scam_report(clean):
        return SCAM_WARNING_TEXT
    referral = near_scope_referral(clean)
    if referral:
        return referral
    if NON_PAYMENT_RE.search(norm):
        return NON_PAYMENT_TEXT
    if TOESLAGEN_CUE_RE.search(norm):
        return TOESLAGEN_TEXT
    for key in find_terms_in_text(clean):
        if key in TAX_LETTER_TERMS or GLOSSARY.get(key, {}).get("category") == "taxes":
            continue
        return GLOSSARY[key]["explanation"]
    return None


def user_messages(tracker: Any) -> List[str]:
    """All user texts in this conversation (oldest first), falling back to the latest message."""
    texts: List[str] = []
    for ev in getattr(tracker, "events", None) or []:
        if isinstance(ev, dict) and ev.get("event") == "user" and ev.get("text"):
            texts.append(str(ev["text"]))
    latest = ((getattr(tracker, "latest_message", None) or {}).get("text") or "").strip()
    if latest and (not texts or texts[-1] != latest):
        texts.append(latest)
    return texts


def bare_country_reply(text: Optional[str]) -> Optional[str]:
    """Answer a bare country name (e.g. 'Canada') that arrived outside the permit flow."""
    norm = normalise(text)
    if not norm or len(norm.split()) > 4 or is_gibberish(text):
        return None
    canon, is_eu, _ = resolve_country(norm)
    if not canon or canon in NON_NATIONALITY_COUNTRIES or is_eu is None:
        return None
    if is_eu:
        return (
            f"Got it—{canon} is an EU/EEA country (or covered by the same free-movement rules), so you do "
            "**not** need a Dutch residence permit. If you stay **longer than 4 months**, register in the "
            "**BRP** at your municipality within 5 days of arrival; for **4 months or less**, you can "
            "register in the **RNI** if you need a BSN. How long are you planning to stay?"
        )
    return (
        f"Got it—{canon} is a non-EU/EEA country. If you stay **longer than 4 months**, you will likely "
        "need a **residence permit** (and possibly an MVV entry visa) through the **IND**, and you must "
        "register in the **BRP**. For **4 months or less**, you may need a short-stay visa and can register "
        "in the **RNI** if you need a BSN. How long are you planning to stay?"
    )


def housing_problem_reply(text: Optional[str]) -> Optional[str]:
    """Deterministic answer for a described landlord/housing problem (with the local desk if a city is named)."""
    clean = (text or "").strip()
    norm = normalise(clean)
    if not norm or not HOUSING_PROBLEM_RE.search(norm):
        return None
    city = extract_dutch_city(clean, preps="in|to")
    if city:
        display, info, valid = normalize_municipality(city)
        if valid and display and info:
            return build_housing_desk_text(display, info, housing_issue_label(clean), mentions_violence(clean))
    return HOUSING_GENERAL_TEXT


def answer_free_text(message: str) -> Optional[str]:
    """Recover clear in-scope turns when the LLM punts to CannotHandle or SearchAndReply."""
    clean = (message or "").strip()
    norm = normalise(clean)
    if not norm or is_gibberish(clean):
        return None
    tokens = set(norm.split())

    # 0. Safety first: scams and violence get a direct, deterministic answer.
    if is_scam_report(clean):
        return SCAM_WARNING_TEXT
    if mentions_distress(clean):
        return DISTRESS_SUPPORT_TEXT
    if mentions_violence(clean):
        return VIOLENCE_SAFETY_TEXT
    if has_strong_off_topic(clean):
        return None
    if VERIFY_LETTER_RE.search(normalise(clean)):
        return VERIFY_LETTER_TEXT

    # 0b. Common newcomer questions outside SettleNL's scope -> short referral.
    referral = near_scope_referral(clean)
    if referral:
        return referral

    # 0c. "ok new question" / "I have another question"
    if NEW_QUESTION_RE.match(norm):
        return "Sure! What would you like to ask?"

    # 1. Pure greeting ("hi", "hello", "good morning")
    if GREET_RE.match(norm) and len(tokens) <= 4 and not (tokens & OFF_TOPIC_KEYWORDS):
        return GREET_TEXT

    # 2. Pure goodbye ("bye", "goodbye")
    if GOODBYE_SHORT_RE.match(norm):
        return GOODBYE_TEXT

    # 3. Genuine gratitude ("thanks!", "thank you")
    if GRATITUDE_RE.search(norm) and len(tokens) <= 8 and not (tokens & OFF_TOPIC_KEYWORDS):
        return (
            "You're welcome! I'm here whenever you have a question about official Dutch "
            "letters or terms, local taxes, permits and registration, DigiD/moving, "
            "or housing issues."
        )

    # 4. Bot identity / small talk ("Who are you?")
    if SMALL_TALK_RE.search(norm) and not (tokens & OFF_TOPIC_KEYWORDS):
        return (
            "I'm SettleNL, an assistant that helps newcomers in the Netherlands with "
            "official Dutch letters and terms, local taxes, permits and registration, "
            "DigiD/moving, and housing issues."
        )

    # 5. Mid-flow "why do you need to know..." clarification
    if re.search(r"\bwhy\b", norm) and (
        tokens & {"need", "ask", "asking", "want", "know", "eu", "eea", "citizen", "country", "nationality", "stay", "month", "months", "city", "municipality"}
    ):
        if tokens & {"eu", "eea", "citizen", "country", "nationality"}:
            return (
                "I ask because EU/EEA and Swiss citizens do not need a Dutch residence "
                "permit, whereas non-EU citizens staying longer than 4 months usually do."
            )
        if tokens & {"stay", "month", "months", "long", "duration"}:
            return (
                "I ask because stays longer than 4 months require resident registration "
                "in the BRP, while stays of 4 months or less use the non-residents "
                "register (RNI) if you need a BSN."
            )
        return (
            "I only ask for basic details needed to give you the right Dutch rules "
            "and local municipality links—please never share personal details like "
            "your name, BSN, or DigiD login."
        )

    # 6. EU/EEA country list uncertainty ("idk what's in the eu?")
    if EU_UNCERTAINTY_RE.search(norm):
        return (
            "No problem! The EU/EEA includes the 27 EU countries (such as France, Germany, "
            "Italy, Spain, Poland, Belgium, etc.) plus Norway, Iceland, Liechtenstein, and "
            "Switzerland. You don't need to know—just tell me which country your passport "
            "is from and I'll check for you!"
        )

    # 6b. Payment questions that the LLM punted on ("what happens if I don't pay", "can I pay in parts")
    if NON_PAYMENT_RE.search(norm):
        return NON_PAYMENT_TEXT
    if PAY_IN_PARTS_RE.search(norm) or REMISSION_CUE_RE.search(norm):
        return build_tax_answer("remission_payment", "how_to_pay_or_reduce")
    if OBJECTION_CUE_RE.search(norm):
        return GLOSSARY["bezwaar"]["explanation"]
    if TOESLAGEN_CUE_RE.search(norm):
        return TOESLAGEN_TEXT
    inferred_tax = infer_tax_type(clean)
    if inferred_tax and not has_off_topic_override(clean):
        return build_tax_answer(inferred_tax, infer_tax_question_type(clean))

    # 6c. A described landlord/housing problem ("my landlord in Breda won't fix the heating")
    housing = housing_problem_reply(clean)
    if housing:
        return housing

    # 7. Known Dutch glossary term / procedural "how do I get [BSN/MVV/kwijtschelding/etc.]"
    if not has_off_topic_override(clean):
        terms = find_terms_in_text(clean)
        if terms:
            key = terms[0]
            expl = GLOSSARY[key]["explanation"]
            if PROCEDURAL_TERM_RE.search(clean) and key in PROCEDURAL_TERM_GUIDES:
                expl = f"{expl}\n\n{PROCEDURAL_TERM_GUIDES[key]}"
            return expl

    # 8. Bare country name outside the permit flow (e.g. after an off-topic detour)
    country_reply = bare_country_reply(clean)
    if country_reply:
        return country_reply

    return None


def is_tax_payment_answer(answer: str) -> bool:
    return answer in (NON_PAYMENT_TEXT, GLOSSARY["bezwaar"]["explanation"]) or answer == build_tax_answer(
        "remission_payment", "how_to_pay_or_reduce"
    )


def new_question_answer(text: Optional[str]) -> Optional[str]:
    """Answer for a message that is a new question rather than a yes/no reply, else None."""
    norm = normalise(text)
    if not norm or len(norm.split()) < 4 or YES_NO_START_RE.match(norm):
        return None
    # "how do I register?", "send me the steps": that is a yes to the guide, not a new question.
    if GUIDE_INTENT_RE.search(norm):
        return None
    recovered = answer_free_text(text or "")
    if not recovered or recovered in (GOODBYE_TEXT, GREET_TEXT, SETTLENL_SCOPE_TEXT):
        return None
    if recovered.startswith(("You're welcome!", "No problem! The EU/EEA")):
        return None
    return recovered
