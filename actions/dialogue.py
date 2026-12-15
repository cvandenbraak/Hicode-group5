"""The shared closing flows: the guide offer (offer_guide) and 'anything else?' (offer_more_help).

Every topic flow ends by linking to offer_guide, which offers the step-by-step guide for the
conversation's `last_topic` (registration, move or housing) and then links to offer_more_help.
"""

from __future__ import annotations

import re
from typing import Any, Dict, Optional

from rasa_sdk import Action, Tracker
from rasa_sdk.events import SlotSet
from rasa_sdk.executor import CollectingDispatcher

from .nlp import is_gibberish, normalise
from .knowledge import extract_dutch_city, normalize_municipality, parse_stay_duration
from .classify import GUIDE_INTENT_RE, is_clearly_off_topic
from .content import (
    DECLINE_GUIDE_TEXT,
    GOODBYE_TEXT,
    NO_YES_NO_TEXT,
    SETTLENL_SCOPE_TEXT,
    STARTER_BUTTONS,
    build_housing_desk_text,
    digid_move_text,
    housing_guide_text,
    move_guide_text,
    registration_steps_text,
    stay_upgrade_text,
)
from .housing import housing_city_in
from .permit import recheck_permit
from .router import new_question_answer
from .state import (
    Events,
    Memory,
    accepted,
    active_flow,
    failed_attempts,
    latest_text,
    only_collect_ran_this_turn,
    rejected,
    remember_city,
    remember_permit_facts,
    remember_topic,
)

_NO_START_RE = re.compile(r"^(?:no|nope|nah|not)\b")


def moved_city(latest: str, memory: Memory) -> Optional[str]:
    """"actually I'm moving to Ede instead of Nijmegen" after a move answer: the new city."""
    if memory.topic != "move" or not latest:
        return None
    # Only a correction ("actually", "instead", "not X"), not a new move question.
    if not re.search(r"\b(?:actually|instead|rather|not|meant|i\s+mean|wait|sorry|correction|change)\b", latest, re.I):
        return None
    named = extract_dutch_city(latest, preps="to|naar|into")
    if not named:
        return None
    display, info, valid = normalize_municipality(named)
    if valid and display and info and normalise(display) != normalise(memory.city):
        return display
    return None


def move_city_correction(latest: str, memory: Memory, tracker: Tracker):
    """The move answer for a corrected destination, as (text, events), or None."""
    new_city = moved_city(latest, memory)
    if not new_city:
        return None
    display, info, _ = normalize_municipality(new_city)
    from_abroad = bool(tracker.get_slot("moving_from_abroad"))
    text = f"Got it, you're moving to {display}. " + digid_move_text(
        display, info, None, None, from_abroad, "more_than_4_months")
    return text, remember_city(display, info)


class ActionValidateBooleanReply(Action):
    """Validate the answer to a yes/no question (the guide offer, or 'anything else?').

    Besides yes/no it understands:
    * a correction of the permit facts ("I said 3 months but actually it will be 6"): updated answer;
    * a new question instead of yes/no: answer it, take the question as "no";
    * on the guide offer: a Dutch city ("I'll live in Nijmegen"), "how do I register?" or a longer
      stay ("yes, if I stay longer than 4 months") count as yes.
    """

    def name(self) -> str:
        return "action_validate_boolean_reply"

    def run(self, dispatcher: CollectingDispatcher, tracker: Tracker, domain: Dict[str, Any]) -> Events:
        latest = latest_text(tracker)
        norm = normalise(latest)
        memory = Memory(tracker)
        asking = "want_guide" if active_flow(tracker) == "offer_guide" else "anything_else"
        on_guide = asking == "want_guide"

        recheck = recheck_permit(latest, memory)
        if recheck:
            text, events = recheck
            dispatcher.utter_message(text=text)
            return [SlotSet("answer_valid", False), SlotSet(asking, None), *events]

        # "sorry, not Utrecht, Amersfoort" after a housing answer: the desk for the corrected city.
        moved = housing_city_in(latest) if on_guide and memory.topic == "housing" and latest else None
        if moved and normalise(moved) != normalise(memory.city):
            display, info, valid = normalize_municipality(moved)
            if valid and display and info:
                dispatcher.utter_message(text=build_housing_desk_text(display, info, "your housing issue"))
                return [SlotSet("answer_valid", False), SlotSet(asking, None), *remember_city(display, info)]

        # "actually I'm moving to Ede instead" after a move answer: answer for the new city.
        moved = move_city_correction(latest, memory, tracker) if on_guide else None
        if moved:
            text, events = moved
            dispatcher.utter_message(text=text)
            return [SlotSet("answer_valid", False), SlotSet(asking, None), *events]

        is_city = bool(latest and normalize_municipality(latest)[2])
        new_answer = None if is_city else new_question_answer(latest, memory)
        if new_answer:
            dispatcher.utter_message(text=new_answer)
            topic = getattr(new_answer, "topic", None)
            return accepted(SlotSet(asking, False), SlotSet("new_question_answered", True),
                            *(remember_topic(topic) if topic else []))

        if on_guide and latest and GUIDE_INTENT_RE.search(norm) and not _NO_START_RE.match(norm):
            named = extract_dutch_city(latest, preps="in|to|at|for")
            display, info, valid = normalize_municipality(named) if named else (None, None, False)
            city_events = remember_city(display, info) if valid and display and info else []
            return accepted(SlotSet("want_guide", True), *city_events)

        if latest and (is_gibberish(latest) or is_clearly_off_topic(latest)):
            if failed_attempts(tracker) <= 2:
                dispatcher.utter_message(text=SETTLENL_SCOPE_TEXT if is_clearly_off_topic(latest) else NO_YES_NO_TEXT)
            return rejected(tracker, SlotSet(asking, None))

        events: Events = []
        if on_guide and is_city:
            display, info, _ = normalize_municipality(latest)
            events += [SlotSet("want_guide", True), *remember_city(display, info)]
        if on_guide and memory.stay_duration == "less_than_4_months" and parse_stay_duration(latest) == "more_than_4_months":
            dispatcher.utter_message(text=stay_upgrade_text(bool(memory.eu_citizen)))
            events += [SlotSet("want_guide", True),
                       *remember_permit_facts(memory.nationality, memory.eu_citizen, "more_than_4_months")]
        return accepted(*events)


