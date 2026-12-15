"""Actions for the check_permit_and_registration flow.

The flow asks for the user's country (or EU status) and length of stay, then gives the
residence permit and BRP/RNI rules. Known facts are remembered (`known_*` slots), so a later
"back to the permit thing" or a correction can be answered without asking again.
"""

from __future__ import annotations

import re
from typing import Any, Dict, Optional, Tuple

from rasa_sdk import Action, Tracker
from rasa_sdk.events import SlotSet
from rasa_sdk.executor import CollectingDispatcher

from .nlp import is_gibberish, normalise
from .knowledge import (
    AMBIGUOUS_SHORT_LOWER_BOUND_RE,
    CORRECTION_SPLIT_RE,
    extract_country_from_text,
    extract_duration_from_text,
    extract_dutch_city,
    extract_stay_days,
    is_domestic_move,
    normalize_municipality,
    parse_citizenship_input,
    parse_stay_duration,
    resolve_country,
)
from .classify import (
    EU_UNCERTAINTY_RE,
    MOVE_REPORT_RE,
    STAY_UNSURE_RE,
    has_conversational_reply_signal,
    is_clearly_off_topic,
)
from .content import (
    EU_COUNTRIES_TEXT,
    SETTLENL_SCOPE_TEXT,
    STAY_AMBIGUOUS_TEXT,
    STAY_UNSURE_TEXT,
    city_registration_note,
    country_note,
    permit_result_text,
)
from .router import followup_reply, near_scope_referral
from .state import (
    Events,
    Memory,
    accepted,
    active_flow,
    bot_spoke_this_turn,
    failed_attempts,
    latest_text,
    rejected,
    remember_city,
    remember_permit_facts,
    remember_topic,
    user_messages,
)

CHANGE_COUNTRY_RE = re.compile(
    r"\b(?:change|correct|fix|update|wrong)\b.*\b(?:country|nationality|passport)\b|"
    r"\b(?:country|nationality|passport)\b.*\b(?:wrong|change|different)\b|\bgo\s+back\b",
    re.I,
)


CHANGE_COUNTRY_TEXT = "Sure! Which country is your passport from?"


def country_events(country: str, is_eu: bool) -> Events:
    return [SlotSet("nationality", country), SlotSet("eu_citizen", is_eu)]


def country_in_conversation(country: str, tracker: Any) -> bool:
    """Guard against the LLM inventing a nationality: it must appear in something the user wrote."""
    for text in user_messages(tracker)[-8:]:
        found, _ = extract_country_from_text(text)
        if found == country:
            return True
        canon, _, _ = resolve_country(text)
        if canon == country:
            return True
    return False


def stated_country(text: str) -> Tuple[Optional[str], Optional[bool]]:
    """A country named in a correction such as 'sorry, I meant Ghana' or 'I'll use my Mexican passport'."""
    norm = normalise(text)
    parts = CORRECTION_SPLIT_RE.split(norm)
    for candidate in ([parts[-1]] if len(parts) > 1 else []) + [norm]:
        country, is_eu = extract_country_from_text(candidate)
        if country and is_eu is not None:
            return country, is_eu
    return None, None


def recheck_permit(message: str, memory: Memory) -> Optional[Tuple[str, Events]]:
    """After the permit answer: if the user corrects their country or stay, give the updated answer.

    Returns (text, events) or None when the message is not such a correction.
    """
    if memory.topic != "registration" or not memory.has_permit_facts:
        return None
    norm = normalise(message)
    if not CORRECTION_SPLIT_RE.search(norm) and not re.search(r"\b(?:i\s+said|changed?|update)\b", norm):
        return None
    nationality, eu_citizen, stay = memory.nationality, memory.eu_citizen, memory.stay_duration
    new_country, new_eu = stated_country(message)
    new_stay = parse_stay_duration(message)
    changed = False
    if new_country and new_country != nationality:
        nationality, eu_citizen, changed = new_country, new_eu, True
    if new_stay and new_stay != stay:
        stay, changed = new_stay, True
    if not changed:
        return None
    text = "Thanks for the correction! " + permit_result_text(nationality, bool(eu_citizen), stay)
    return text, remember_permit_facts(nationality, eu_citizen, stay)


