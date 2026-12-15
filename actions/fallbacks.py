"""Pattern actions: free-text fallback (chitchat, search, cannot-handle), cancel and handoff.

pattern_chitchat, pattern_search and pattern_cannot_handle all run `action_answer_free_text`:
answer with the deterministic router if it can, otherwise explain the scope or ask to rephrase.
"""

from __future__ import annotations

import re
from typing import Any, Dict

from rasa_sdk import Action, Tracker
from rasa_sdk.events import SlotSet
from rasa_sdk.executor import CollectingDispatcher

from .nlp import has_real_words, is_gibberish, normalise
from .classify import (
    GOODBYE_SHORT_RE,
    TOPIC_SWITCH_PREFIX_RE,
    has_conversational_reply_signal,
    has_off_topic_override,
    is_clearly_off_topic,
    is_top_level_off_topic,
)
from .content import (
    CAPABILITIES_TEXT,
    DECLINE_GUIDE_TEXT,
    FLOW_CANCELLED_TEXT,
    GOODBYE_TEXT,
    GRATITUDE_TEXT,
    GREET_TEXT,
    HANDOFF_TEXT,
    NOT_RECOGNISED_TEXT,
    REPHRASE_TEXT,
    SETTLENL_SCOPE_TEXT,
    STARTER_BUTTONS,
    build_letter_action_steps,
    country_note,
    rephrase_referral_text,
)
from .permit import CHANGE_COUNTRY_RE, CHANGE_COUNTRY_TEXT, country_events, recheck_permit, stated_country
from .dialogue import move_city_correction
from .router import Reply, answer_free_text, bare_country_reply, is_polite_no, why_answer
from .state import (
    Events,
    Memory,
    active_flow,
    canceled_flow,
    cannot_handle_reason,
    collecting,
    latest_text,
    llm_started_flow,
    remember_topic,
    richest_letter_text,
)

_EXPLICIT_STOP_RE = re.compile(
    r"\b(cancel|stop|never\s*mind|nevermind|forget\s+(?:it|that|about\s+it)|quit|exit|"
    r"don\s*t\s+want|dont\s+want|no\s+longer|not\s+anymore|skip)\b",
    re.I,
)


_BYE_RE = re.compile(r"\b(?:bye|goodbye|good\s+bye|that\s*s\s+(?:all|everything|it\s+for\s+now)|see\s+you)\b")


def utter_reply(dispatcher: CollectingDispatcher, reply: str) -> Events:
    """Say a router answer and remember its topic."""
    if reply in (GREET_TEXT, CAPABILITIES_TEXT, SETTLENL_SCOPE_TEXT, GOODBYE_TEXT):
        dispatcher.utter_message(text=reply, buttons=STARTER_BUTTONS)
    else:
        dispatcher.utter_message(text=reply)
    topic = getattr(reply, "topic", None)
    return remember_topic(topic) if topic else []


def rephrase_or_refer(dispatcher: CollectingDispatcher, tracker: Tracker) -> Events:
    """Ask to rephrase; after three unclear messages in a row, refer to the municipality instead."""
    count = int(tracker.get_slot("rephrase_count") or 0) + 1
    if count > 2:
        memory = Memory(tracker)
        dispatcher.utter_message(text=rephrase_referral_text(memory.city, memory.city_phone, memory.city_website))
        return [SlotSet("rephrase_count", 0)]
    dispatcher.utter_message(text=REPHRASE_TEXT)
    return [SlotSet("rephrase_count", count)]


