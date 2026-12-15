"""Single-step answer actions (greeting, capabilities, goodbye, DigiD, WOZ, toeslagen, housing search, credentials)."""

from __future__ import annotations

import re
from typing import Any, Dict, Optional

from rasa_sdk import Action, Tracker
from rasa_sdk.events import SlotSet
from rasa_sdk.executor import CollectingDispatcher

from .nlp import is_gibberish, normalise
from .knowledge import normalize_municipality
from .classify import (
    CREDENTIALS_RE,
    GOODBYE_SHORT_RE,
    GREET_RE,
    TOESLAGEN_CUE_RE,
    has_domain_signal,
    has_off_topic_override,
    is_clearly_off_topic,
    is_scam_report,
    is_top_level_off_topic,
    mentions_distress,
    mentions_violence,
)
from .content import (
    CAPABILITIES_TEXT,
    DIGID_SETUP_BUTTONS,
    DISTRESS_SUPPORT_TEXT,
    GOODBYE_TEXT,
    GREET_TEXT,
    PROCEDURAL_TERM_GUIDES,
    REFUSE_CREDENTIALS_TEXT,
    REPHRASE_TEXT,
    SCAM_WARNING_TEXT,
    SETTLENL_SCOPE_TEXT,
    STARTER_BUTTONS,
    TOESLAGEN_BUTTONS,
    TOESLAGEN_TEXT,
    VIOLENCE_SAFETY_TEXT,
    WOZ_BUTTONS,
    build_letter_action_steps,
    registration_steps_text,
)
from .fallbacks import rephrase_or_refer, utter_reply
from .router import answer_free_text
from .state import Events, Memory, latest_text, remember_city, remember_topic, richest_letter_text


def answered_elsewhere(dispatcher: CollectingDispatcher, tracker: Tracker, on_topic: bool) -> Optional[Events]:
    """The LLM picked a one-step flow that doesn't fit the message: answer it properly instead.

    Credential requests always get the refusal. Otherwise, when the message is not about this
    flow's topic (`on_topic` False), the free-text router answers it if it can.
    """
    message = latest_text(tracker)
    if not message:
        return None
    has_creds = bool(CREDENTIALS_RE.search(message))
    if mentions_distress(message):
        text = DISTRESS_SUPPORT_TEXT + (f"\n\n{REFUSE_CREDENTIALS_TEXT}" if has_creds else "")
        dispatcher.utter_message(text=text)
        return []
    if mentions_violence(message):
        text = VIOLENCE_SAFETY_TEXT + (f"\n\n{REFUSE_CREDENTIALS_TEXT}" if has_creds else "")
        dispatcher.utter_message(text=text)
        return []
    if has_creds:
        dispatcher.utter_message(text=REFUSE_CREDENTIALS_TEXT)
        return remember_topic("move")
    if on_topic:
        return None
    reply = answer_free_text(message, Memory(tracker))
    if reply and reply not in (GREET_TEXT, GOODBYE_TEXT, SETTLENL_SCOPE_TEXT):
        return utter_reply(dispatcher, reply)
    return None


class ActionHandleGreet(Action):
    """Guard greet_user so off-topic or gibberish messages never get a fake greeting."""

    def name(self) -> str:
        return "action_handle_greet"

    def run(
        self,
        dispatcher: CollectingDispatcher,
        tracker: Tracker,
        domain: Dict[str, Any],
    ) -> Events:
        message = latest_text(tracker)
        norm = normalise(message)
        if not message or (GREET_RE.search(norm) and not has_off_topic_override(message)):
            dispatcher.utter_message(text=GREET_TEXT, buttons=STARTER_BUTTONS)
            return [SlotSet("rephrase_count", 0)]
        if is_gibberish(message):
            return rephrase_or_refer(dispatcher, tracker)
        handled = answered_elsewhere(dispatcher, tracker, on_topic=False)
        if handled is not None:
            return handled
        dispatcher.utter_message(text=SETTLENL_SCOPE_TEXT, buttons=STARTER_BUTTONS)
        return [SlotSet("rephrase_count", 0)]


