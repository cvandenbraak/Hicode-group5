"""Pattern actions: chitchat, search, cannot-handle and cancel handling."""

from __future__ import annotations

import re
from typing import Any, Dict, List

from rasa_sdk import Action, Tracker
from rasa_sdk.events import SlotSet
from rasa_sdk.executor import CollectingDispatcher

from .nlp import OFF_TOPIC_KEYWORDS, has_real_words, is_gibberish, normalise
from .classify import (
    EU_UNCERTAINTY_RE,
    GRATITUDE_RE,
    SMALL_TALK_RE,
    TOPIC_SWITCH_PREFIX_RE,
    has_conversational_reply_signal,
    has_off_topic_override,
    is_clearly_off_topic,
    is_top_level_off_topic,
)
from .content import SETTLENL_SCOPE_TEXT
from .router import answer_free_text, bare_country_reply, llm_started_flow


class ActionHandleChitchat(Action):
    """Distinguish genuine small talk / gratitude / mid-flow 'why' questions from off-topic & gibberish."""

    def name(self) -> str:
        return "action_handle_chitchat"

    def run(
        self,
        dispatcher: CollectingDispatcher,
        tracker: Tracker,
        domain: Dict[str, Any],
    ) -> List[Dict[str, Any]]:
        message = (tracker.latest_message.get("text") or "").strip()
        norm = normalise(message)
        tokens = set(norm.split())

        # 1a. "not sure" while we're asking about the length of stay (nationality already known)
        if (
            tracker.get_slot("nationality_valid")
            and not tracker.get_slot("stay_duration_valid")
            and EU_UNCERTAINTY_RE.search(norm)
            and not (tokens & {"eu", "eea", "country", "countries"})
        ):
            dispatcher.utter_message(
                text=(
                    "No problem—just go by your current plan. The key threshold is **4 months**: "
                    "longer than 4 months means BRP registration; 4 months or less means RNI if you need a BSN."
                )
            )
            return [SlotSet("rephrase_count", 0)]

        # 1b. Mid-flow EU/EEA country list clarification ("idk what's in the eu?")
        if EU_UNCERTAINTY_RE.search(norm):
            dispatcher.utter_message(
                text=(
                    "No problem! The EU/EEA includes the 27 EU countries (such as France, Germany, "
                    "Italy, Spain, Poland, Belgium, etc.) plus Norway, Iceland, Liechtenstein, and "
                    "Switzerland. You don't need to know—just tell me which country your passport "
                    "is from and I'll check for you!"
                )
            )
            return [SlotSet("rephrase_count", 0)]

        # 1. Mid-flow clarification questions ("Why do you need to know if I'm an EU citizen?")
        if re.search(r"\bwhy\b", norm) and (
            tokens
            & {
                "need",
                "ask",
                "asking",
                "want",
                "know",
                "eu",
                "eea",
                "citizen",
                "country",
                "nationality",
                "stay",
                "month",
                "months",
                "city",
                "municipality",
                "location",
                "reason",
            }
        ):
            if tokens & {"eu", "eea", "citizen", "country", "nationality"}:
                dispatcher.utter_message(
                    text=(
                        "I ask because EU/EEA and Swiss citizens do not need a Dutch residence "
                        "permit, whereas non-EU citizens staying longer than 4 months usually do."
                    )
                )
            elif tokens & {"stay", "month", "months", "long", "duration"}:
                dispatcher.utter_message(
                    text=(
                        "I ask because stays longer than 4 months require resident registration "
                        "in the BRP, while stays of 4 months or less use the non-residents "
                        "register (RNI) if you need a BSN."
                    )
                )
            elif tokens & {"city", "municipality", "location"}:
                dispatcher.utter_message(
                    text=(
                        "I ask because local taxes, registration links, and landlord reporting "
                        "desks depend on your specific Dutch municipality."
                    )
                )
            else:
                dispatcher.utter_message(
                    text=(
                        "I only ask for basic details needed to give you the right Dutch rules "
                        "and local municipality links—please never share personal details like "
                        "your name, BSN, or DigiD login."
                    )
                )
            return [SlotSet("rephrase_count", 0)]

        # 2. Gibberish mistakenly routed to chitchat -> run rephrase/referral loop
        if is_gibberish(message):
            count = (tracker.get_slot("rephrase_count") or 0) + 1
            if count > 2:
                last_muni = tracker.get_slot("last_municipality")
                phone = tracker.get_slot("municipality_phone")
                website = tracker.get_slot("municipality_website")
                if last_muni and phone and website:
                    dispatcher.utter_message(
                        text=(
                            f"I'm sorry, I'm still having trouble understanding. You can contact "
                            f"the Municipality of {last_muni} ({phone} or {website}), or try "
                            "asking your question in another way."
                        )
                    )
                else:
                    dispatcher.utter_message(
                        text=(
                            "I'm sorry, I'm still having trouble understanding. For personal "
                            "help, you can contact your local municipality (for example Nijmegen "
                            "on 14 024 or nijmegen.nl) or call 1400 for general government "
                            "information. You can also try asking me in a different way."
                        )
                    )
                return [SlotSet("rephrase_count", 0)]
            dispatcher.utter_message(text="Sorry, I didn't quite catch that—could you rephrase it?")
            return [SlotSet("rephrase_count", count)]

        # 3. Genuine gratitude (without off-topic request words)
        if GRATITUDE_RE.search(norm) and not (tokens & OFF_TOPIC_KEYWORDS):
            dispatcher.utter_message(
                text=(
                    "You're welcome! I'm here whenever you have a question about official Dutch "
                    "letters or terms, local taxes, permits and registration, DigiD/moving, "
                    "or housing issues."
                )
            )
            return [SlotSet("rephrase_count", 0)]

        # 4. Genuine social small talk / bot identity (no trailing '?' to avoid double-questions)
        if SMALL_TALK_RE.search(norm) and not (tokens & OFF_TOPIC_KEYWORDS):
            dispatcher.utter_message(
                text=(
                    "I'm SettleNL, an assistant that helps newcomers in the Netherlands with "
                    "official Dutch letters and terms, local taxes, permits and registration, "
                    "DigiD/moving, and housing issues."
                )
            )
            return [SlotSet("rephrase_count", 0)]

        # 5. In-scope recoveries (goodbye, referrals, scams, terms, taxes...) before the scope text
        recovered = answer_free_text(message)
        if recovered:
            dispatcher.utter_message(text=recovered)
            return [SlotSet("rephrase_count", 0)]

        # 6. Everything else (e.g. "I would like to order a pizza", "Where can I buy a used bicycle?")
        dispatcher.utter_message(text=SETTLENL_SCOPE_TEXT)
        return [SlotSet("rephrase_count", 0)]


