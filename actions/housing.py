"""Actions for the report_housing_issue flow."""

from __future__ import annotations

from typing import Any, Dict, Optional

from rasa_sdk import Action, Tracker
from rasa_sdk.events import SlotSet
from rasa_sdk.executor import CollectingDispatcher

from .nlp import OFF_TOPIC_KEYWORDS, is_gibberish, normalise
from .knowledge import CORRECTION_SPLIT_RE, match_single_municipality, city_mentioned_in, extract_dutch_city, normalize_municipality
from .classify import DEPOSIT_QUESTION_RE, HOUSING_CUE_RE, HOUSING_PROBLEM_RE, is_clearly_off_topic, mentions_violence
from .content import DEPOSIT_RULES_TEXT, SETTLENL_SCOPE_TEXT, VIOLENCE_SAFETY_TEXT, build_housing_desk_text, housing_issue_label
from .router import answer_free_text
from .state import (
    Memory,
    Events,
    accepted,
    failed_attempts,
    latest_text,
    rejected,
    remember_city,
    remember_topic,
    user_messages,
)


def housing_city_in(text: str) -> Optional[str]:
    """The city the housing is in, preferring the corrected part ('not Utrecht, Amersfoort').

    "I actually live in Nieuwegein, the landlord just lives in Utrecht" names the user's own city first.
    """
    norm = normalise(text)
    parts = CORRECTION_SPLIT_RE.split(norm)
    for candidate in ([parts[-1]] if len(parts) > 1 else []) + [norm]:
        live = extract_dutch_city(candidate, preps="live in|living in|lives in|stay in|is in|in|to")
        if live:
            return live
        # A bare city after a correction: "sorry, not Utrecht, Amersfoort" (never a whole sentence:
        # fuzzy matching would read "landlord issue" as Lisse).
        words = candidate.split()
        if 1 <= len(words) <= 5:
            display, _, valid = match_single_municipality(words[-1])
            if valid and display:
                return display
    return None


class ActionPrefillHousingIssue(Action):
    """Pre-fill the issue and city from the opening message so we don't ask for what was just said."""

    def name(self) -> str:
        return "action_prefill_housing_issue"

    def run(self, dispatcher: CollectingDispatcher, tracker: Tracker, domain: Dict[str, Any]) -> Events:
        latest = latest_text(tracker)
        if not latest or is_gibberish(latest):
            return []
        events: Events = [SlotSet("attempts", 0)]
        if not tracker.get_slot("housing_issue_type") and HOUSING_PROBLEM_RE.search(normalise(latest)):
            events.append(SlotSet("housing_issue_type", housing_issue_label(latest)))
        if DEPOSIT_QUESTION_RE.search(normalise(latest)):
            dispatcher.utter_message(text=DEPOSIT_RULES_TEXT)
            return events + [SlotSet("handled_elsewhere", True)] + remember_topic("housing")
        # The LLM picks this flow for "how do I report the move?" or "where do I ask for that
        # in that city?" (remission). No housing problem in the message: answer what was asked.
        norm = normalise(latest)
        if not HOUSING_PROBLEM_RE.search(norm) and not HOUSING_CUE_RE.search(norm):
            reply = answer_free_text(latest, Memory(tracker))
            if reply and getattr(reply, "topic", None) not in (None, "housing"):
                dispatcher.utter_message(text=reply)
                return events + [SlotSet("handled_elsewhere", True)] + remember_topic(reply.topic)
        if not tracker.get_slot("housing_municipality"):
            # The city in this message, or one named in the last few messages ("a room in Groningen").
            for text in reversed(user_messages(tracker)[-3:]):
                city = extract_dutch_city(text, preps="in|to")
                if city:
                    events.append(SlotSet("housing_municipality", city))
                    break
        return events


