"""Actions for the check_permit_and_registration flow."""

from __future__ import annotations

import re
from typing import Any, Dict, List

from rasa_sdk import Action, Tracker
from rasa_sdk.events import SlotSet
from rasa_sdk.executor import CollectingDispatcher

from .nlp import is_gibberish, normalise
from .knowledge import (
    AMBIGUOUS_SHORT_LOWER_BOUND_RE,
    EU_EEA_COUNTRIES,
    extract_country_from_text,
    extract_duration_from_text,
    extract_dutch_city,
    is_domestic_move,
    normalize_municipality,
    parse_citizenship_input,
    parse_stay_duration,
    resolve_country,
)
from .classify import EU_UNCERTAINTY_RE, MOVE_REPORT_RE, has_conversational_reply_signal, is_clearly_off_topic
from .content import SETTLENL_SCOPE_TEXT
from .router import near_scope_referral


class ActionValidateCitizenship(Action):
    """Validate EU/EEA citizenship response, supporting yes/no, EU clarification, and misspelled countries."""

    def name(self) -> str:
        return "action_validate_citizenship"

    def run(
        self,
        dispatcher: CollectingDispatcher,
        tracker: Tracker,
        domain: Dict[str, Any],
    ) -> List[Dict[str, Any]]:
        raw = tracker.get_slot("citizenship_answer") or tracker.get_slot("nationality")
        latest = (tracker.latest_message.get("text") or "").strip()
        if not raw:
            raw = latest

        # If the user asks what countries are in the EU/EEA or says "idk", answer helpfully!
        if EU_UNCERTAINTY_RE.search(normalise(raw)) or EU_UNCERTAINTY_RE.search(normalise(latest)):
            dispatcher.utter_message(
                text=(
                    "No problem! The EU/EEA includes the 27 EU countries (such as France, Germany, "
                    "Italy, Spain, Poland, Belgium, etc.) plus Norway, Iceland, Liechtenstein, and "
                    "Switzerland. You don't need to know—just tell me which country your passport "
                    "is from and I'll check for you!"
                )
            )
            return [
                SlotSet("citizenship_answer", None),
                SlotSet("citizenship_valid", False),
                SlotSet("nationality_valid", False),
            ]

        kind, is_eu, canonical, _ = parse_citizenship_input(raw)

        if kind == "country" and canonical is not None and is_eu is not None:
            if canonical == "Switzerland":
                note = "Got it—Switzerland is covered by the same EU/EEA free-movement rules."
            elif is_eu:
                note = f"Got it—{canonical} is an EU/EEA country."
            else:
                note = f"Got it—{canonical} is a non-EU/EEA country."
            dispatcher.utter_message(text=note)
            return [
                SlotSet("eu_citizen", is_eu),
                SlotSet("nationality", canonical),
                SlotSet("citizenship_valid", True),
                SlotSet("nationality_valid", True),
                SlotSet("citizenship_attempts", 0),
                SlotSet("nationality_attempts", 0),
            ]

        if kind == "bool" and is_eu is not None:
            return [
                SlotSet("eu_citizen", is_eu),
                SlotSet("citizenship_valid", True),
                SlotSet("nationality_valid", False),
                SlotSet("citizenship_attempts", 0),
            ]

        # "Italian, staying 2 years": a country inside a longer answer (maybe with the duration too).
        canonical, is_eu = extract_country_from_text(latest)
        if canonical is not None and is_eu is not None:
            if canonical == "Switzerland":
                note = "Got it—Switzerland is covered by the same EU/EEA free-movement rules."
            else:
                note = f"Got it—{canonical} is {'an EU/EEA' if is_eu else 'a non-EU/EEA'} country."
            dispatcher.utter_message(text=note)
            found: List[Dict[str, Any]] = [
                SlotSet("eu_citizen", is_eu),
                SlotSet("nationality", canonical),
                SlotSet("citizenship_valid", True),
                SlotSet("nationality_valid", True),
                SlotSet("citizenship_attempts", 0),
                SlotSet("nationality_attempts", 0),
            ]
            duration = extract_duration_from_text(latest)
            if duration:
                found.extend([SlotSet("stay_duration", duration), SlotSet("stay_duration_valid", True)])
            return found

        attempts = (tracker.get_slot("citizenship_attempts") or 0) + 1
        if is_clearly_off_topic(raw) and attempts <= 2:
            dispatcher.utter_message(text=SETTLENL_SCOPE_TEXT)
        return [
            SlotSet("citizenship_answer", None),
            SlotSet("citizenship_valid", False),
            SlotSet("nationality_valid", False),
            SlotSet("citizenship_attempts", attempts),
        ]


