"""Shared yes/no handling and closing actions."""

from __future__ import annotations

import re
from typing import Any, Dict, List

from rasa_sdk import Action, Tracker
from rasa_sdk.events import SlotSet
from rasa_sdk.executor import CollectingDispatcher

from .nlp import is_gibberish, normalise
from .knowledge import normalize_municipality, parse_stay_duration
from .classify import GUIDE_INTENT_RE, is_clearly_off_topic
from .content import GOODBYE_TEXT, SETTLENL_SCOPE_TEXT
from .router import new_question_answer


class ActionDeclineGuideAck(Action):
    """Say 'no problem' after a declined guide, unless we just answered a new question instead."""

    def name(self) -> str:
        return "action_decline_guide_ack"

    def run(self, dispatcher: CollectingDispatcher, tracker: Tracker, domain: Dict[str, Any]) -> List[Dict[str, Any]]:
        if tracker.get_slot("new_question_answered"):
            return [SlotSet("new_question_answered", False)]
        dispatcher.utter_message(text="No problem! You can check the website whenever you're ready.")
        return []


class ActionGoodbyeUnlessAnswered(Action):
    """Say goodbye after 'anything else? -> no', unless we just answered a new question instead."""

    def name(self) -> str:
        return "action_goodbye_unless_answered"

    def run(self, dispatcher: CollectingDispatcher, tracker: Tracker, domain: Dict[str, Any]) -> List[Dict[str, Any]]:
        if tracker.get_slot("new_question_answered"):
            return [SlotSet("new_question_answered", False)]
        dispatcher.utter_message(text=GOODBYE_TEXT)
        return []


class ActionValidateBooleanReply(Action):
    """Conservative guard rejecting clear off-topic/gibberish on yes/no prompts,
    while smartly accepting a Dutch city name or duration update on the registration guide prompt."""

    def name(self) -> str:
        return "action_validate_boolean_reply"

    def run(
        self,
        dispatcher: CollectingDispatcher,
        tracker: Tracker,
        domain: Dict[str, Any],
    ) -> List[Dict[str, Any]]:
        latest = (tracker.latest_message.get("text") or "").strip()
        # A new question instead of a yes/no ("a year later he won't return the deposit",
        # "what if I ignore this one too?"): answer it and close the yes/no step quietly.
        new_answer = new_question_answer(latest)
        if new_answer and not normalize_municipality(latest)[2]:
            dispatcher.utter_message(text=new_answer)
            answered: List[Dict[str, Any]] = [SlotSet("boolean_reply_valid", True), SlotSet("boolean_attempts", 0)]
            for slot in ("want_housing_guide", "want_registration_guide", "want_move_guide", "anything_else"):
                if tracker.get_slot(slot) is not None:
                    answered.append(SlotSet(slot, False))
            answered.append(SlotSet("new_question_answered", True))
            return answered
        # "so do I need to register in the BRP?" on the guide offer means yes.
        guide_yes: List[Dict[str, Any]] = []
        norm_latest = normalise(latest)
        if latest and GUIDE_INTENT_RE.search(norm_latest) and not re.match(r"^(?:no|nope|nah|not)\b", norm_latest):
            for slot in ("want_housing_guide", "want_registration_guide", "want_move_guide"):
                if tracker.get_slot(slot) is False:
                    guide_yes.append(SlotSet(slot, True))
        if guide_yes:
            return [SlotSet("boolean_reply_valid", True), SlotSet("boolean_attempts", 0)] + guide_yes
        if latest and (is_gibberish(latest) or is_clearly_off_topic(latest)):
            attempts = (tracker.get_slot("boolean_attempts") or 0) + 1
            if attempts <= 2:
                if is_clearly_off_topic(latest):
                    dispatcher.utter_message(text=SETTLENL_SCOPE_TEXT)
                else:
                    dispatcher.utter_message(text="Sorry, I didn't catch a yes or no answer.")
            return [
                SlotSet("boolean_reply_valid", False),
                SlotSet("boolean_attempts", attempts),
            ]

        events: List[Dict[str, Any]] = [
            SlotSet("boolean_reply_valid", True),
            SlotSet("boolean_attempts", 0),
        ]

        # If we're in check_permit_and_registration asking whether they want the guide,
        # handle two natural user replies smoothly:
        # 1) Naming their Dutch city directly (e.g. "I want to live in Nijmegen") -> treat as Yes + fill city!
        # 2) Updating stay duration to > 4 months (e.g. "yes, if I stay longer than 4 months") -> clarify BRP rule!
        if latest and tracker.get_slot("eu_citizen") is not None:
            city_disp, city_info, city_valid = normalize_municipality(latest)
            if city_valid and city_disp and city_info:
                events.extend([
                    SlotSet("want_registration_guide", True),
                    SlotSet("municipality", city_disp),
                    SlotSet("last_municipality", city_disp),
                    SlotSet("municipality_valid", True),
                    SlotSet("municipality_website", city_info["registration_url"]),
                    SlotSet("municipality_housing_url", city_info["housing_url"]),
                    SlotSet("municipality_phone", city_info["phone"]),
                ])
            if (
                tracker.get_slot("stay_duration") == "less_than_4_months"
                and parse_stay_duration(latest) == "more_than_4_months"
            ):
                eu_flag = bool(tracker.get_slot("eu_citizen"))
                if eu_flag:
                    dispatcher.utter_message(
                        text=(
                            "Good catch! If you stay **longer than 4 months** as an EU/EEA/Swiss citizen, "
                            "you still don't need a residence permit, **but you must register in the BRP** "
                            "at your municipality within 5 days of arrival to get your BSN."
                        )
                    )
                else:
                    dispatcher.utter_message(
                        text=(
                            "Good catch! If you stay **longer than 4 months** as a non-EU/EEA citizen, "
                            "you will likely need a residence permit through the **IND** (`ind.nl`) and "
                            "must register in the **BRP** at your municipality after arriving."
                        )
                    )
                events.extend([
                    SlotSet("stay_duration", "more_than_4_months"),
                    SlotSet("want_registration_guide", True),
                ])

        return events