class _YesNoHook:
    """`validate_<slot>` hook of the guide offer and 'anything else?' questions.

    Rasa runs it after every user message while the question is open, even when the LLM did not
    fill the slot (it set an unrelated slot, or skipped the question). If the message is a new
    question, a correction, a city or "how do I register?", fill the slot so the flow's
    validator (ActionValidateBooleanReply) handles the message instead of repeating the question.
    """

    slot = ""

    def name(self) -> str:
        return f"validate_{self.slot}"

    def run(self, dispatcher: CollectingDispatcher, tracker: Tracker, domain: Dict[str, Any]) -> Events:
        if tracker.get_slot(self.slot) is not None or not only_collect_ran_this_turn(tracker):
            return []
        latest = latest_text(tracker)
        if not latest or is_gibberish(latest):
            return []
        memory = Memory(tracker)
        norm = normalise(latest)
        on_guide = self.slot == "want_guide"
        meaningful = bool(
            recheck_permit(latest, memory)
            or new_question_answer(latest, memory)
            or (on_guide and (GUIDE_INTENT_RE.search(norm) or normalize_municipality(latest)[2]
                              or (memory.topic == "housing" and housing_city_in(latest))
                              or moved_city(latest, memory)))
        )
        return [SlotSet(self.slot, False)] if meaningful else []


class ValidateWantGuide(_YesNoHook, Action):
    slot = "want_guide"


class ValidateAnythingElse(_YesNoHook, Action):
    slot = "anything_else"


class ActionShowGuide(Action):
    """The step-by-step guide for the conversation's topic, in the remembered city."""

    def name(self) -> str:
        return "action_show_guide"

    def run(self, dispatcher: CollectingDispatcher, tracker: Tracker, domain: Dict[str, Any]) -> Events:
        memory = Memory(tracker)
        info = memory.city_info()
        display = memory.city if info else None
        topic = memory.topic
        if topic == "registration" and display:
            text = registration_steps_text(display, info)
        elif topic == "housing":
            text = housing_guide_text(display, info)
        else:
            text = move_guide_text(bool(tracker.get_slot("moving_from_abroad")), display, info)
        dispatcher.utter_message(text=text)
        return []


class ActionLookupMunicipalityInfo(Action):
    """Validate the city asked for by the registration guide and remember it."""

    def name(self) -> str:
        return "action_lookup_municipality_info"

    def run(self, dispatcher: CollectingDispatcher, tracker: Tracker, domain: Dict[str, Any]) -> Events:
        raw = tracker.get_slot("municipality")
        display, info, valid = normalize_municipality(raw)
        if valid and display and info:
            return accepted(SlotSet("municipality", display), *remember_city(display, info))
        if is_clearly_off_topic(raw) and failed_attempts(tracker) <= 2:
            dispatcher.utter_message(text=SETTLENL_SCOPE_TEXT)
        return rejected(tracker, SlotSet("municipality", None))


class ActionDeclineGuideAck(Action):
    """Say 'no problem' after a declined guide, unless we just answered a new question instead."""

    def name(self) -> str:
        return "action_decline_guide_ack"

    def run(self, dispatcher: CollectingDispatcher, tracker: Tracker, domain: Dict[str, Any]) -> Events:
        if tracker.get_slot("new_question_answered"):
            return [SlotSet("new_question_answered", False)]
        dispatcher.utter_message(text=DECLINE_GUIDE_TEXT)
        return []


class ActionGoodbyeUnlessAnswered(Action):
    """Say goodbye after 'anything else? -> no', unless we just answered a new question instead."""

    def name(self) -> str:
        return "action_goodbye_unless_answered"

    def run(self, dispatcher: CollectingDispatcher, tracker: Tracker, domain: Dict[str, Any]) -> Events:
        if tracker.get_slot("new_question_answered"):
            return [SlotSet("new_question_answered", False)]
        dispatcher.utter_message(text=GOODBYE_TEXT, buttons=STARTER_BUTTONS)
        return []