class ActionValidateNationality(Action):
    """Validate and typo-correct country of citizenship, and sync EU/EEA status."""

    def name(self) -> str:
        return "action_validate_nationality"

    def run(
        self,
        dispatcher: CollectingDispatcher,
        tracker: Tracker,
        domain: Dict[str, Any],
    ) -> List[Dict[str, Any]]:
        raw = tracker.get_slot("nationality")
        if not raw:
            raw = tracker.latest_message.get("text") or ""

        canonical, is_eu, _ = resolve_country(raw)
        if canonical is not None and is_eu is not None:
            if canonical == "Switzerland":
                note = "Got it—Switzerland is covered by the same EU/EEA free-movement rules."
            elif is_eu:
                note = f"Got it—{canonical} is an EU/EEA country."
            else:
                note = f"Got it—{canonical} is a non-EU/EEA country."
            dispatcher.utter_message(text=note)
            return [
                SlotSet("nationality", canonical),
                SlotSet("eu_citizen", is_eu),
                SlotSet("nationality_valid", True),
                SlotSet("nationality_attempts", 0),
            ]

        attempts = (tracker.get_slot("nationality_attempts") or 0) + 1
        if is_clearly_off_topic(raw) and attempts <= 2:
            dispatcher.utter_message(text=SETTLENL_SCOPE_TEXT)
        return [
            SlotSet("nationality", None),
            SlotSet("nationality_valid", False),
            SlotSet("nationality_attempts", attempts),
        ]


class ActionValidateStayDuration(Action):
    """Validate stay duration and guard against LLM hallucinations on off-topic inputs."""

    def name(self) -> str:
        return "action_validate_stay_duration"

    def run(
        self,
        dispatcher: CollectingDispatcher,
        tracker: Tracker,
        domain: Dict[str, Any],
    ) -> List[Dict[str, Any]]:
        latest = (tracker.latest_message.get("text") or "").strip()
        slot_val = tracker.get_slot("stay_duration")

        parsed = parse_stay_duration(latest)
        if parsed:
            return [
                SlotSet("stay_duration", parsed),
                SlotSet("stay_duration_valid", True),
                SlotSet("duration_attempts", 0),
            ]

        # Correction of nationality while we're asking about duration
        # ("sorry I meant I'm from Ghana, not Germany").
        if latest and tracker.get_slot("nationality_valid"):
            corr_src = latest
            m_meant = re.search(r"\b(?:meant|actually|correction|sorry)\b(.*)", normalise(latest))
            if m_meant:
                corr_src = m_meant.group(1)
            new_country, new_eu = extract_country_from_text(corr_src)
            old_country = tracker.get_slot("nationality")
            if new_country and new_eu is not None and new_country != old_country:
                label = "an EU/EEA country" if new_eu else "a non-EU/EEA country"
                dispatcher.utter_message(text=f"Thanks for correcting that—{new_country} is {label}.")
                return [
                    SlotSet("nationality", new_country),
                    SlotSet("citizenship_answer", new_country),
                    SlotSet("eu_citizen", new_eu),
                    SlotSet("nationality_valid", True),
                    SlotSet("citizenship_valid", True),
                    SlotSet("stay_duration", None),
                    SlotSet("stay_duration_valid", False),
                ]

        # "not sure yet" -> explain how to answer instead of counting a failed attempt
        if latest and re.search(r"\b(not\s+sure|unsure|don\s*t\s+know|dont\s+know|idk|no\s+idea|depends|undecided|maybe)\b", normalise(latest)):
            dispatcher.utter_message(
                text=(
                    "No problem—just go by your current plan. The key threshold is **4 months**: "
                    "longer than 4 months means BRP registration; 4 months or less means RNI if you need a BSN."
                )
            )
            return [
                SlotSet("stay_duration", None),
                SlotSet("stay_duration_valid", False),
            ]

        # Explicitly clarify ambiguous lower bounds like "longer than 2 months"
        # Keep this concise without repeating the question (utter_ask_stay_duration follows right after).
        if latest and AMBIGUOUS_SHORT_LOWER_BOUND_RE.search(normalise(latest)):
            dispatcher.utter_message(
                text=(
                    "Got it—in the Netherlands the key threshold is **4 months** (more than 4 months "
                    "requires BRP registration; 4 months or less uses RNI)."
                )
            )
            return [
                SlotSet("stay_duration", None),
                SlotSet("stay_duration_valid", False),
            ]

        if not latest or has_conversational_reply_signal(latest):
            if slot_val in {"more_than_4_months", "less_than_4_months"}:
                return [
                    SlotSet("stay_duration_valid", True),
                    SlotSet("duration_attempts", 0),
                ]

        attempts = (tracker.get_slot("duration_attempts") or 0) + 1
        if is_clearly_off_topic(latest) and attempts <= 2:
            dispatcher.utter_message(text=SETTLENL_SCOPE_TEXT)
        return [
            SlotSet("stay_duration", None),
            SlotSet("stay_duration_valid", False),
            SlotSet("duration_attempts", attempts),
        ]


