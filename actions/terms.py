"""Actions for the ask_term_meaning flow."""

from __future__ import annotations

from typing import Any, Dict, List

from rasa_sdk import Action, Tracker
from rasa_sdk.events import SlotSet
from rasa_sdk.executor import CollectingDispatcher

from .nlp import has_strong_off_topic, is_gibberish
from .knowledge import GLOSSARY, detect_sender, find_terms_in_text, log_unrecognised_term, lookup_term_match
from .classify import PROCEDURAL_TERM_RE, is_clearly_off_topic
from .content import GOODBYE_TEXT, GREET_TEXT, PROCEDURAL_TERM_GUIDES, SETTLENL_SCOPE_TEXT
from .router import answer_free_text


class ActionExtractTermContext(Action):
    """Pre-fill `term` when the opening message already names a known glossary term.

    Without this, "and what is the IND" sometimes reached the term flow with an empty slot and the
    user was asked "Which Dutch word would you like me to explain?".
    """

    def name(self) -> str:
        return "action_extract_term_context"

    def run(
        self,
        dispatcher: CollectingDispatcher,
        tracker: Tracker,
        domain: Dict[str, Any],
    ) -> List[Dict[str, Any]]:
        if tracker.get_slot("term"):
            return []
        latest = (tracker.latest_message.get("text") or "").strip()
        if not latest or is_gibberish(latest):
            return []
        terms = find_terms_in_text(latest)
        if terms:
            return [SlotSet("term", terms[0])]
        # No glossary word, but an answerable or off-topic question: let the lookup answer it
        # instead of asking "Which Dutch word would you like me to explain?".
        if has_strong_off_topic(latest) or answer_free_text(latest):
            return [SlotSet("term", latest[:120])]
        return []


class ActionLookupTerm(Action):
    """Look up Dutch official term(s) using alias, compound, and fuzzy matching."""

    def name(self) -> str:
        return "action_lookup_term"

    def run(
        self,
        dispatcher: CollectingDispatcher,
        tracker: Tracker,
        domain: Dict[str, Any],
    ) -> List[Dict[str, Any]]:
        events: List[Dict[str, Any]] = []
        message = tracker.latest_message.get("text") or ""

        if not tracker.get_slot("sender"):
            detected_sender = detect_sender(message)
            if detected_sender:
                events.append(SlotSet("sender", detected_sender))

        term_value = tracker.get_slot("term")
        # "Can you order a pizza to my BRP address?": the in-scope word is not the question.
        if has_strong_off_topic(message):
            return events + [
                SlotSet("term_known", True),
                SlotSet("term_explanation", SETTLENL_SCOPE_TEXT),
                SlotSet("suggested_term", None),
                SlotSet("confirm_suggestion", None),
                SlotSet("term_retry", False),
            ]
        key, _, match_type = lookup_term_match(term_value)

        # Support explaining 2-3 distinct terms when a user asks about multiple at once
        terms_in_slot = find_terms_in_text(term_value or "")
        terms_in_msg = find_terms_in_text(message)
        multi_keys: List[str] = []
        if len(terms_in_slot) >= 2:
            multi_keys = terms_in_slot[:3]
        elif len(terms_in_msg) >= 2 and key in terms_in_msg:
            multi_keys = terms_in_msg[:3]

        if len(multi_keys) >= 2:
            bullets = "\n".join(f"• {GLOSSARY[k]['explanation']}" for k in multi_keys)
            combined = f"Here is what those terms mean:\n{bullets}"
            first_entry = GLOSSARY[multi_keys[0]]
            if not tracker.get_slot("sender") and first_entry.get("sender_hint"):
                events.append(SlotSet("sender", first_entry["sender_hint"]))
            return events + [
                SlotSet("term", ", ".join(multi_keys)),
                SlotSet("last_term", multi_keys[0]),
                SlotSet("term_known", True),
                SlotSet("term_explanation", combined),
                SlotSet("suggested_term", None),
                SlotSet("confirm_suggestion", None),
                SlotSet("term_retry", False),
            ]

        if key and match_type in {"exact", "phrase", "fuzzy", "ngram_fuzzy"}:
            entry = GLOSSARY[key]
            explanation = entry["explanation"]
            if PROCEDURAL_TERM_RE.search(message) and key in PROCEDURAL_TERM_GUIDES:
                explanation = f"{explanation}\n\n{PROCEDURAL_TERM_GUIDES[key]}"
            if not tracker.get_slot("sender") and entry.get("sender_hint"):
                events.append(SlotSet("sender", entry["sender_hint"]))
            return events + [
                SlotSet("term", key),
                SlotSet("last_term", key),
                SlotSet("term_known", True),
                SlotSet("term_explanation", explanation),
                SlotSet("suggested_term", None),
                SlotSet("confirm_suggestion", None),
                SlotSet("term_retry", False),
            ]

        if key and match_type == "suggestion":
            return events + [
                SlotSet("term_known", False),
                SlotSet("suggested_term", key),
                SlotSet("confirm_suggestion", None),
                SlotSet("boolean_attempts", 0),
            ]

        # Not a glossary term, but the message is a question we can answer
        # (e.g. "how do I know if a letter is really from the gemeente?", "translate ...").
        recovered = answer_free_text(message)
        if recovered and recovered not in (GREET_TEXT, GOODBYE_TEXT):
            return events + [
                SlotSet("term_known", True),
                SlotSet("term_explanation", recovered),
                SlotSet("suggested_term", None),
                SlotSet("confirm_suggestion", None),
                SlotSet("term_retry", False),
            ]

        # Coherent multi-word off-topic request (e.g. "I would like to order a pizza")
        # gets clear scope guidance instead of logging as a missing Dutch term.
        if is_clearly_off_topic(term_value):
            attempts = (tracker.get_slot("term_attempts") or 0) + 1
            if attempts <= 2:
                dispatcher.utter_message(text=SETTLENL_SCOPE_TEXT)
            return events + [
                SlotSet("term_known", False),
                SlotSet("suggested_term", None),
                SlotSet("confirm_suggestion", None),
                SlotSet("term_attempts", attempts),
                SlotSet("term_retry", False),
                SlotSet("term", None),
            ]

        # Pure gibberish (e.g. "zxcvbnm") routed to term lookup -> ask to rephrase instead of treating as a Dutch word
        if is_gibberish(term_value) and is_gibberish(message):
            attempts = (tracker.get_slot("term_attempts") or 0) + 1
            if attempts <= 2:
                dispatcher.utter_message(text="Sorry, I didn't quite catch that—could you rephrase it?")
            return events + [
                SlotSet("term_known", False),
                SlotSet("suggested_term", None),
                SlotSet("confirm_suggestion", None),
                SlotSet("term_attempts", attempts),
                SlotSet("term_retry", False),
                SlotSet("term", None),
            ]

        log_unrecognised_term(term_value, message)
        attempts = (tracker.get_slot("term_attempts") or 0) + 1
        return events + [
            SlotSet("term_known", False),
            SlotSet("suggested_term", None),
            SlotSet("confirm_suggestion", None),
            SlotSet("term_attempts", attempts),
            SlotSet("term_retry", True),
            SlotSet("term", None),
        ]


