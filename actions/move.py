"""Actions for the check_digid_move flow.

The flow asks where the user moves from and to, why, and (for moves from abroad) how long they
stay, then explains whether DigiD is needed. Every validator reports through `answer_valid` /
`attempts` (see state.accepted / state.rejected).
"""

from __future__ import annotations

import re
from typing import Any, Dict, Optional

from rasa_sdk import Action, Tracker
from rasa_sdk.events import SlotSet
from rasa_sdk.executor import CollectingDispatcher

from .nlp import (
    COUNTRY_STOPLIST,
    INVALID_MUNICIPALITY_WORDS,
    OFF_TOPIC_KEYWORDS,
    ORIGIN_CITY_REJECT_VERBS,
    is_gibberish,
    normalise,
)
from .knowledge import ORIGIN_ABROAD_PHRASES, extract_dutch_city, normalize_municipality, resolve_country
from .classify import MOVE_REASON_RE, is_clearly_off_topic
from .content import SETTLENL_SCOPE_TEXT, digid_move_text
from .dialogue import move_city_correction
from .state import Memory, Events, accepted, failed_attempts, latest_text, rejected, remember_city, remember_topic

_FROM_RE = re.compile(r"\bfrom\s+([a-z][a-z\s-]{1,30}?)(?:\s+(?:to|and|for|in|into|who|but|because|as)\b|$)")
_TO_RE = re.compile(r"\bto\s+([a-z][a-z\s-]{1,30}?)(?:\s+(?:for|from|and|in|because|soon|instead|rather|not|but)\b|$)")


def _origin(candidate: str) -> Optional[str]:
    """'abroad', a Dutch municipality or a country named as the place the user moves from."""
    cand = candidate.strip()
    if cand in ORIGIN_ABROAD_PHRASES:
        return "abroad"
    display, _, valid = normalize_municipality(cand)
    if valid and display:
        return display
    country, _, _ = resolve_country(cand)
    return country


def _destination_events(text: str) -> Events:
    """Destination named in `text` ('to Leiden', 'in Leiden'), as slot events."""
    norm = normalise(text)
    m = _TO_RE.search(norm)
    city = m.group(1).strip() if m else None
    display, info, valid = normalize_municipality(city) if city else (None, None, False)
    if not valid:
        found = extract_dutch_city(text, preps="to|into|naar|in")
        display, info, valid = normalize_municipality(found) if found else (None, None, False)
    if valid and display and info:
        return [SlotSet("destination_city", display), *remember_city(display, info)]
    return []


def _is_abroad(origin: Optional[str]) -> bool:
    """True when origin is abroad, a foreign country, or a validated non-Dutch city (e.g. Paris)."""
    norm = normalise(origin)
    if not norm or normalize_municipality(origin)[2]:
        return False
    country, _, _ = resolve_country(origin)
    if country == "Netherlands":
        return False
    return True


def _domestic_origin_events(display: str) -> Events:
    """Already living in the Netherlands: no need to ask about the length of stay."""
    return [SlotSet("origin_city", display), SlotSet("moving_from_abroad", False),
            SlotSet("stay_duration", "more_than_4_months")]