class ActionValidateHousingIssue(Action):
    """Validate the issue description; a correction of the city while we ask is taken too."""

    def name(self) -> str:
        return "action_validate_housing_issue"

    def run(self, dispatcher: CollectingDispatcher, tracker: Tracker, domain: Dict[str, Any]) -> Events:
        raw = tracker.get_slot("housing_issue_type")
        latest = latest_text(tracker)
        norm = normalise(raw)

        # "sorry, not Utrecht, Amersfoort" while we ask for the issue: update the city, ask again.
        city = housing_city_in(latest) if latest else None
        current = tracker.get_slot("housing_municipality")
        if city and normalise(city) != normalise(current) and not HOUSING_CUE_RE.search(normalise(latest)):
            dispatcher.utter_message(text=f"Got it, {city}.")
            return [SlotSet("answer_valid", False), SlotSet("housing_municipality", city),
                    SlotSet("housing_issue_type", None)]
        city_events = [SlotSet("housing_municipality", city)] if city and normalise(city) != normalise(current) else []

        if not norm or is_gibberish(raw):
            return rejected(tracker, SlotSet("housing_issue_type", None))
        if mentions_violence(raw) or mentions_violence(latest):
            dispatcher.utter_message(text=VIOLENCE_SAFETY_TEXT)
            return accepted(*city_events)
        if HOUSING_CUE_RE.search(norm):
            return accepted(*city_events)
        if is_clearly_off_topic(raw) or (set(norm.split()) & OFF_TOPIC_KEYWORDS):
            if failed_attempts(tracker) <= 2:
                dispatcher.utter_message(text=SETTLENL_SCOPE_TEXT)
            return rejected(tracker, SlotSet("housing_issue_type", None))
        return accepted(*city_events)


class ActionHandleHousingIssue(Action):
    """Point the user to the right municipal desk for a landlord or employer-housing issue."""

    def name(self) -> str:
        return "action_handle_housing_issue"

    def run(self, dispatcher: CollectingDispatcher, tracker: Tracker, domain: Dict[str, Any]) -> Events:
        raw_city = tracker.get_slot("housing_municipality")
        # The most recent city the user stated wins over a slot the LLM filled from an older message.
        stated = next((c for c in map(housing_city_in, reversed(user_messages(tracker)[-4:])) if c), None)
        from_user = bool(stated and raw_city and normalize_municipality(raw_city)[2])
        if from_user:
            raw_city = stated
        display, info, valid = normalize_municipality(raw_city)
        latest = latest_text(tracker)

        # The LLM may invent a city (e.g. copy "Huissen" from an example): accept only a city the
        # user named in this conversation, or one we confirmed earlier.
        texts = user_messages(tracker)
        if valid and display and texts and not from_user and not (
            any(city_mentioned_in(t, display) for t in texts[-6:])
            or normalise(tracker.get_slot("last_municipality")) == normalise(display)
        ):
            return [SlotSet("answer_valid", False), SlotSet("housing_municipality", None)]

        if not valid or not display or not info:
            if is_clearly_off_topic(raw_city) and failed_attempts(tracker) <= 2:
                dispatcher.utter_message(text=SETTLENL_SCOPE_TEXT)
            return rejected(tracker, SlotSet("housing_municipality", None))

        raw_issue = tracker.get_slot("housing_issue_type")
        issue = raw_issue if raw_issue and HOUSING_CUE_RE.search(normalise(raw_issue)) else (
            "this landlord or employer housing issue"
        )
        housing_type, deduction = tracker.get_slot("housing_type"), tracker.get_slot("housing_deduction")
        if housing_type and housing_type.lower() not in issue.lower():
            issue = f"{housing_type} ({issue})"
        if deduction and deduction.lower() not in issue.lower():
            issue = f"{issue}, with {deduction} deducted"

        violent = mentions_violence(raw_issue) or mentions_violence(latest)
        dispatcher.utter_message(text=build_housing_desk_text(display, info, issue, violent))
        return accepted(SlotSet("housing_municipality", display), *remember_city(display, info),
                        *remember_topic("housing"))