class ActionConfirmSuggestedTerm(Action):
    """Handle user confirmation or rejection of a fuzzy term suggestion."""

    def name(self) -> str:
        return "action_confirm_suggested_term"

    def run(
        self,
        dispatcher: CollectingDispatcher,
        tracker: Tracker,
        domain: Dict[str, Any],
    ) -> List[Dict[str, Any]]:
        latest = (tracker.latest_message.get("text") or "").strip()
        suggested = tracker.get_slot("suggested_term")

        # Guard against off-topic/gibberish replies being silently misread as "No"
        if latest and (is_gibberish(latest) or is_clearly_off_topic(latest)):
            b_attempts = (tracker.get_slot("boolean_attempts") or 0) + 1
            if b_attempts <= 2:
                if is_clearly_off_topic(latest):
                    dispatcher.utter_message(text=SETTLENL_SCOPE_TEXT)
                else:
                    dispatcher.utter_message(text="Sorry, I didn't catch a yes or no answer.")
                return [
                    SlotSet("boolean_reply_valid", False),
                    SlotSet("boolean_attempts", b_attempts),
                    SlotSet("confirm_suggestion", None),
                ]
            # Exceeded retries -> exit suggestion cleanly to ask_term/referral
            attempts = (tracker.get_slot("term_attempts") or 0) + 1
            return [
                SlotSet("boolean_reply_valid", True),
                SlotSet("boolean_attempts", 0),
                SlotSet("term_known", False),
                SlotSet("suggested_term", None),
                SlotSet("confirm_suggestion", None),
                SlotSet("term_attempts", attempts),
                SlotSet("term_retry", True),
                SlotSet("term", None),
            ]

        confirmed = bool(tracker.get_slot("confirm_suggestion"))
        if confirmed and suggested and suggested in GLOSSARY:
            entry = GLOSSARY[suggested]
            events = [
                SlotSet("boolean_reply_valid", True),
                SlotSet("boolean_attempts", 0),
                SlotSet("term", suggested),
                SlotSet("last_term", suggested),
                SlotSet("term_known", True),
                SlotSet("term_explanation", entry["explanation"]),
                SlotSet("suggested_term", None),
                SlotSet("confirm_suggestion", None),
                SlotSet("term_retry", False),
            ]
            if not tracker.get_slot("sender") and entry.get("sender_hint"):
                events.append(SlotSet("sender", entry["sender_hint"]))
            return events

        attempts = (tracker.get_slot("term_attempts") or 0) + 1
        return [
            SlotSet("boolean_reply_valid", True),
            SlotSet("boolean_attempts", 0),
            SlotSet("term_known", False),
            SlotSet("suggested_term", None),
            SlotSet("confirm_suggestion", None),
            SlotSet("term_attempts", attempts),
            SlotSet("term_retry", True),
            SlotSet("term", None),
        ]