class ActionAnswerFreeText(Action):
    """Answer a message no flow handled: router answer, else scope text or a rephrase request."""

    def name(self) -> str:
        return "action_answer_free_text"

    def run(self, dispatcher: CollectingDispatcher, tracker: Tracker, domain: Dict[str, Any]) -> Events:
        message = latest_text(tracker)
        if not message or is_gibberish(message):
            return rephrase_or_refer(dispatcher, tracker)

        reply = answer_free_text(message, Memory(tracker), collecting(tracker))
        if reply:
            return utter_reply(dispatcher, reply) + [SlotSet("rephrase_count", 0)]

        norm = normalise(message)
        coherent = len(norm.split()) >= 4 and has_real_words(norm, min_words=4)
        not_supported = cannot_handle_reason(tracker) in {"cannot_handle_chitchat", "cannot_handle_not_supported"}
        if not_supported or coherent or is_top_level_off_topic(message):
            dispatcher.utter_message(text=SETTLENL_SCOPE_TEXT, buttons=STARTER_BUTTONS)
            return [SlotSet("rephrase_count", 0)]
        return rephrase_or_refer(dispatcher, tracker)


class ActionHandleHumanHandoff(Action):
    """Replace Rasa's default 'cannot connect you to a human' with safety help or an in-scope answer."""

    def name(self) -> str:
        return "action_handle_human_handoff"

    def run(self, dispatcher: CollectingDispatcher, tracker: Tracker, domain: Dict[str, Any]) -> Events:
        reply = answer_free_text(latest_text(tracker), Memory(tracker))
        if reply and reply != SETTLENL_SCOPE_TEXT:
            return utter_reply(dispatcher, reply)
        dispatcher.utter_message(text=HANDOFF_TEXT)
        return []


def _keep(*events: Dict[str, Any]) -> Events:
    return [SlotSet("cancel_mode", "keep"), *events]


POLITE_NO_TEXT = "No problem! Is there anything else I can help you with?"


def _cancel(followup: str = None) -> Events:
    return [SlotSet("cancel_mode", "cancel"), SlotSet("cancel_followup_text", followup)]


