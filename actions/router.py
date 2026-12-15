"""Deterministic free-text router.

`answer_free_text` is the single place that answers a message without the LLM's help. Every
action that receives a message it can't use (patterns, validators, flow entry guards) asks it
first, so the bot gives the same answer to the same question wherever it arrives.

Answers are `Reply` strings that also carry the topic they are about, so the action that utters
them can remember it for later back-references ("where do I ask for that in that city?").
"""

from __future__ import annotations

import re
from typing import Optional

from .nlp import OFF_TOPIC_KEYWORDS, has_strong_off_topic, is_gibberish, normalise
from .knowledge import (
    GLOSSARY,
    NON_NATIONALITY_COUNTRIES,
    TAX_LETTER_TERMS,
    extract_country_from_text,
    extract_dutch_city,
    find_terms_in_text,
    infer_tax_question_type,
    infer_tax_type,
    normalize_municipality,
    resolve_country,
)
from .classify import (
    CONFUSED_RE,
    CREDENTIALS_RE,
    EU_UNCERTAINTY_RE,
    GOODBYE_SHORT_RE,
    GRATITUDE_RE,
    GREET_RE,
    GUIDE_INTENT_RE,
    HOUSING_PROBLEM_RE,
    MOVE_REPORT_RE,
    NEW_QUESTION_RE,
    NON_PAYMENT_RE,
    OBJECTION_CUE_RE,
    PAY_IN_PARTS_RE,
    PROCEDURAL_TERM_RE,
    REMISSION_CUE_RE,
    SMALL_TALK_RE,
    STAY_UNSURE_RE,
    TOESLAGEN_CUE_RE,
    VERIFY_LETTER_RE,
    YES_NO_START_RE,
    has_off_topic_override,
    is_scam_report,
    mentions_distress,
    mentions_violence,
)
from .content import (
    REFUSE_CREDENTIALS_TEXT,
    DISTRESS_SUPPORT_TEXT,
    EU_COUNTRIES_TEXT,
    explain_letter,
    FOUR_MONTH_RULE_TEXT,
    GOODBYE_TEXT,
    GRATITUDE_TEXT,
    GREET_TEXT,
    HOUSING_GENERAL_TEXT,
    IDENTITY_TEXT,
    NEAR_SCOPE_RULES,
    NEW_QUESTION_TEXT,
    NON_PAYMENT_TEXT,
    PERMIT_AUTHORITY_TEXT,
    PROCEDURAL_TERM_GUIDES,
    SCAM_WARNING_TEXT,
    SETTLENL_SCOPE_TEXT,
    SHORT_SCOPE_TAIL,
    STAY_UNSURE_TEXT,
    TOESLAGEN_TEXT,
    VERIFY_LETTER_TEXT,
    VIOLENCE_SAFETY_TEXT,
    WHY_CITY_TEXT,
    WHY_EU_TEXT,
    WHY_GENERIC_TEXT,
    WHY_STAY_TEXT,
    bare_country_text,
    build_housing_desk_text,
    build_letter_action_steps,
    build_tax_answer,
    housing_issue_label,
    move_guide_text,
    registration_steps_text,
)
from .state import Memory


class Reply(str):
    """An answer text that remembers which topic it was about (or None)."""

    topic: Optional[str]

    def __new__(cls, text: str, topic: Optional[str] = None) -> "Reply":
        obj = super().__new__(cls, text)
        obj.topic = topic
        return obj


SCREENSHOT_MARKER_RE = re.compile(r"\bscreenshot\s+text\s*:", re.I)

_WHY_RE = re.compile(r"\bwhy\b", re.I)
_WHY_CUES = {"need", "ask", "asking", "want", "know", "eu", "eea", "citizen", "country", "nationality",
             "stay", "month", "months", "city", "municipality", "location", "reason"}

# Back-references to something said earlier in the conversation.
_FOUR_MONTH_RULE_RE = re.compile(r"\b(?:4|four)[\s-]*months?\b.*\b(?:rule|thing|mentioned|said|again|mean\w*)\b|"
                                 r"\b(?:rule|thing)\b.*\b(?:4|four)[\s-]*months?\b", re.I)
_PERMIT_AUTHORITY_RE = re.compile(
    r"\bwho\s+(?:issues|gives|grants|decides|handles|makes)\b|\b(?:back\s+to|about)\s+the\s+permit\b.*\bwho\b", re.I
)
_THAT_CITY_RE = re.compile(r"\b(?:that|this|the\s+same|my|our)\s+(?:city|town|municipality|gemeente)\b|\bthere\b", re.I)
_WHERE_TO_DO_RE = re.compile(
    r"\b(?:where|how)\s+(?:do|can|should)\s+i\s+(?:do|ask|apply|request|register|report|go|file|arrange)\b|"
    r"\bwhere\s+(?:to|is|are)\b|\bwhich\s+(?:office|desk|counter|website)\b|"
    r"\bwhere\s+in\s+[a-z]+(?:\s+[a-z]+)?\s+(?:do|can|should)\s+i\b",
    re.I,
)
_REFERS_BACK_RE = re.compile(r"\b(?:that|it|this|them|those|for\s+that)\b", re.I)