class ActionExtractPermitContext(Action):
    """First step of the permit flow: route away wrong questions, then pre-fill what we already know.

    * Near-scope questions ("how do I extend my permit?") and back-references ("who issues it again?")
      are answered directly and end the flow.
    * A move inside the Netherlands is handed to check_digid_move.
    * Country, stay and city come from the opening message, or from earlier in the conversation.
    """

    def name(self) -> str:
        return "action_extract_permit_context"

    def run(self, dispatcher: CollectingDispatcher, tracker: Tracker, domain: Dict[str, Any]) -> Events:
        latest = latest_text(tracker)
        memory = Memory(tracker)
        if not latest or is_gibberish(latest):
            return []

        direct = near_scope_referral(latest) or followup_reply(latest, memory)
        if direct:
            dispatcher.utter_message(text=direct)
            return [SlotSet("handled_elsewhere", True)]

        norm = normalise(latest)
        if is_domestic_move(latest) or MOVE_REPORT_RE.search(norm) or re.search(r"\bdigid\b", norm):
            return [SlotSet("permit_domestic_move", True)]

        events: Events = []
        country, is_eu = extract_country_from_text(latest)
        slot_country = tracker.get_slot("nationality")
        if not country and slot_country:
            # The LLM may fill `nationality` from earlier turns; accept it only if the user said it.
            canon, eu, _ = resolve_country(slot_country)
            if canon and eu is not None and country_in_conversation(canon, tracker):
                country, is_eu = canon, eu
        if country and is_eu is not None:
            dispatcher.utter_message(text=country_note(country, is_eu))
        elif memory.eu_citizen is not None:
            country, is_eu = memory.nationality, memory.eu_citizen
        events.extend(country_events(country, is_eu) if is_eu is not None else [SlotSet("nationality", None)])

        stay = extract_duration_from_text(latest) or (memory.stay_duration if is_eu is not None else None)
        events.append(SlotSet("stay_duration", stay))

        city = extract_dutch_city(latest)
        if city:
            display, info, valid = normalize_municipality(city)
            if valid and display and info:
                events.extend(remember_city(display, info))
        return events


class ActionValidateNationality(Action):
    """Validate the answer to 'Are you an EU/EEA citizen?' or 'Which country are you from?'.

    Accepts yes/no, a (misspelled) country or nationality, or a longer answer that also gives the
    stay ("Italian, staying 2 years"). "Which countries are in the EU?" is answered without counting
    a failed attempt.
    """

    def name(self) -> str:
        return "action_validate_nationality"

    def run(self, dispatcher: CollectingDispatcher, tracker: Tracker, domain: Dict[str, Any]) -> Events:
        latest = latest_text(tracker)
        raw = tracker.get_slot("nationality") or latest

        if EU_UNCERTAINTY_RE.search(normalise(raw)) or EU_UNCERTAINTY_RE.search(normalise(latest)):
            dispatcher.utter_message(text=EU_COUNTRIES_TEXT)
            return [SlotSet("answer_valid", False), SlotSet("nationality", None)]

        kind, is_eu, country, _ = parse_citizenship_input(raw)
        if kind == "invalid" and latest and latest != raw:
            kind, is_eu, country, _ = parse_citizenship_input(latest)
        if kind == "country" and country and is_eu is not None:
            if not bot_spoke_this_turn(tracker):
                dispatcher.utter_message(text=country_note(country, is_eu))
            events = accepted(*country_events(country, is_eu))
            stay = extract_duration_from_text(latest)
            return events + ([SlotSet("stay_duration", stay)] if stay else [])
        # A plain yes/no answers "Are you an EU citizen?", but not "Which country are you from?".
        asked_country = tracker.get_slot("eu_citizen") is not None
        if kind == "bool" and is_eu is not None and not asked_country:
            return accepted(SlotSet("eu_citizen", is_eu), SlotSet("nationality", None))

        # "Italian, staying 2 years": a country inside a longer answer.
        country, is_eu = extract_country_from_text(latest)
        if country and is_eu is not None:
            if not bot_spoke_this_turn(tracker):
                dispatcher.utter_message(text=country_note(country, is_eu))
            stay = extract_duration_from_text(latest)
            return accepted(*country_events(country, is_eu), *([SlotSet("stay_duration", stay)] if stay else []))

        if is_clearly_off_topic(raw) and failed_attempts(tracker) <= 2:
            dispatcher.utter_message(text=SETTLENL_SCOPE_TEXT)
        return rejected(tracker, SlotSet("nationality", None))