class ActionExtractMoveContext(Action):
    """Pre-fill origin and destination from the opening message ('from India', 'to Leiden')."""

    def name(self) -> str:
        return "action_extract_move_context"

    def run(self, dispatcher: CollectingDispatcher, tracker: Tracker, domain: Dict[str, Any]) -> Events:
        latest = latest_text(tracker)
        norm = normalise(latest)
        events: Events = [SlotSet("moving_from_abroad", False)]
        if not norm:
            return events

        # "actually I'm moving to Ede instead of Nijmegen" right after a move answer: the LLM
        # restarts this flow; answer for the corrected city instead of asking everything again.
        moved = move_city_correction(latest, Memory(tracker), tracker)
        if moved:
            text, city_events = moved
            dispatcher.utter_message(text=text)
            return [SlotSet("handled_elsewhere", True), *city_events]

        # The LLM sometimes copies the destination into origin_city ("I'm moving to Nijmegen").
        slot_origin, slot_dest = tracker.get_slot("origin_city"), tracker.get_slot("destination_city")
        origin_copied = bool(slot_origin and slot_dest and normalise(slot_origin) == normalise(slot_dest)
                             and not re.search(r"\b(from|within|inside)\b", norm))
        if origin_copied:
            events.append(SlotSet("origin_city", None))
            slot_origin = None

        if not slot_origin:
            m = _FROM_RE.search(norm)
            origin = _origin(m.group(1)) if m else None
            if origin:
                is_dutch = normalize_municipality(origin)[2]
                events.extend(_domestic_origin_events(origin) if is_dutch else [SlotSet("origin_city", origin)])

        if not slot_dest:
            events.extend(_destination_events(latest))

        # The LLM sometimes invents a reason ("work") the user never gave: ask for it instead.
        reason = tracker.get_slot("move_reason")
        if reason and not MOVE_REASON_RE.search(norm) and normalise(reason) not in norm:
            events.append(SlotSet("move_reason", None))
        return events


class ActionValidateOriginCity(Action):
    """Validate where the user moves from: a Dutch city, a country, 'abroad' or a short foreign city."""

    def name(self) -> str:
        return "action_validate_origin_city"

    def run(self, dispatcher: CollectingDispatcher, tracker: Tracker, domain: Dict[str, Any]) -> Events:
        raw = tracker.get_slot("origin_city")
        latest = latest_text(tracker)
        norm = normalise(raw)

        # Destination copied into origin_city by the LLM: clear without counting as a user failure.
        dest = tracker.get_slot("destination_city")
        if dest and norm == normalise(dest) and not re.search(r"\b(from|within|inside)\b", normalise(latest)):
            return [SlotSet("answer_valid", False), SlotSet("origin_city", None)]
        # Invalid placeholders ("Netherlands", "idk", "pizza"): count attempts so we never loop infinitely.
        if norm in INVALID_MUNICIPALITY_WORDS:
            if is_clearly_off_topic(raw) and failed_attempts(tracker) <= 2:
                dispatcher.utter_message(text=SETTLENL_SCOPE_TEXT)
            return rejected(tracker, SlotSet("origin_city", None))

        # "from Amsterdam to Arnhem": take the destination too, so a stale city never lingers.
        dest_events = _destination_events(latest) if _TO_RE.search(normalise(latest)) else []

        if not norm or is_gibberish(raw):
            return dest_events + rejected(tracker, SlotSet("origin_city", None))
        cleaned = re.sub(r"^(?:from|in|city of)\s+", "", norm).strip()
        cleaned = re.sub(r"\s*(?:,\s*)?(?:as\s+i\s+said|like\s+i\s+said)$", "", cleaned).strip()
        origin = _origin(cleaned) or _origin(norm)
        if origin == "abroad":
            return dest_events + accepted(SlotSet("origin_city", "abroad"))
        if origin and normalize_municipality(origin)[2]:
            return dest_events + accepted(*_domestic_origin_events(origin))
        if origin:
            return dest_events + accepted(SlotSet("origin_city", origin))

        # A plausible foreign city name (1-3 words, no verbs or off-topic words).
        tokens = cleaned.split()
        if (
            1 <= len(tokens) <= 3
            and re.fullmatch(r"[a-z][a-z\s-]{1,35}", cleaned)
            and not (set(tokens) & (OFF_TOPIC_KEYWORDS | ORIGIN_CITY_REJECT_VERBS))
            and cleaned not in COUNTRY_STOPLIST
            and cleaned not in INVALID_MUNICIPALITY_WORDS
        ):
            return dest_events + accepted(SlotSet("origin_city", " ".join(t.capitalize() for t in tokens)))

        if is_clearly_off_topic(raw) and failed_attempts(tracker) <= 2:
            dispatcher.utter_message(text=SETTLENL_SCOPE_TEXT)
        return rejected(tracker, SlotSet("origin_city", None))


