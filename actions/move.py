"""Actions for the check_digid_move flow."""

from __future__ import annotations

import re
from typing import Any, Dict, List

from rasa_sdk import Action, Tracker
from rasa_sdk.events import SlotSet
from rasa_sdk.executor import CollectingDispatcher

from .nlp import (
    COUNTRY_STOPLIST,
    INVALID_MUNICIPALITY_WORDS,
    OFF_TOPIC_KEYWORDS,
    ORIGIN_CITY_REJECT_VERBS,
    is_gibberish,
    normalise,
)
from .knowledge import ORIGIN_ABROAD_PHRASES, normalize_municipality, resolve_country
from .classify import MOVE_REASON_RE, is_clearly_off_topic
from .content import SETTLENL_SCOPE_TEXT


class ActionExtractMoveContext(Action):
    """Pre-fill origin/destination from the opening message when clearly stated (e.g. 'from India')."""

    def name(self) -> str:
        return "action_extract_move_context"

    def run(
        self,
        dispatcher: CollectingDispatcher,
        tracker: Tracker,
        domain: Dict[str, Any],
    ) -> List[Dict[str, Any]]:
        latest = (tracker.latest_message.get("text") or "").strip()
        norm = normalise(latest)
        events: List[Dict[str, Any]] = []
        if not norm:
            return events

        # Guard against the LLM copying destination_city into origin_city when the user
        # only said "I'm moving to Nijmegen" (without mentioning where they are moving FROM).
        slot_origin = tracker.get_slot("origin_city")
        slot_dest = tracker.get_slot("destination_city")
        if slot_origin and slot_dest and normalise(slot_origin) == normalise(slot_dest):
            if not re.search(r"\b(from|within|inside)\b", norm):
                events.extend([
                    SlotSet("origin_city", None),
                    SlotSet("origin_valid", False),
                ])

        if not tracker.get_slot("origin_city"):
            m_from = re.search(r"\bfrom\s+([a-z][a-z\s-]{1,30}?)(?:\s+(?:to|and|for|in|into|who|but|because)\b|$)", norm)
            if m_from:
                cand = m_from.group(1).strip()
                muni_disp, _, muni_valid = normalize_municipality(cand)
                if cand in ORIGIN_ABROAD_PHRASES:
                    events.extend([
                        SlotSet("origin_city", "abroad"),
                        SlotSet("origin_valid", True),
                    ])
                elif muni_valid and muni_disp:
                    events.extend([
                        SlotSet("origin_city", muni_disp),
                        SlotSet("origin_valid", True),
                    ])
                else:
                    canon_c, _, _ = resolve_country(cand)
                    if canon_c:
                        events.extend([
                            SlotSet("origin_city", canon_c),
                            SlotSet("origin_valid", True),
                        ])

        if not tracker.get_slot("destination_city"):
            m_to = re.search(r"\bto\s+([a-z][a-z\s-]{1,30}?)(?:\s+(?:for|from|and|in|because|soon)\b|$)", norm)
            if m_to:
                cand_to = m_to.group(1).strip()
                muni_disp, info, muni_valid = normalize_municipality(cand_to)
                if muni_valid and muni_disp and info:
                    events.extend([
                        SlotSet("destination_city", muni_disp),
                        SlotSet("municipality", muni_disp),
                        SlotSet("last_municipality", muni_disp),
                        SlotSet("municipality_valid", True),
                        SlotSet("municipality_website", info["registration_url"]),
                        SlotSet("municipality_housing_url", info["housing_url"]),
                        SlotSet("municipality_phone", info["phone"]),
                    ])

        return events


