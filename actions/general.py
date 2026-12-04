"""Single-step answer actions (greeting, capabilities, goodbye, DigiD, WOZ, toeslagen, housing search, handoff)."""

from __future__ import annotations

import re
from typing import Any, Dict, List

from rasa_sdk import Action, Tracker
from rasa_sdk.events import SlotSet
from rasa_sdk.executor import CollectingDispatcher

from .nlp import is_gibberish, normalise
from .knowledge import normalize_municipality
from .classify import (
    GOODBYE_SHORT_RE,
    GREET_RE,
    TOESLAGEN_CUE_RE,
    has_domain_signal,
    has_off_topic_override,
    is_clearly_off_topic,
    is_scam_report,
    is_top_level_off_topic,
)
from .content import (
    CAPABILITIES_TEXT,
    GOODBYE_TEXT,
    GREET_TEXT,
    PROCEDURAL_TERM_GUIDES,
    SCAM_WARNING_TEXT,
    SETTLENL_SCOPE_TEXT,
    TOESLAGEN_TEXT,
    build_letter_action_steps,
)
from .router import answer_free_text, near_scope_referral, richest_letter_text


class ActionHandleGreet(Action):
    """Guard greet_user so off-topic or gibberish messages never get a fake greeting."""

    def name(self) -> str:
        return "action_handle_greet"

    def run(
        self,
        dispatcher: CollectingDispatcher,
        tracker: Tracker,
        domain: Dict[str, Any],
    ) -> List[Dict[str, Any]]:
        message = (tracker.latest_message.get("text") or "").strip()
        norm = normalise(message)
        if not message or (GREET_RE.search(norm) and not has_off_topic_override(message)):
            dispatcher.utter_message(text=GREET_TEXT)
            return [SlotSet("rephrase_count", 0)]
        if is_gibberish(message):
            count = (tracker.get_slot("rephrase_count") or 0) + 1
            if count > 2:
                dispatcher.utter_message(
                    text=(
                        "I'm sorry, I'm still having trouble understanding. For personal help, "
                        "you can contact your local municipality (for example Nijmegen on "
                        "14 024 or nijmegen.nl) or call 1400 for general government information. "
                        "You can also try asking me in a different way."
                    )
                )
                return [SlotSet("rephrase_count", 0)]
            dispatcher.utter_message(text="Sorry, I didn't quite catch that—could you rephrase it?")
            return [SlotSet("rephrase_count", count)]
        dispatcher.utter_message(text=SETTLENL_SCOPE_TEXT)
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
    ) -> List[Dict[str, Any]]:
        message = (tracker.latest_message.get("text") or "").strip()
        norm = normalise(message)
        asks_caps = bool(
            re.search(r"\b(help|can you|what do you|capabilities|topics|features|start|menu|options)\b", norm)
        )
        if message and not asks_caps and (has_off_topic_override(message) or is_top_level_off_topic(message)):
            dispatcher.utter_message(text=SETTLENL_SCOPE_TEXT)
            return [SlotSet("rephrase_count", 0)]
        dispatcher.utter_message(text=CAPABILITIES_TEXT)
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
    ) -> List[Dict[str, Any]]:
        message = (tracker.latest_message.get("text") or "").strip()
        if message and (has_off_topic_override(message) or is_clearly_off_topic(message)):
            dispatcher.utter_message(text=SETTLENL_SCOPE_TEXT)
            return [SlotSet("rephrase_count", 0)]
        if message and is_gibberish(message):
            dispatcher.utter_message(text="Sorry, I didn't quite catch that—could you rephrase it?")
            return []
        # Guard against the LLM misrouting a city reply (e.g. "I want to live in Nijmegen") to end_conversation
        if message:
            city_disp, city_info, city_valid = normalize_municipality(message)
            if city_valid and city_disp and city_info and not GOODBYE_SHORT_RE.match(normalise(message)):
                dispatcher.utter_message(
                    text=(
                        f"To register in {city_disp}:\n"
                        f"1. Book a registration appointment via {city_info['registration_url']} (or call {city_info['phone']}).\n"
                        "2. Bring a valid passport or ID card, proof of address (rental contract, purchase contract, "
                        "or signed permission from the main resident), and—if applicable—your residence permit and "
                        "legalised birth/marriage certificate.\n"
                        "3. After the appointment, you will receive your BSN and proof of registration (bewijs van inschrijving)."
                    )
                )
                return [
                    SlotSet("municipality", city_disp),
                    SlotSet("last_municipality", city_disp),
                    SlotSet("municipality_website", city_info["registration_url"]),
                    SlotSet("municipality_phone", city_info["phone"]),
                ]
        # "can you go into more detail about ... the letter" is not a goodbye.
        if message and not GOODBYE_SHORT_RE.match(normalise(message)) and has_domain_signal(message):
            letter = richest_letter_text(tracker)
            if letter:
                dispatcher.utter_message(text=build_letter_action_steps(letter))
            else:
                dispatcher.utter_message(
                    text=answer_free_text(message) or CAPABILITIES_TEXT
                )
            return [SlotSet("rephrase_count", 0)]
        dispatcher.utter_message(text=GOODBYE_TEXT)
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
    ) -> List[Dict[str, Any]]:
        latest = (tracker.latest_message.get("text") or "").strip()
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
        dispatcher.utter_message(text=msg)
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
    ) -> List[Dict[str, Any]]:
        latest = (tracker.latest_message.get("text") or "").strip()
        if latest and not TOESLAGEN_CUE_RE.search(normalise(latest)):
            other = near_scope_referral(latest)
            if other:
                dispatcher.utter_message(text=other)
                return []
        msg = TOESLAGEN_TEXT
        dispatcher.utter_message(text=msg)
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
    ) -> List[Dict[str, Any]]:
        msg = (
            "**DigiD** (Digital Identity) is your personal login for Dutch government websites—such as "
            "your municipality, Belastingdienst (taxes), Dienst Toeslagen, MijnOverheid, and healthcare portals.\n\n"
            + PROCEDURAL_TERM_GUIDES["digid"]
            + "\n\nWould you also like to check whether you need DigiD to report a specific move?"
        )
        dispatcher.utter_message(text=msg)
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
    ) -> List[Dict[str, Any]]:
        latest = (tracker.latest_message.get("text") or "").strip()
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


class ActionHandleHumanHandoff(Action):
    """Replace Rasa's default 'cannot connect you to a human' with safety help or an in-scope answer."""

    def name(self) -> str:
        return "action_handle_human_handoff"

    def run(self, dispatcher: CollectingDispatcher, tracker: Tracker, domain: Dict[str, Any]) -> List[Dict[str, Any]]:
        message = (tracker.latest_message.get("text") or "").strip()
        recovered = answer_free_text(message)
        if recovered and recovered != SETTLENL_SCOPE_TEXT:
            dispatcher.utter_message(text=recovered)
            return []
        dispatcher.utter_message(
            text=(
                "I can't connect you to a person, but here is who can help: your **municipality** "
                "(phone **14 + area code**) for registration and local taxes, Het Juridisch Loket "
                "(**0800-8020**, free) for legal questions, and **113** (0800-0113) if you are struggling "
                "emotionally. In an emergency call **112**."
            )
        )
        return []