# Short permit questions in other languages ("hal ahtaj iqama", "oturma izni", "aufenthaltstitel").
_PERMIT_WORDS_RE = re.compile(
    r"\b(permit|visa|residence|verblijf\w*|iqama|ikama|izin\w*|aufenthalt\w*|vergunning|permis|permesso|"
    r"residencia|pozwolenie|karta\s+pobytu)\b",
    re.I,
)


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
    if OBJECTION_CUE_RE.search(norm):
        return GLOSSARY["bezwaar"]["explanation"]
    if TOESLAGEN_CUE_RE.search(norm):
        return TOESLAGEN_TEXT
    for key in find_terms_in_text(clean):
        if key in TAX_LETTER_TERMS or GLOSSARY.get(key, {}).get("category") == "taxes":
            continue
        return GLOSSARY[key]["explanation"]
    return None


def bare_country_reply(text: Optional[str]) -> Optional[str]:
    """Answer a bare country name (e.g. 'Canada') that arrived outside the permit flow."""
    norm = normalise(text)
    if not norm or len(norm.split()) > 4 or is_gibberish(text):
        return None
    canon, is_eu, _ = resolve_country(norm)
    if not canon or canon in NON_NATIONALITY_COUNTRIES or is_eu is None:
        return None
    return bare_country_text(canon, is_eu)


def housing_problem_reply(text: Optional[str], memory: Optional[Memory] = None) -> Optional[str]:
    """Answer a described landlord/housing problem, with the local desk if we know the city."""
    clean = (text or "").strip()
    norm = normalise(clean)
    if not norm or not HOUSING_PROBLEM_RE.search(norm):
        return None
    city = extract_dutch_city(clean, preps="in|to") or (memory.city if memory else None)
    if city:
        display, info, valid = normalize_municipality(city)
        if valid and display and info:
            return build_housing_desk_text(display, info, housing_issue_label(clean), mentions_violence(clean))
    return HOUSING_GENERAL_TEXT


_WHAT_IS_THIS_RE = re.compile(r"\bwhat\s+(?:is|s|does)\s+(?:this|it|that)\b|\bwhat\s+is\s+this\s+(?:one|letter)\b")


def what_is_this(message: Optional[str]) -> bool:
    """The typed part of a screenshot message asks what the letter is."""
    parts = SCREENSHOT_MARKER_RE.split(message or "", maxsplit=1)
    return len(parts) == 2 and bool(parts[1].strip()) and bool(_WHAT_IS_THIS_RE.search(normalise(parts[0])))


def screenshot_reply(message: Optional[str]) -> Optional[str]:
    """A newly uploaded screenshot always gets the letter treatment, whatever flow is active."""
    parts = SCREENSHOT_MARKER_RE.split(message or "", maxsplit=1)
    if len(parts) < 2 or not parts[1].strip():
        return None
    # "what is this one?" gets the explanation of the letter; other questions get the steps.
    if _WHAT_IS_THIS_RE.search(normalise(parts[0])):
        explained = explain_letter(parts[1])
        if explained:
            return explained
    return build_letter_action_steps(parts[1])


def why_answer(norm: str) -> Optional[str]:
    """Answer 'why do you need to know that?' questions asked in the middle of a flow."""
    tokens = set(norm.split())
    if not _WHY_RE.search(norm) or not (tokens & _WHY_CUES):
        return None
    if tokens & {"eu", "eea", "citizen", "country", "nationality"}:
        return WHY_EU_TEXT
    if tokens & {"stay", "month", "months", "long", "duration"}:
        return WHY_STAY_TEXT
    if tokens & {"city", "municipality", "location"}:
        return WHY_CITY_TEXT
    return WHY_GENERIC_TEXT


_BARE_CITY_FILLER_RE = re.compile(
    r"\b(?:like|as)\s+i\s+(?:said|told\s+you|mentioned)\b|^(?:it\s*s|its|it\s+is|i\s+live|i\s*m|i\s+am|we\s+live)\b|"
    r"^(?:in|from|at|the\s+city\s+of|gemeente)\b|\b(?:ok|okay|yes|so)\b"
)


def bare_city(norm: str) -> Optional[str]:
    """The city when a message is little more than a city name ('in Westland, like I said')."""
    if norm.startswith("from "):
        return None  # where the user moves from, not the city of the topic
    rest = norm
    for _ in range(3):
        rest = _BARE_CITY_FILLER_RE.sub(" ", rest).strip()
        rest = re.sub(r"\s+", " ", rest)
    if not rest or len(rest.split()) > 3:
        return None
    display, _, valid = normalize_municipality(rest)
    return display if valid else None