class ActionExtractPermitContext(Action):
    """Pre-fill nationality, stay duration and destination city from the user's opening message.

    Without this, the permit flow always asked "Are you an EU/EEA citizen?" even when the user
    had just said "I'm Indian" or "I'm from Spain for 3 months", and the next answer then
    landed on the wrong question.
    """

    def name(self) -> str:
        return "action_extract_permit_context"

    def run(
        self,
        dispatcher: CollectingDispatcher,
        tracker: Tracker,
        domain: Dict[str, Any],
    ) -> List[Dict[str, Any]]:
        latest = (tracker.latest_message.get("text") or "").strip()
        events: List[Dict[str, Any]] = [SlotSet("permit_domestic_move", False), SlotSet("handled_elsewhere", False)]
        if not latest or is_gibberish(latest):
            return events

        # "How do I extend my residence permit?" is not the permit check: answer it directly.
        referral = near_scope_referral(latest)
        if referral:
            dispatcher.utter_message(text=referral)
            return [SlotSet("permit_domestic_move", False), SlotSet("handled_elsewhere", True)]

        # "I'm moving from Zwolle to Den Haag" is a move inside NL -> hand over to check_digid_move.
        if is_domestic_move(latest) or MOVE_REPORT_RE.search(normalise(latest)) or re.search(r"\bdigid\b", normalise(latest)):
            return [SlotSet("permit_domestic_move", True)]

        canonical, is_eu = extract_country_from_text(latest)
        if canonical is not None and is_eu is not None:
            if canonical == "Switzerland":
                note = "Got it—Switzerland is covered by the same EU/EEA free-movement rules."
            elif is_eu:
                note = f"Got it—{canonical} is an EU/EEA country."
            else:
                note = f"Got it—{canonical} is a non-EU/EEA country."
            dispatcher.utter_message(text=note)
            events.extend([
                SlotSet("eu_citizen", is_eu),
                SlotSet("nationality", canonical),
                SlotSet("citizenship_answer", canonical),
                SlotSet("citizenship_valid", True),
                SlotSet("nationality_valid", True),
            ])
            duration = extract_duration_from_text(latest)
            if duration:
                events.extend([
                    SlotSet("stay_duration", duration),
                    SlotSet("stay_duration_valid", True),
                ])

        city = extract_dutch_city(latest)
        if city:
            display, info, valid = normalize_municipality(city)
            if valid and display and info:
                events.extend([
                    SlotSet("municipality", display),
                    SlotSet("last_municipality", display),
                    SlotSet("municipality_valid", True),
                    SlotSet("municipality_website", info["registration_url"]),
                    SlotSet("municipality_housing_url", info["housing_url"]),
                    SlotSet("municipality_phone", info["phone"]),
                ])
        return events