class ActionHandleCapabilities(Action):
    """Guard explain_capabilities so off-topic requests receive clear scope guidance."""

    def name(self) -> str:
        return "action_handle_capabilities"

    def run(
        self,
        dispatcher: CollectingDispatcher,
        tracker: Tracker,
        domain: Dict[str, Any],
    ) -> Events:
        message = latest_text(tracker)
        norm = normalise(message)
        asks_caps = bool(
            re.search(r"\b(help|can you|what do you|what can|capabilities|topics|features|start|menu|options)\b", norm)
        )
        handled = answered_elsewhere(dispatcher, tracker, on_topic=asks_caps)
        if handled is not None:
            return handled
        if message and not asks_caps and (has_off_topic_override(message) or is_top_level_off_topic(message)):
            dispatcher.utter_message(text=SETTLENL_SCOPE_TEXT, buttons=STARTER_BUTTONS)
            return [SlotSet("rephrase_count", 0)]
        dispatcher.utter_message(text=CAPABILITIES_TEXT, buttons=STARTER_BUTTONS)
        return [SlotSet("rephrase_count", 0)]


class ActionHandleGoodbye(Action):
    """Guard end_conversation so off-topic inputs like 'Yes I would like to order a pizza' don't say Goodbye."""

    def name(self) -> str:
        return "action_handle_goodbye"

    def run(
        self,
        dispatcher: CollectingDispatcher,
        tracker: Tracker,
        domain: Dict[str, Any],
    ) -> Events:
        message = latest_text(tracker)
        if message and (has_off_topic_override(message) or is_clearly_off_topic(message)):
            dispatcher.utter_message(text=SETTLENL_SCOPE_TEXT, buttons=STARTER_BUTTONS)
            return [SlotSet("rephrase_count", 0)]
        if message and is_gibberish(message):
            dispatcher.utter_message(text=REPHRASE_TEXT)
            return []
        # Guard against the LLM misrouting a city reply (e.g. "I want to live in Nijmegen") to end_conversation
        if message:
            city_disp, city_info, city_valid = normalize_municipality(message)
            if city_valid and city_disp and city_info and not GOODBYE_SHORT_RE.match(normalise(message)):
                dispatcher.utter_message(text=registration_steps_text(city_disp, city_info))
                return remember_city(city_disp, city_info)
        # "can you go into more detail about ... the letter" is not a goodbye,
        # but an explicit "goodbye / bye" without a question mark always closes politely.
        explicit_bye = bool(re.search(r"\b(?:bye|goodbye|good\s+bye|see\s+you)\b", normalise(message))) and "?" not in message
        if message and not explicit_bye and not GOODBYE_SHORT_RE.match(normalise(message)) and has_domain_signal(message):
            norm_msg = normalise(message)
            letter = richest_letter_text(tracker)
            asks_letter_steps = bool(
                re.search(r"\b(letter|action|actions|steps?|detail|details|do\s+next|screenshot)\b", norm_msg)
            )
            if letter and asks_letter_steps:
                dispatcher.utter_message(text=build_letter_action_steps(letter))
            else:
                dispatcher.utter_message(
                    text=answer_free_text(message, Memory(tracker)) or CAPABILITIES_TEXT
                )
            return [SlotSet("rephrase_count", 0)]
        dispatcher.utter_message(text=GOODBYE_TEXT, buttons=STARTER_BUTTONS)
        return [SlotSet("rephrase_count", 0)]


class ActionExplainWozNotPayment(Action):
    """Reassure newcomers who see a large WOZ/grondslag figure (e.g. €313.000) and think they owe it."""

    def name(self) -> str:
        return "action_explain_woz_not_payment"

    def run(
        self,
        dispatcher: CollectingDispatcher,
        tracker: Tracker,
        domain: Dict[str, Any],
    ) -> Events:
        handled = answered_elsewhere(dispatcher, tracker, on_topic=bool(re.search(r"\b(woz|grondslag|waarde|value|\d{2,3}[.,]\d{3})\b", latest_text(tracker), re.I)))
        if handled is not None:
            return handled
        latest = latest_text(tracker)
        if latest and is_scam_report(latest):
            dispatcher.utter_message(text=SCAM_WARNING_TEXT)
            return []
        big_amt = re.search(r"(?:€\s?)?\d{2,3}\.\d{3}(?:,\d{2})?", latest)
        amt_text = f" (**{big_amt.group(0)}**)" if big_amt else ""
        msg = (
            f"Don't worry—you do **not** have to pay that huge amount{amt_text}!\n\n"
            "• That figure is the **WOZ-waarde** (or **grondslag/waarde**)—the municipality's "
            "estimated market value of the property, **not** a bill.\n"
            "• Look for **Bedrag** or **Totaal te betalen** on your letter to see the actual amount "
            "you need to pay (for municipal taxes, that is normally only a few hundred euros per year, "
            "such as waste tax *afvalstoffenheffing*).\n"
            "• If you are a **tenant** (*gebruiker*), you do **not** pay homeowner property tax (OZB) "
            "at all—the WOZ notice (*WOZ-beschikking gebruiker*) is mainly for your information."
        )
        dispatcher.utter_message(text=msg, buttons=WOZ_BUTTONS)
        return []