class ActionValidateDestinationCity(Action):
    """Validate the Dutch municipality the user moves to."""

    def name(self) -> str:
        return "action_validate_destination_city"

    def run(self, dispatcher: CollectingDispatcher, tracker: Tracker, domain: Dict[str, Any]) -> Events:
        raw = tracker.get_slot("destination_city")
        display, info, valid = normalize_municipality(raw)
        if valid and display and info:
            return accepted(SlotSet("destination_city", display), *remember_city(display, info))
        if is_clearly_off_topic(raw) and failed_attempts(tracker) <= 2:
            dispatcher.utter_message(text=SETTLENL_SCOPE_TEXT)
        return rejected(tracker, SlotSet("destination_city", None))


_REASON_LABELS = [
    (r"\b(work|job|employ\w*|career)\b", "work"),
    (r"\b(internship)\b", "an internship"),
    (r"\b(research)\b", "research"),
    (r"\b(study|studies|studying|student|university|uni|college|master\w*|bachelor\w*|phd|erasmus|exchange)\b", "study"),
    (r"\b(family|partner|spouse|marriage|love)\b", "family"),
]


class ActionValidateMoveReason(Action):
    """Validate the reason for moving; long answers are shortened to a label ('work', 'study')."""

    def name(self) -> str:
        return "action_validate_move_reason"

    def run(self, dispatcher: CollectingDispatcher, tracker: Tracker, domain: Dict[str, Any]) -> Events:
        raw = tracker.get_slot("move_reason")
        norm = normalise(raw)
        if not norm or is_gibberish(raw):
            return rejected(tracker, SlotSet("move_reason", None))

        tokens = norm.split()
        off_topic_words = bool(set(tokens) & OFF_TOPIC_KEYWORDS)
        if MOVE_REASON_RE.search(norm) and not off_topic_words:
            # "for work" -> "work", so the answer doesn't say "for for work".
            reason = re.sub(r"^\s*(?:it\s+is\s+|it's\s+|mainly\s+|just\s+)?for\s+", "", raw, flags=re.I).strip() or raw
            if len(tokens) > 4:
                reason = next((label for rx, label in _REASON_LABELS if re.search(rx, norm)), "personal reasons")
            return accepted(SlotSet("move_reason", reason))
        if len(tokens) <= 5 and not is_clearly_off_topic(raw) and not off_topic_words:
            return accepted()

        if is_clearly_off_topic(raw) and failed_attempts(tracker) <= 2:
            dispatcher.utter_message(text=SETTLENL_SCOPE_TEXT)
        return rejected(tracker, SlotSet("move_reason", None))


class ActionEvaluateDigidMove(Action):
    """Explain whether DigiD is needed to report the move, and where to start."""

    def name(self) -> str:
        return "action_evaluate_digid_move"

    def run(self, dispatcher: CollectingDispatcher, tracker: Tracker, domain: Dict[str, Any]) -> Events:
        destination = tracker.get_slot("destination_city") or tracker.get_slot("last_municipality")
        display, info, valid = normalize_municipality(destination)
        if not valid or not display or not info:
            if is_clearly_off_topic(destination) and failed_attempts(tracker) <= 2:
                dispatcher.utter_message(text=SETTLENL_SCOPE_TEXT)
            return rejected(tracker, SlotSet("destination_city", None))

        origin = tracker.get_slot("origin_city")
        if origin and (is_clearly_off_topic(origin) or is_gibberish(origin)):
            origin = None
        reason = tracker.get_slot("move_reason")
        if reason and (is_clearly_off_topic(reason) or is_gibberish(reason)
                       or set(normalise(reason).split()) & OFF_TOPIC_KEYWORDS):
            reason = None
        stay = tracker.get_slot("stay_duration") or "more_than_4_months"
        from_abroad = _is_abroad(origin)

        dispatcher.utter_message(text=digid_move_text(display, info, origin, reason, from_abroad, stay))
        return accepted(SlotSet("destination_city", display), SlotSet("moving_from_abroad", from_abroad),
                        *remember_city(display, info), *remember_topic("move"))