def followup_reply(message: str, memory: Optional[Memory]) -> Optional[Reply]:
    """Answer back-references to earlier topics ('where do I do that in Den Haag?', 'who issues it again?')."""
    norm = normalise(message)
    if not norm:
        return None
    if _FOUR_MONTH_RULE_RE.search(norm):
        return Reply(FOUR_MONTH_RULE_TEXT, "registration")
    if _PERMIT_AUTHORITY_RE.search(norm) and (
        re.search(r"\b(permit|visa|verblijfsvergunning)\b", norm) or (memory and memory.topic == "registration")
    ):
        return Reply(PERMIT_AUTHORITY_TEXT, "registration")
    if not memory:
        return None
    bare = bare_city(norm)
    if bare and memory.topic in {"housing", "registration", "move", "remission", "tax"}:
        named = bare  # "in Westland, like I said": the city for the topic we were discussing
    elif not _WHERE_TO_DO_RE.search(norm):
        return None
    else:
        named = extract_dutch_city(message, preps="in|to|at|for")
        if not named and not _THAT_CITY_RE.search(norm):
            return None
    display, info, valid = normalize_municipality(named or memory.city)
    if not (valid and display and info):
        return None
    topic = memory.topic
    if bare:
        pass
    elif re.search(r"\b(register\w*|registration|brp|inschrijv\w*)\b", norm):
        topic = "registration"
    elif MOVE_REPORT_RE.search(norm):
        topic = "move"
    if not bare and not _REFERS_BACK_RE.search(norm) and topic not in {"registration", "move"}:
        return None

    if topic == "registration":
        return Reply(registration_steps_text(display, info), "registration")
    if topic == "move":
        return Reply(move_guide_text(False, display, info), "move")
    if topic == "housing":
        return Reply(build_housing_desk_text(display, info, "your housing issue"), "housing")
    if topic in {"remission", "tax"}:
        return Reply(
            f"You apply for **kwijtschelding** (tax remission) or a payment plan (*betalingsregeling*) with the "
            f"**Municipality of {display}** (gemeente {display}): look for 'kwijtschelding' on {info['website']} or "
            f"call {info['phone']}. You usually apply online with DigiD and add proof of your income, savings and "
            "fixed costs. For water board tax, ask your regional water board (waterschap) instead.",
            "remission",
        )
    return Reply(
        f"For that in {display}, contact the **Municipality of {display}**: {info['website']} or call {info['phone']}.",
        topic,
    )


def is_polite_no(norm: str) -> bool:
    """"no thanks", "nope, thank you": a polite no, not gratitude."""
    return bool(re.match(r"^(?:no|nope|nah)\b", norm) and len(norm.split()) <= 4 and GRATITUDE_RE.search(norm))