class ActionValidateStayDuration(Action):
    """Validate the length of stay (shared by the permit and move flows).

    Also accepts a corrected nationality while the duration is being asked
    ("sorry, I meant I'm from Ghana"), and explains the 4-month rule when the user is unsure.
    """

    def name(self) -> str:
        return "action_validate_stay_duration"

    def run(self, dispatcher: CollectingDispatcher, tracker: Tracker, domain: Dict[str, Any]) -> Events:
        latest = latest_text(tracker)
        norm = normalise(latest)
        slot_val = tracker.get_slot("stay_duration")

        parsed = parse_stay_duration(latest)
        if parsed:
            return accepted(SlotSet("stay_duration", parsed))

        if latest and tracker.get_slot("eu_citizen") is not None:
            new_country, new_eu = stated_country(latest)
            if new_country and new_country != tracker.get_slot("nationality"):
                dispatcher.utter_message(text=country_note(new_country, new_eu, correction=True))
                return [SlotSet("answer_valid", False), SlotSet("stay_duration", None),
                        *country_events(new_country, new_eu)]
            if CHANGE_COUNTRY_RE.search(norm):
                dispatcher.utter_message(text=CHANGE_COUNTRY_TEXT)
                return [SlotSet("answer_valid", False), SlotSet("stay_duration", None)]

        if latest and STAY_UNSURE_RE.search(norm):
            dispatcher.utter_message(text=STAY_UNSURE_TEXT)
            return [SlotSet("answer_valid", False), SlotSet("stay_duration", None)]
        if latest and AMBIGUOUS_SHORT_LOWER_BOUND_RE.search(norm):
            dispatcher.utter_message(text=STAY_AMBIGUOUS_TEXT)
            return [SlotSet("answer_valid", False), SlotSet("stay_duration", None)]

        if (not latest or has_conversational_reply_signal(latest)) and slot_val in {"more_than_4_months", "less_than_4_months"}:
            return accepted()

        if is_clearly_off_topic(latest) and failed_attempts(tracker) <= 2:
            dispatcher.utter_message(text=SETTLENL_SCOPE_TEXT)
        return rejected(tracker, SlotSet("stay_duration", None))


class ActionEvaluatePermitRegistration(Action):
    """Give the residence permit and BRP/RNI rules, and remember the facts for later."""

    def name(self) -> str:
        return "action_evaluate_permit_registration"

    def run(self, dispatcher: CollectingDispatcher, tracker: Tracker, domain: Dict[str, Any]) -> Events:
        nationality = tracker.get_slot("nationality")
        eu_citizen = bool(tracker.get_slot("eu_citizen"))
        stay = tracker.get_slot("stay_duration") or "more_than_4_months"
        events: Events = []

        # Safety net: normalise a misspelled nationality and keep the EU status in sync with it.
        if nationality:
            canon, resolved_eu, _ = resolve_country(nationality)
            if canon is not None and resolved_eu is not None:
                nationality, eu_citizen = canon, resolved_eu
                events.extend(country_events(canon, resolved_eu))
            else:  # not a country (e.g. "No" copied into the slot)
                nationality = None

        stay_days = None
        if not eu_citizen and stay == "less_than_4_months":
            for msg_text in reversed(user_messages(tracker)[-4:]):
                days = extract_stay_days(msg_text)
                if days is not None:
                    stay_days = days
                    break
            if stay_days is None:
                stay_days = extract_stay_days(latest_text(tracker))

        msg = permit_result_text(nationality, eu_citizen, stay, stay_days=stay_days)
        city = tracker.get_slot("last_municipality")
        display, info, valid = normalize_municipality(city) if city else (None, None, False)
        if valid and display and info:
            msg += "\n\n" + city_registration_note(display, info)
        dispatcher.utter_message(text=msg)
        return events + remember_permit_facts(nationality, eu_citizen, stay) + remember_topic("registration")


class ActionRecheckAfterCorrection(Action):
    """pattern_correction: if a finished permit answer depended on the corrected value, update it."""

    def name(self) -> str:
        return "action_recheck_after_correction"

    def run(self, dispatcher: CollectingDispatcher, tracker: Tracker, domain: Dict[str, Any]) -> Events:
        latest = latest_text(tracker)
        result = recheck_permit(latest, Memory(tracker))
        if result:
            text, events = result
            dispatcher.utter_message(text=text)
            return events
        # A corrected nationality while the permit questions are still being asked: confirm it and
        # keep the EU status in step with it ("sorry, I mean Spain").
        if active_flow(tracker) == "check_permit_and_registration" and tracker.get_slot("nationality"):
            canon, is_eu, _ = resolve_country(tracker.get_slot("nationality"))
            said, _ = stated_country(latest)
            if canon and is_eu is not None and said == canon:
                dispatcher.utter_message(text=country_note(canon, is_eu, correction=True))
                return country_events(canon, is_eu)
        # "wait no, not Rotterdam, I'm moving to Delft" while the move questions are asked.
        if active_flow(tracker) == "check_digid_move":
            for slot, phrase in (("destination_city", "you're moving to"), ("origin_city", "you're moving from")):
                value = tracker.get_slot(slot)
                display = normalize_municipality(value)[0] if value else None
                if display and normalise(display) in normalise(latest):
                    dispatcher.utter_message(text=f"Got it, {phrase} {display}.")
                    break
        return []