class ActionCheckCancel(Action):
    """Decide whether pattern_cancel_flow really cancels, BEFORE anything is cancelled.

    The LLM issues CancelFlow for many things that are not "stop": gibberish, unrecognised
    answers, corrections, thanks, new questions. Those keep the flow (it asks its question again)
    or cancel it and answer the new question. Only a genuine "stop / never mind" just stops.
    Sets `cancel_mode` to "keep" or "cancel" (with `cancel_followup_text` to say afterwards).
    """

    def name(self) -> str:
        return "action_check_cancel"

    def run(self, dispatcher: CollectingDispatcher, tracker: Tracker, domain: Dict[str, Any]) -> Events:
        message = latest_text(tracker)
        norm = normalise(message)
        memory = Memory(tracker)
        if not message:
            return _cancel()
        if is_gibberish(message):
            dispatcher.utter_message(text=REPHRASE_TEXT)
            return _keep()

        # Explicit goodbyes ("no, that's all thanks") close politely before polite-no.
        if GOODBYE_SHORT_RE.match(norm) and not llm_started_flow(tracker):
            return _cancel(GOODBYE_TEXT)

        # "no thanks" to an offer: a polite no, not "thanks" and not a topic switch.
        if is_polite_no(norm):
            return _cancel(POLITE_NO_TEXT)

        # Permit country corrections ("no im from turkey", "I'll use my Mexican passport") MUST run
        # BEFORE TOPIC_SWITCH_PREFIX_RE so "no ..." does not cancel check_permit_and_registration.
        flow = canceled_flow(tracker) or active_flow(tracker)
        if flow == "check_permit_and_registration":
            country, is_eu = stated_country(message)
            if country and is_eu is not None and country != tracker.get_slot("nationality"):
                dispatcher.utter_message(text=country_note(country, is_eu, correction=True))
                return _keep(*country_events(country, is_eu), SlotSet("answer_valid", False))
            if CHANGE_COUNTRY_RE.search(norm):
                dispatcher.utter_message(text=CHANGE_COUNTRY_TEXT)
                return _keep()

        # Letter-action follow-up ("what actions must I take based on the letter?") when offer_more_help is cancelled.
        if re.search(r"\b(action|actions|steps?|detail|details|do\s+next|must\s+i\s+take|need\s+to\s+do)\b", norm):
            letter = richest_letter_text(tracker)
            if letter and re.search(r"\b(letter|bill|tax|screenshot|this|it|that)\b", norm):
                return _cancel(build_letter_action_steps(letter)) + remember_topic("letter")

        # "never mind, what is DUO?": cancel, but answer the new question instead of only "stopped".
        switch = TOPIC_SWITCH_PREFIX_RE.match(message)
        if switch and not llm_started_flow(tracker):
            followup = answer_free_text(switch.group(1), memory)
            if followup:
                return _cancel(followup) + (remember_topic(followup.topic) if followup.topic else [])

        why = why_answer(norm)
        if why:
            dispatcher.utter_message(text=why)
            return _keep()

        # "bye now, dziekuje!": close politely rather than "I've stopped that".
        if _BYE_RE.search(norm) and not llm_started_flow(tracker):
            return _cancel(GOODBYE_TEXT)

        explicit_stop = bool(_EXPLICIT_STOP_RE.search(norm))
        if explicit_stop:
            return _cancel()

        recheck = recheck_permit(message, memory) or (
            move_city_correction(message, memory, tracker) if flow == "offer_guide" else None)
        if recheck:
            text, events = recheck
            dispatcher.utter_message(text=text)
            return _keep(*events)

        if not llm_started_flow(tracker):
            reply = answer_free_text(message, memory, collecting(tracker))
            # "That's clear now, thanks" during ask_tax_info closes the tax question cleanly.
            if flow == "ask_tax_info" and (
                reply == GRATITUDE_TEXT
                or re.search(r"\b(clear|got it|makes sense|understand|understood)\b", norm)
            ):
                return _cancel("Glad that helped! Is there anything else I can help you with today?")
            # A greeting or "thanks" mid-flow: reply briefly and keep the flow (it asks again).
            if reply in (GREET_TEXT, GRATITUDE_TEXT):
                dispatcher.utter_message(text="Hi!" if reply == GREET_TEXT else "You're welcome!")
                return _keep()
            # A bare nationality when we asked for something else (e.g. a city): ask again.
            if reply and bare_country_reply(message) and len(norm.split()) <= 4:
                dispatcher.utter_message(text=NOT_RECOGNISED_TEXT)
                return _keep()
            # A new in-scope question (or a safety issue): stop the flow and answer it.
            if reply:
                return _cancel(reply) + (remember_topic(reply.topic) if isinstance(reply, Reply) and reply.topic else [])

        if has_off_topic_override(message) or is_clearly_off_topic(message):
            dispatcher.utter_message(text=SETTLENL_SCOPE_TEXT)
            return _keep()
        # A short answer we didn't recognise (e.g. "Atlantis" as a city) is a failed answer, not "stop".
        if len(norm.split()) <= 3 and not has_conversational_reply_signal(message):
            dispatcher.utter_message(text=NOT_RECOGNISED_TEXT)
            return _keep()
        return _cancel()


class ActionAfterCancel(Action):
    """After a flow was cancelled: answer the new question, or close in a way that fits the flow."""

    def name(self) -> str:
        return "action_after_cancel"

    def run(self, dispatcher: CollectingDispatcher, tracker: Tracker, domain: Dict[str, Any]) -> Events:
        followup = tracker.get_slot("cancel_followup_text")
        canceled = canceled_flow(tracker)
        if llm_started_flow(tracker) and not followup:
            pass  # the newly started flow answers; "I've stopped that" would only be noise
        elif followup:
            if followup.startswith("Glad that helped!"):
                dispatcher.utter_message(text=followup, buttons=STARTER_BUTTONS)
            else:
                dispatcher.utter_message(text=followup)
        elif canceled == "offer_more_help":
            dispatcher.utter_message(text=GOODBYE_TEXT, buttons=STARTER_BUTTONS)
        elif canceled in {"offer_guide", "refuse_credentials_action"}:
            dispatcher.utter_message(text=DECLINE_GUIDE_TEXT)
        else:
            dispatcher.utter_message(text=FLOW_CANCELLED_TEXT, buttons=STARTER_BUTTONS)
        return [SlotSet("cancel_followup_text", None), SlotSet("cancel_mode", None)]