def answer_free_text(
    message: str, memory: Optional[Memory] = None, asking: Optional[str] = None
) -> Optional[Reply]:
    """Answer clear in-scope messages deterministically, or return None.

    `memory` lets back-references use earlier context; `asking` is the slot the bot is
    currently asking for, so an "I'm not sure" can be answered for that question.
    """
    clean = (message or "").strip()
    norm = normalise(clean)
    if not norm or is_gibberish(clean):
        return None
    tokens = set(norm.split())

    # Safety first: immediate personal safety (distress / violence) takes highest priority.
    # If credential language co-occurs with crisis/violence, include both so emergency help is never suppressed.
    has_creds = bool(CREDENTIALS_RE.search(clean))
    if mentions_distress(clean):
        text = DISTRESS_SUPPORT_TEXT + (f"\n\n{REFUSE_CREDENTIALS_TEXT}" if has_creds else "")
        return Reply(text)
    if mentions_violence(clean):
        text = VIOLENCE_SAFETY_TEXT + (f"\n\n{REFUSE_CREDENTIALS_TEXT}" if has_creds else "")
        return Reply(text)
    if has_creds:
        return Reply(REFUSE_CREDENTIALS_TEXT, "move")
    if is_scam_report(clean):
        return Reply(SCAM_WARNING_TEXT)
    if has_strong_off_topic(clean):
        return None
    if VERIFY_LETTER_RE.search(norm):
        return Reply(VERIFY_LETTER_TEXT)
    shot = screenshot_reply(clean)
    if shot:
        return Reply(shot, "letter")
    # "huh?", "what did you just say?": say the last answer again.
    if CONFUSED_RE.search(norm) and memory and memory.last_answer:
        return Reply("No problem, here it is again:\n\n" + memory.last_answer)
    # Explicit goodbyes ("no, that's all thanks") close politely before polite-no.
    if GOODBYE_SHORT_RE.match(norm):
        return Reply(GOODBYE_TEXT)
    # "no thanks" is a polite no, not gratitude.
    if is_polite_no(norm):
        return Reply("No problem!")

    # Common newcomer questions outside SettleNL's scope get a short referral.
    referral = near_scope_referral(clean)
    if referral:
        return Reply(referral)

    if NEW_QUESTION_RE.match(norm):
        return Reply(NEW_QUESTION_TEXT)
    if GREET_RE.match(norm) and len(tokens) <= 4 and not (tokens & OFF_TOPIC_KEYWORDS):
        return Reply(GREET_TEXT)
    if GRATITUDE_RE.search(norm) and len(tokens) <= 8 and not (tokens & OFF_TOPIC_KEYWORDS):
        return Reply(GRATITUDE_TEXT)
    if SMALL_TALK_RE.search(norm) and not (tokens & OFF_TOPIC_KEYWORDS):
        return Reply(IDENTITY_TEXT)

    why = why_answer(norm)
    if why:
        return Reply(why)
    if asking == "stay_duration" and STAY_UNSURE_RE.search(norm) and not (tokens & {"eu", "eea", "country", "countries"}):
        return Reply(STAY_UNSURE_TEXT)
    if EU_UNCERTAINTY_RE.search(norm):
        return Reply(EU_COUNTRIES_TEXT)

    followup = followup_reply(clean, memory)
    if followup:
        return followup

    # Payment questions ("what happens if I don't pay", "can I pay in parts").
    if NON_PAYMENT_RE.search(norm):
        return Reply(NON_PAYMENT_TEXT, "remission")
    if PAY_IN_PARTS_RE.search(norm) or REMISSION_CUE_RE.search(norm):
        return Reply(build_tax_answer("remission_payment", "how_to_pay_or_reduce"), "remission")
    if OBJECTION_CUE_RE.search(norm):
        return Reply(GLOSSARY["bezwaar"]["explanation"], "tax")
    if TOESLAGEN_CUE_RE.search(norm):
        return Reply(TOESLAGEN_TEXT)
    inferred_tax = infer_tax_type(clean)
    if inferred_tax and not has_off_topic_override(clean):
        return Reply(build_tax_answer(inferred_tax, infer_tax_question_type(clean)), "tax")

    housing = housing_problem_reply(clean, memory)
    if housing:
        return Reply(housing, "housing")

    # "how do I report the move to Leiden?"
    if MOVE_REPORT_RE.search(norm):
        city = extract_dutch_city(clean, preps="in|to|into|naar")
        display, info, valid = normalize_municipality(city) if city else (None, None, False)
        return Reply(move_guide_text(False, display if valid else None, info if valid else None), "move")

    # A known Dutch term, or "how do I get [BSN/MVV/...]".
    if not has_off_topic_override(clean):
        terms = find_terms_in_text(clean)
        if terms:
            key = terms[0]
            expl = GLOSSARY[key]["explanation"]
            if PROCEDURAL_TERM_RE.search(clean) and key in PROCEDURAL_TERM_GUIDES:
                expl = f"{expl}\n\n{PROCEDURAL_TERM_GUIDES[key]}"
            return Reply(expl, "term")

    # A country, alone or in a short permit question in another language.
    country_reply = bare_country_reply(clean)
    if country_reply:
        return Reply(country_reply, "registration")
    if _PERMIT_WORDS_RE.search(norm):
        canon, is_eu = extract_country_from_text(clean)
        if canon and is_eu is not None:
            return Reply(bare_country_text(canon, is_eu), "registration")
    return None


def is_tax_payment_answer(answer: str) -> bool:
    """True for answers that are still about the same tax bill (pay, object, remission)."""
    return answer in (NON_PAYMENT_TEXT, GLOSSARY["bezwaar"]["explanation"]) or answer == build_tax_answer(
        "remission_payment", "how_to_pay_or_reduce"
    )


def new_question_answer(text: Optional[str], memory: Optional[Memory] = None) -> Optional[Reply]:
    """Answer for a message that is a new question rather than a reply to a yes/no prompt, else None."""
    screenshot = screenshot_reply(text)
    if screenshot:
        return Reply(screenshot, "letter")
    norm = normalise(text)
    if not norm or len(norm.split()) < 4 or YES_NO_START_RE.match(norm):
        return None
    # "how do I register?", "send me the steps": that is a yes to the guide, not a new question.
    if GUIDE_INTENT_RE.search(norm) and not followup_reply(text or "", memory):
        return None
    recovered = answer_free_text(text or "", memory)
    if not recovered or recovered in (GOODBYE_TEXT, GREET_TEXT, SETTLENL_SCOPE_TEXT):
        return None
    if recovered in (GRATITUDE_TEXT, EU_COUNTRIES_TEXT):
        return None
    return recovered