class ActionEvaluatePermitRegistration(Action):
    """Determine residence permit and BRP/RNI registration rules from EU status & duration."""

    def name(self) -> str:
        return "action_evaluate_permit_registration"

    def run(
        self,
        dispatcher: CollectingDispatcher,
        tracker: Tracker,
        domain: Dict[str, Any],
    ) -> List[Dict[str, Any]]:
        eu_citizen = bool(tracker.get_slot("eu_citizen"))
        stay_duration = tracker.get_slot("stay_duration") or "more_than_4_months"
        nationality = tracker.get_slot("nationality")
        events: List[Dict[str, Any]] = []

        # Safety net: normalize misspelled nationalities and sync EU/EEA status even on direct calls
        if nationality:
            canon, resolved_eu, _ = resolve_country(nationality)
            if canon is not None and resolved_eu is not None:
                if canon != nationality:
                    nationality = canon
                    events.append(SlotSet("nationality", canon))
                if resolved_eu != eu_citizen:
                    eu_citizen = resolved_eu
                    events.append(SlotSet("eu_citizen", resolved_eu))
            elif normalise(nationality) in EU_EEA_COUNTRIES and not eu_citizen:
                eu_citizen = True
                events.append(SlotSet("eu_citizen", True))

        nat_prefix = f"As a citizen of {nationality}, " if nationality else ""

        if eu_citizen and stay_duration == "more_than_4_months":
            core = (
                "since you are an EU/EEA/Swiss citizen staying longer than 4 months, "
                "you do not need a residence permit. However, you must register in the municipal "
                "personal records database (BRP) within 5 days of arrival to get your BSN."
            )
        elif eu_citizen:
            core = (
                "since you are an EU/EEA/Swiss citizen staying 4 months or less, "
                "you do not need a residence permit and you do not have to register as a resident "
                "in the BRP. If you need a BSN (for example for work), you can register in the "
                "RNI (non-residents register) at an RNI municipality."
            )
        elif stay_duration == "more_than_4_months":
            core = (
                "since you are a non-EU/EEA citizen staying longer than 4 months, "
                "you will likely need a residence permit (verblijfsvergunning, and possibly an "
                "MVV entry visa) through the IND. After arriving, you must also register in the "
                "BRP at your municipality."
            )
        else:
            core = (
                "for a stay of 4 months or less as a non-EU/EEA citizen, you do not "
                "register as a resident in the BRP (though you may need a short-stay visa or "
                "work permit depending on your nationality and purpose). If you are allowed to "
                "work and need a BSN, you can register in the RNI."
            )
        msg = f"{nat_prefix}{core}" if nat_prefix else (core[0].upper() + core[1:])

        municipality = tracker.get_slot("municipality")
        if municipality:
            display, info, valid = normalize_municipality(municipality)
            if valid and display and info:
                msg += (
                    f"\n\nFor {display}, you can check registration steps and book an "
                    f"appointment at {info['registration_url']} (or call {info['phone']})."
                )
                events.extend([
                    SlotSet("municipality", display),
                    SlotSet("last_municipality", display),
                    SlotSet("municipality_valid", True),
                    SlotSet("municipality_website", info["registration_url"]),
                    SlotSet("municipality_housing_url", info["housing_url"]),
                    SlotSet("municipality_phone", info["phone"]),
                    SlotSet("municipality_attempts", 0),
                ])
        else:
            # Let utter_ask_want_registration_guide invite the user to name their city in one clean prompt
            events.extend([
                SlotSet("municipality_website", None),
                SlotSet("municipality_phone", None),
            ])

        dispatcher.utter_message(text=msg)
        return events


class ActionLookupMunicipalityInfo(Action):
    """Validate/normalise municipality and store it cleanly in a session slot."""

    def name(self) -> str:
        return "action_lookup_municipality_info"

    def run(
        self,
        dispatcher: CollectingDispatcher,
        tracker: Tracker,
        domain: Dict[str, Any],
    ) -> List[Dict[str, Any]]:
        raw = tracker.get_slot("municipality")
        display, info, valid = normalize_municipality(raw)

        if not valid or not display or not info:
            attempts = (tracker.get_slot("municipality_attempts") or 0) + 1
            if is_clearly_off_topic(raw) and attempts <= 2:
                dispatcher.utter_message(text=SETTLENL_SCOPE_TEXT)
            return [
                SlotSet("municipality", None),
                SlotSet("municipality_valid", False),
                SlotSet("municipality_attempts", attempts),
            ]

        return [
            SlotSet("municipality", display),
            SlotSet("last_municipality", display),
            SlotSet("municipality_valid", True),
            SlotSet("municipality_website", info["registration_url"]),
            SlotSet("municipality_housing_url", info["housing_url"]),
            SlotSet("municipality_phone", info["phone"]),
            SlotSet("municipality_attempts", 0),
        ]