class ActionValidateOriginCity(Action):
    """Validate origin city/country for reporting a move; reject off-topic/gibberish."""

    def name(self) -> str:
        return "action_validate_origin_city"

    def run(
        self,
        dispatcher: CollectingDispatcher,
        tracker: Tracker,
        domain: Dict[str, Any],
    ) -> List[Dict[str, Any]]:
        raw = tracker.get_slot("origin_city")
        latest = (tracker.latest_message.get("text") or "").strip()
        norm = normalise(raw)

        # Guard against placeholder strings or LLM copying destination_city into origin_city
        dest_slot = tracker.get_slot("destination_city")
        if norm in INVALID_MUNICIPALITY_WORDS or (
            dest_slot
            and norm == normalise(dest_slot)
            and not re.search(r"\b(from|within|inside)\b", normalise(latest))
        ):
            return [
                SlotSet("origin_city", None),
                SlotSet("origin_valid", False),
            ]

        # If the user replied with "from <origin> to <destination>" (e.g. "from amsterdam to arnhem"),
        # immediately sync destination_city and municipality slots too so stale cities never linger!
        extra_events: List[Dict[str, Any]] = []
        m_to = re.search(
            r"\bto\s+([a-z][a-z\s-]{1,30}?)(?:\s+(?:for|from|and|in|because|soon)\b|$)",
            normalise(latest),
        )
        if m_to:
            dest_disp, dest_info, dest_valid = normalize_municipality(m_to.group(1).strip())
            if dest_valid and dest_disp and dest_info:
                extra_events.extend([
                    SlotSet("destination_city", dest_disp),
                    SlotSet("municipality", dest_disp),
                    SlotSet("last_municipality", dest_disp),
                    SlotSet("municipality_valid", True),
                    SlotSet("municipality_website", dest_info["registration_url"]),
                    SlotSet("municipality_housing_url", dest_info["housing_url"]),
                    SlotSet("municipality_phone", dest_info["phone"]),
                ])

        if not norm or is_gibberish(raw):
            attempts = (tracker.get_slot("origin_attempts") or 0) + 1
            return extra_events + [
                SlotSet("origin_city", None),
                SlotSet("origin_valid", False),
                SlotSet("origin_attempts", attempts),
            ]

        if norm in ORIGIN_ABROAD_PHRASES:
            return extra_events + [
                SlotSet("origin_city", "abroad"),
                SlotSet("origin_valid", True),
                SlotSet("origin_attempts", 0),
            ]

        muni_disp, _, muni_valid = normalize_municipality(raw)
        if muni_valid and muni_disp:
            # Domestic move between Dutch municipalities: already living in NL, so pre-fill
            # stay_duration to avoid an unnecessary "> 4 months?" prompt.
            return extra_events + [
                SlotSet("origin_city", muni_disp),
                SlotSet("origin_valid", True),
                SlotSet("origin_attempts", 0),
                SlotSet("moving_from_abroad", False),
                SlotSet("stay_duration", "more_than_4_months"),
                SlotSet("stay_duration_valid", True),
            ]

        canon_country, _, _ = resolve_country(raw)
        if canon_country:
            return extra_events + [
                SlotSet("origin_city", canon_country),
                SlotSet("origin_valid", True),
                SlotSet("origin_attempts", 0),
            ]

        # Accept plausible short foreign city names (1-3 words, no sentence/off-topic verbs)
        cleaned = re.sub(r"^(?:from|in|city of)\s+", "", norm).strip()
        tokens = cleaned.split()
        if (
            1 <= len(tokens) <= 3
            and re.fullmatch(r"[a-z][a-z\s-]{1,35}", cleaned)
            and not (set(tokens) & (OFF_TOPIC_KEYWORDS | ORIGIN_CITY_REJECT_VERBS))
            and cleaned not in COUNTRY_STOPLIST
            and cleaned not in INVALID_MUNICIPALITY_WORDS
        ):
            display = " ".join(part.capitalize() for part in tokens)
            return [
                SlotSet("origin_city", display),
                SlotSet("origin_valid", True),
                SlotSet("origin_attempts", 0),
            ]

        attempts = (tracker.get_slot("origin_attempts") or 0) + 1
        if is_clearly_off_topic(raw) and attempts <= 2:
            dispatcher.utter_message(text=SETTLENL_SCOPE_TEXT)
        return [
            SlotSet("origin_city", None),
            SlotSet("origin_valid", False),
            SlotSet("origin_attempts", attempts),
        ]


