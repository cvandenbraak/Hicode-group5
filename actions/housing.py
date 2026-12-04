"""Actions for the report_housing_issue flow."""

from __future__ import annotations

from typing import Any, Dict, List

from rasa_sdk import Action, Tracker
from rasa_sdk.events import SlotSet
from rasa_sdk.executor import CollectingDispatcher

from .nlp import OFF_TOPIC_KEYWORDS, is_gibberish, normalise
from .knowledge import city_mentioned_in, extract_dutch_city, normalize_municipality
from .classify import HOUSING_CUE_RE, HOUSING_PROBLEM_RE, is_clearly_off_topic, mentions_violence
from .content import SETTLENL_SCOPE_TEXT, VIOLENCE_SAFETY_TEXT, build_housing_desk_text, housing_issue_label
from .router import user_messages


class ActionPrefillHousingIssue(Action):
    """Pre-fill the housing issue (and city) from the opening message so we don't ask for what was just said."""

    def name(self) -> str:
        return "action_prefill_housing_issue"

    def run(
        self,
        dispatcher: CollectingDispatcher,
        tracker: Tracker,
        domain: Dict[str, Any],
    ) -> List[Dict[str, Any]]:
        latest = (tracker.latest_message.get("text") or "").strip()
        norm = normalise(latest)
        events: List[Dict[str, Any]] = []
        if not latest or is_gibberish(latest):
            return events
        if not tracker.get_slot("housing_issue_type") and HOUSING_PROBLEM_RE.search(norm):
            events.append(SlotSet("housing_issue_type", housing_issue_label(latest)))
        if not tracker.get_slot("housing_municipality"):
            city = extract_dutch_city(latest, preps="in|to")
            if city:
                events.append(SlotSet("housing_municipality", city))
        return events


class ActionValidateHousingIssue(Action):
    """Validate housing issue description; reject off-topic/gibberish inputs."""

    def name(self) -> str:
        return "action_validate_housing_issue"

    def run(
        self,
        dispatcher: CollectingDispatcher,
        tracker: Tracker,
        domain: Dict[str, Any],
    ) -> List[Dict[str, Any]]:
        raw = tracker.get_slot("housing_issue_type")
        norm = normalise(raw)

        if not norm or is_gibberish(raw):
            attempts = (tracker.get_slot("housing_issue_attempts") or 0) + 1
            return [
                SlotSet("housing_issue_type", None),
                SlotSet("housing_issue_valid", False),
                SlotSet("housing_issue_attempts", attempts),
            ]

        latest = (tracker.latest_message.get("text") or "").strip()
        if mentions_violence(raw) or mentions_violence(latest):
            dispatcher.utter_message(text=VIOLENCE_SAFETY_TEXT)
            return [
                SlotSet("housing_issue_valid", True),
                SlotSet("housing_issue_attempts", 0),
            ]

        if HOUSING_CUE_RE.search(norm):
            return [
                SlotSet("housing_issue_valid", True),
                SlotSet("housing_issue_attempts", 0),
            ]

        if is_clearly_off_topic(raw) or (set(norm.split()) & OFF_TOPIC_KEYWORDS):
            attempts = (tracker.get_slot("housing_issue_attempts") or 0) + 1
            if attempts <= 2:
                dispatcher.utter_message(text=SETTLENL_SCOPE_TEXT)
            return [
                SlotSet("housing_issue_type", None),
                SlotSet("housing_issue_valid", False),
                SlotSet("housing_issue_attempts", attempts),
            ]

        return [
            SlotSet("housing_issue_valid", True),
            SlotSet("housing_issue_attempts", 0),
        ]


class ActionHandleHousingIssue(Action):
    """Guide users with landlord or employer-housing issues to the right municipal desk."""

    def name(self) -> str:
        return "action_handle_housing_issue"

    def run(
        self,
        dispatcher: CollectingDispatcher,
        tracker: Tracker,
        domain: Dict[str, Any],
    ) -> List[Dict[str, Any]]:
        raw_city = tracker.get_slot("housing_municipality") or tracker.get_slot("municipality")
        display, info, valid = normalize_municipality(raw_city)
        latest = (tracker.latest_message.get("text") or "").strip()

        # Guard against the LLM inventing a city (e.g. copying "Huissen" from an example) when the
        # user never named one: only accept a city the user actually mentioned in this conversation
        # or one we confirmed earlier.
        user_texts = user_messages(tracker)
        if valid and display and user_texts and not (
            any(city_mentioned_in(t, display) for t in user_texts[-6:])
            or normalise(tracker.get_slot("last_municipality")) == normalise(display)
        ):
            return [
                SlotSet("housing_municipality", None),
                SlotSet("municipality_valid", False),
            ]

        housing_type = tracker.get_slot("housing_type")
        raw_issue = tracker.get_slot("housing_issue_type")
        if raw_issue and HOUSING_CUE_RE.search(normalise(raw_issue)):
            issue = raw_issue
        else:
            issue = "this landlord or employer housing issue"
        deduction = tracker.get_slot("housing_deduction")

        if not valid or not display or not info:
            attempts = (tracker.get_slot("municipality_attempts") or 0) + 1
            if is_clearly_off_topic(raw_city) and attempts <= 2:
                dispatcher.utter_message(text=SETTLENL_SCOPE_TEXT)
            return [
                SlotSet("housing_municipality", None),
                SlotSet("municipality_valid", False),
                SlotSet("municipality_attempts", attempts),
            ]

        context_bits = issue
        if housing_type and housing_type.lower() not in context_bits.lower():
            context_bits = f"{housing_type} ({context_bits})"
        if deduction and deduction.lower() not in context_bits.lower():
            context_bits = f"{context_bits}, with {deduction} deducted"

        violent = mentions_violence(raw_issue) or mentions_violence(latest)
        msg = build_housing_desk_text(display, info, context_bits, violent)
        dispatcher.utter_message(text=msg)
        return [
            SlotSet("housing_municipality", display),
            SlotSet("last_municipality", display),
            SlotSet("municipality_valid", True),
            SlotSet("municipality_website", info["website"]),
            SlotSet("municipality_housing_url", info["housing_url"]),
            SlotSet("municipality_phone", info["phone"]),
            SlotSet("municipality_attempts", 0),
        ]