class ActionExplainToeslagen(Action):
    """Explain Dutch allowances (toeslagen), especially rent support (huurtoeslag) & healthcare allowance."""

    def name(self) -> str:
        return "action_explain_toeslagen"

    def run(
        self,
        dispatcher: CollectingDispatcher,
        tracker: Tracker,
        domain: Dict[str, Any],
    ) -> Events:
        handled = answered_elsewhere(dispatcher, tracker, on_topic=bool(TOESLAGEN_CUE_RE.search(normalise(latest_text(tracker)))))
        if handled is not None:
            return handled
        msg = TOESLAGEN_TEXT
        dispatcher.utter_message(text=msg, buttons=TOESLAGEN_BUTTONS)
        return []


class ActionExplainDigidSetup(Action):
    """Explain what DigiD is and how newcomers can apply for and start using it."""

    def name(self) -> str:
        return "action_explain_digid_setup"

    def run(
        self,
        dispatcher: CollectingDispatcher,
        tracker: Tracker,
        domain: Dict[str, Any],
    ) -> Events:
        handled = answered_elsewhere(dispatcher, tracker, on_topic=bool(re.search(r"\bdigi\s*d\b", normalise(latest_text(tracker)))))
        if handled is not None:
            return handled
        msg = (
            "**DigiD** (Digital Identity) is your personal login for Dutch government websites—such as "
            "your municipality, Belastingdienst (taxes), Dienst Toeslagen, MijnOverheid, and healthcare portals.\n\n"
            + PROCEDURAL_TERM_GUIDES["digid"]
            + "\n\nWould you also like to check whether you need DigiD to report a specific move?"
        )
        dispatcher.utter_message(text=msg, buttons=DIGID_SETUP_BUTTONS)
        return []


class ActionGiveHousingSearchTips(Action):
    """Respond helpfully when a user wants to search for housing (not report a landlord issue)."""

    def name(self) -> str:
        return "action_give_housing_search_tips"

    def run(
        self,
        dispatcher: CollectingDispatcher,
        tracker: Tracker,
        domain: Dict[str, Any],
    ) -> Events:
        handled = answered_elsewhere(dispatcher, tracker, on_topic=True)
        if handled is not None:
            return handled
        latest = latest_text(tracker)
        city_display, _, city_valid = normalize_municipality(latest)
        city_label = f" in **{city_display}**" if city_valid and city_display else " in the Netherlands"

        regional_tip = ""
        if city_display in {"Arnhem", "Nijmegen", "Lingewaard", "Overbetuwe", "Renkum", "Rheden", "Wijchen", "Berg en Dal"}:
            regional_tip = (
                "• **Social housing (Arnhem–Nijmegen region):** register on **entree.nu** (note: waiting lists can be long).\n"
            )

        msg = (
            f"I don't list available rentals directly, but here are reliable places to look for housing{city_label}:\n"
            "• **Private rentals:** **funda.nl**, **pararius.com**, and **huurwoningen.nl**.\n"
            "• **Student / shared rooms:** **kamernet.nl**, **room.nl**, or your university's housing office.\n"
            + regional_tip
            + "• **Avoid scams:** never transfer rent or a deposit before viewing the property (in person or live video) and checking that you are allowed to **register your address in the BRP** there.\n\n"
            "If you ever run into a landlord dispute, deposit problem, or unsafe living conditions, I can point you to the right municipal reporting desk!"
        )
        dispatcher.utter_message(text=msg)
        return []


class ActionRefuseCredentials(Action):
    """Refuse to log in or submit forms for the user; the flow then offers the steps instead."""

    def name(self) -> str:
        return "action_refuse_credentials"

    def run(self, dispatcher: CollectingDispatcher, tracker: Tracker, domain: Dict[str, Any]) -> Events:
        latest = latest_text(tracker)
        if latest and mentions_distress(latest):
            dispatcher.utter_message(text=f"{DISTRESS_SUPPORT_TEXT}\n\n{REFUSE_CREDENTIALS_TEXT}")
            return remember_topic("move")
        if latest and mentions_violence(latest):
            dispatcher.utter_message(text=f"{VIOLENCE_SAFETY_TEXT}\n\n{REFUSE_CREDENTIALS_TEXT}")
            return remember_topic("move")
        dispatcher.utter_message(text=REFUSE_CREDENTIALS_TEXT)
        return remember_topic("move")