class ActionValidateDestinationCity(Action):
    """Validate destination Dutch municipality immediately upon collection."""

    def name(self) -> str:
        return "action_validate_destination_city"

    def run(
        self,
        dispatcher: CollectingDispatcher,
        tracker: Tracker,
        domain: Dict[str, Any],
    ) -> List[Dict[str, Any]]:
        raw = tracker.get_slot("destination_city")
        display, info, valid = normalize_municipality(raw)
        if not valid or not display or not info:
            attempts = (tracker.get_slot("municipality_attempts") or 0) + 1
            if is_clearly_off_topic(raw) and attempts <= 2:
                dispatcher.utter_message(text=SETTLENL_SCOPE_TEXT)
            return [
                SlotSet("destination_city", None),
                SlotSet("municipality_valid", False),
                SlotSet("municipality_attempts", attempts),
            ]

        return [
            SlotSet("destination_city", display),
            SlotSet("municipality", display),
            SlotSet("last_municipality", display),
            SlotSet("municipality_valid", True),
            SlotSet("municipality_website", info["registration_url"]),
            SlotSet("municipality_housing_url", info["housing_url"]),
            SlotSet("municipality_phone", info["phone"]),
            SlotSet("municipality_attempts", 0),
        ]


class ActionValidateMoveReason(Action):
    """Validate and normalize move reason; reject off-topic/gibberish replies."""

    def name(self) -> str:
        return "action_validate_move_reason"

    def run(
        self,
        dispatcher: CollectingDispatcher,
        tracker: Tracker,
        domain: Dict[str, Any],
    ) -> List[Dict[str, Any]]:
        raw = tracker.get_slot("move_reason")
        norm = normalise(raw)

        if not norm or is_gibberish(raw):
            attempts = (tracker.get_slot("move_reason_attempts") or 0) + 1
            return [
                SlotSet("move_reason", None),
                SlotSet("move_reason_valid", False),
                SlotSet("move_reason_attempts", attempts),
            ]

        tokens = norm.split()
        if MOVE_REASON_RE.search(norm) and not (set(tokens) & OFF_TOPIC_KEYWORDS):
            normalized_reason = raw
            if len(tokens) > 4:
                if re.search(r"\b(work|job|employ\w*|career)\b", norm):
                    normalized_reason = "work"
                elif re.search(r"\b(internship)\b", norm):
                    normalized_reason = "an internship"
                elif re.search(r"\b(research)\b", norm):
                    normalized_reason = "research"
                elif re.search(r"\b(study|studying|student|university|uni|college|master\w*|bachelor\w*|phd)\b", norm):
                    normalized_reason = "study"
                elif re.search(r"\b(family|partner|spouse|marriage|love)\b", norm):
                    normalized_reason = "family"
                else:
                    normalized_reason = "personal reasons"
            return [
                SlotSet("move_reason", normalized_reason),
                SlotSet("move_reason_valid", True),
                SlotSet("move_reason_attempts", 0),
            ]

        if (
            len(tokens) <= 5
            and not is_clearly_off_topic(raw)
            and not (set(tokens) & OFF_TOPIC_KEYWORDS)
        ):
            return [
                SlotSet("move_reason_valid", True),
                SlotSet("move_reason_attempts", 0),
            ]

        attempts = (tracker.get_slot("move_reason_attempts") or 0) + 1
        if is_clearly_off_topic(raw) and attempts <= 2:
            dispatcher.utter_message(text=SETTLENL_SCOPE_TEXT)
        return [
            SlotSet("move_reason", None),
            SlotSet("move_reason_valid", False),
            SlotSet("move_reason_attempts", attempts),
        ]