class ActionCheckCancelOffTopic(Action):
    """Decide what pattern_cancel_flow should do BEFORE the active flow is actually cancelled.

    Sets `cancel_mode`:
    - "gibberish": keyboard mash -> ask to rephrase and keep the flow
    - "handled":   a mid-flow "why do you need...?" (or similar) was answered -> keep the flow
    - "off_topic": coherent off-topic request -> show scope text and keep the flow
    - "cancel":    a genuine "stop / never mind" -> cancel the flow
    """

    def name(self) -> str:
        return "action_check_cancel_off_topic"

    def run(
        self,
        dispatcher: CollectingDispatcher,
        tracker: Tracker,
        domain: Dict[str, Any],
    ) -> List[Dict[str, Any]]:
        message = (tracker.latest_message.get("text") or "").strip()
        norm = normalise(message)
        if message and is_gibberish(message):
            return [SlotSet("cancel_mode", "gibberish"), SlotSet("cancel_was_off_topic", False)]
        # "never mind, what is DUO?" / "actually my landlord in Breda won't fix the heating":
        # cancel the flow, but answer the new question instead of only saying "stopped".
        m_switch = TOPIC_SWITCH_PREFIX_RE.match(message)
        if m_switch and not llm_started_flow(tracker):
            followup = answer_free_text(m_switch.group(1))
            if followup:
                return [
                    SlotSet("cancel_mode", "cancel"),
                    SlotSet("cancel_was_off_topic", False),
                    SlotSet("cancel_followup_text", followup),
                ]
        if message and re.search(r"\bwhy\b", norm):
            recovered = answer_free_text(message)
            if recovered:
                dispatcher.utter_message(text=recovered)
                return [SlotSet("cancel_mode", "handled"), SlotSet("cancel_was_off_topic", False)]
        is_explicit_stop = bool(re.search(
            r"\b(cancel|stop|never\s*mind|nevermind|forget\s+(?:it|that|about\s+it)|quit|exit|"
            r"don\s*t\s+want|dont\s+want|no\s+longer|not\s+anymore|skip)\b",
            norm,
        ))
        if message and not is_explicit_stop and not llm_started_flow(tracker):
            recovered = answer_free_text(message)
            # A greeting or "thanks" mid-flow: reply briefly and keep the flow (it asks again).
            if recovered and recovered.startswith(("Hi! I'm SettleNL", "You're welcome!")):
                dispatcher.utter_message(text="You're welcome!" if recovered.startswith("You're") else "Hi!")
                return [SlotSet("cancel_mode", "handled"), SlotSet("cancel_was_off_topic", False)]
            # A bare nationality when we asked for something else (e.g. a city): ask again.
            if recovered and bare_country_reply(message) and len(norm.split()) <= 4:
                dispatcher.utter_message(text="Sorry, I didn't recognise that answer.")
                return [SlotSet("cancel_mode", "handled"), SlotSet("cancel_was_off_topic", False)]
            # A new in-scope question (or a safety issue): stop the flow and answer it.
            if recovered:
                return [
                    SlotSet("cancel_mode", "cancel"),
                    SlotSet("cancel_was_off_topic", False),
                    SlotSet("cancel_followup_text", recovered),
                ]
        if message and not is_explicit_stop and (has_off_topic_override(message) or is_clearly_off_topic(message)):
            return [SlotSet("cancel_mode", "off_topic"), SlotSet("cancel_was_off_topic", True)]
        # A short answer we simply didn't recognise (e.g. "Atlantis" as a city) is a failed answer,
        # not a request to stop: keep the flow so it asks the question again.
        if (
            message
            and not is_explicit_stop
            and len(norm.split()) <= 3
            and not has_conversational_reply_signal(message)
        ):
            dispatcher.utter_message(text="Sorry, I didn't recognise that answer.")
            return [SlotSet("cancel_mode", "handled"), SlotSet("cancel_was_off_topic", False)]
        return [SlotSet("cancel_mode", "cancel"), SlotSet("cancel_was_off_topic", False)]