class ActionEvaluateDigidMove(Action):
    """Explain when DigiD is required to report a move and how to proceed."""

    def name(self) -> str:
        return "action_evaluate_digid_move"

    def run(
        self,
        dispatcher: CollectingDispatcher,
        tracker: Tracker,
        domain: Dict[str, Any],
    ) -> List[Dict[str, Any]]:
        destination = tracker.get_slot("destination_city") or tracker.get_slot("municipality")
        stay_duration = tracker.get_slot("stay_duration") or "more_than_4_months"
        origin = tracker.get_slot("origin_city")
        reason = tracker.get_slot("move_reason")

        display, info, valid = normalize_municipality(destination)
        if not valid or not display or not info:
            attempts = (tracker.get_slot("municipality_attempts") or 0) + 1
            if is_clearly_off_topic(destination) and attempts <= 2:
                dispatcher.utter_message(text=SETTLENL_SCOPE_TEXT)
            return [
                SlotSet("destination_city", None),
                SlotSet("municipality_valid", False),
                SlotSet("municipality_attempts", attempts),
            ]

        place_text = f" to {display}"
        if origin and not is_clearly_off_topic(origin) and not is_gibberish(origin):
            place_text = f" from {origin} to {display}"

        reason_text = ""
        if reason and not is_clearly_off_topic(reason) and not is_gibberish(reason):
            if not (set(normalise(reason).split()) & OFF_TOPIC_KEYWORDS):
                reason_text = f" for {reason}"

        origin_norm = normalise(origin)
        origin_is_dutch = bool(origin_norm and normalize_municipality(origin)[2])
        origin_country, _, _ = resolve_country(origin) if origin_norm else (None, None, "none")
        origin_is_abroad = bool(
            origin_norm
            and not origin_is_dutch
            and (
                origin_norm in ORIGIN_ABROAD_PHRASES
                or (origin_country is not None and origin_country != "Netherlands")
            )
        )

        if origin_is_abroad and stay_duration == "less_than_4_months":
            msg = (
                f"Since you are arriving{place_text}{reason_text} from abroad for 4 months or "
                "less, you do not need DigiD beforehand and do not register as a resident in the "
                "BRP. If you need a BSN, you register once in person at an RNI municipality; "
                "afterwards you can apply for DigiD if needed."
            )
        elif origin_is_abroad:
            msg = (
                f"No—since you are moving{place_text}{reason_text} from abroad, you cannot use "
                "DigiD yet for your first registration. Instead, you first need to book an "
                f"in-person appointment at {display}'s city hall to register in the BRP (within "
                "5 days of arrival) and receive your BSN. Once you have your BSN and Dutch "
                "address, you can apply for DigiD at digid.nl to handle Dutch government "
                "services online."
            )
        elif stay_duration == "less_than_4_months":
            msg = (
                f"If you are staying{place_text}{reason_text} for 4 months or less, you normally "
                "do not register a residential move in the BRP. If you need a BSN, you register "
                "once in person at an RNI municipality (no DigiD needed beforehand)."
            )
        else:
            msg = (
                f"Yes—if you are moving{place_text}{reason_text} within the Netherlands and "
                "already have a BSN, the easiest way to report your move is online with DigiD on "
                "your new municipality's website (from 4 weeks before until 5 days after moving). "
                "If you are arriving from abroad or do not have a DigiD yet, you will need to "
                "book an in-person appointment at the city hall instead."
            )

        msg += f" You can start on {display}'s page: {info['registration_url']}."
        dispatcher.utter_message(text=msg)
        return [
            SlotSet("municipality", display),
            SlotSet("last_municipality", display),
            SlotSet("destination_city", display),
            SlotSet("moving_from_abroad", origin_is_abroad),
            SlotSet("municipality_valid", True),
            SlotSet("municipality_website", info["registration_url"]),
            SlotSet("municipality_housing_url", info["housing_url"]),
            SlotSet("municipality_phone", info["phone"]),
            SlotSet("municipality_attempts", 0),
        ]