class ActionUtterCancelFollowup(Action):
    """After cancelling a flow on a topic switch, answer the new question and clear the stored text."""

    def name(self) -> str:
        return "action_utter_cancel_followup"

    def run(
        self,
        dispatcher: CollectingDispatcher,
        tracker: Tracker,
        domain: Dict[str, Any],
    ) -> List[Dict[str, Any]]:
        text = tracker.get_slot("cancel_followup_text")
        if text:
            dispatcher.utter_message(text=text)
        return [SlotSet("cancel_followup_text", None)]


class ActionHandleSearchFallback(Action):
    """Recover clear in-scope queries routed to pattern_search before returning scope text."""

    def name(self) -> str:
        return "action_handle_search_fallback"

    def run(
        self,
        dispatcher: CollectingDispatcher,
        tracker: Tracker,
        domain: Dict[str, Any],
    ) -> List[Dict[str, Any]]:
        message = (tracker.latest_message.get("text") or "").strip()
        recovered = answer_free_text(message)
        if recovered:
            dispatcher.utter_message(text=recovered)
            return [SlotSet("rephrase_count", 0)]
        dispatcher.utter_message(text=SETTLENL_SCOPE_TEXT)
        return [SlotSet("rephrase_count", 0)]


class ActionClassifyCannotHandle(Action):
    """Distinguish coherent out-of-scope requests from in-scope recoveries and gibberish/unclear messages."""

    def name(self) -> str:
        return "action_classify_cannot_handle"

    def run(
        self,
        dispatcher: CollectingDispatcher,
        tracker: Tracker,
        domain: Dict[str, Any],
    ) -> List[Dict[str, Any]]:
        message = (tracker.latest_message.get("text") or "").strip()
        recovered = answer_free_text(message)
        if recovered:
            dispatcher.utter_message(text=recovered)
            return [
                SlotSet("cannot_handle_out_of_scope", False),
                SlotSet("cannot_handle_handled", True),
                SlotSet("rephrase_count", 0),
            ]
        norm = normalise(message)
        coherent_sentence = (
            not is_gibberish(message)
            and len(norm.split()) >= 4
            and has_real_words(norm, min_words=4)
        )
        if is_top_level_off_topic(message) or coherent_sentence:
            return [
                SlotSet("cannot_handle_out_of_scope", True),
                SlotSet("cannot_handle_handled", False),
                SlotSet("rephrase_count", 0),
            ]
        return [
            SlotSet("cannot_handle_out_of_scope", False),
            SlotSet("cannot_handle_handled", False),
        ]


class ActionCountFailedAttempt(Action):
    """Counts 'could you rephrase?' turns so the bot can refer after 2 fails."""

    def name(self) -> str:
        return "action_count_failed_attempt"

    def run(
        self,
        dispatcher: CollectingDispatcher,
        tracker: Tracker,
        domain: Dict[str, Any],
    ) -> List[Dict[str, Any]]:
        count = (tracker.get_slot("rephrase_count") or 0) + 1
        return [SlotSet("rephrase_count", count)]
