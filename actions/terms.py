"""Actions for the ask_term_meaning flow."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from rasa_sdk import Action, Tracker
from rasa_sdk.events import SlotSet
from rasa_sdk.executor import CollectingDispatcher

from .nlp import has_strong_off_topic, is_gibberish, normalise
from .knowledge import GLOSSARY, detect_sender, find_terms_in_text, log_unrecognised_term, lookup_term_match
from .classify import PROCEDURAL_TERM_RE, is_clearly_off_topic
from .content import GOODBYE_TEXT, GREET_TEXT, NO_YES_NO_TEXT, PROCEDURAL_TERM_GUIDES, REPHRASE_TEXT, SETTLENL_SCOPE_TEXT
from .router import answer_free_text
from .state import Events, Memory, accepted, failed_attempts, latest_text, rejected


def _explained(explanation: str, term: Optional[str] = None) -> Events:
    """The term (or the question asked instead) is answered: utter_explain_term says `explanation`."""
    events: Events = [SlotSet("term_known", True), SlotSet("term_explanation", explanation),
                      SlotSet("suggested_term", None), SlotSet("confirm_suggestion", None)]
    if term:
        events += [SlotSet("term", term), SlotSet("last_term", term)]
    return accepted(*events)


def _not_found(tracker: Tracker) -> Events:
    """Unknown term: count a failed attempt; utter_ask_term asks again (or the flow refers after three)."""
    return rejected(tracker, SlotSet("term_known", False), SlotSet("suggested_term", None),
                    SlotSet("confirm_suggestion", None), SlotSet("term", None))


def _sender_events(tracker: Tracker, hint: Optional[str]) -> Events:
    return [SlotSet("sender", hint)] if hint and not tracker.get_slot("sender") else []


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
        latest = latest_text(tracker)
        if not latest or is_gibberish(latest):
            return []
        terms = find_terms_in_text(latest)
        if terms:
            return [SlotSet("term", terms[0])]
        # No glossary word, but an answerable or off-topic question: let the lookup answer it
        # instead of asking "Which Dutch word would you like me to explain?".
        if has_strong_off_topic(latest) or answer_free_text(latest, Memory(tracker)):
            return [SlotSet("term", latest[:120])]
        return []


class ActionLookupTerm(Action):
    """Look up the Dutch term(s) with alias, compound and fuzzy matching; suggest a close match."""

    def name(self) -> str:
        return "action_lookup_term"

    def run(self, dispatcher: CollectingDispatcher, tracker: Tracker, domain: Dict[str, Any]) -> Events:
        message = latest_text(tracker)
        events: Events = [] if tracker.get_slot("sender") else _sender_events(tracker, detect_sender(message))
        term_value = tracker.get_slot("term")

        # "Can you order a pizza to my BRP address?": the in-scope word is not the question.
        if has_strong_off_topic(message):
            return events + _explained(SETTLENL_SCOPE_TEXT)
        key, _, match_type = lookup_term_match(term_value)

        # Two or three terms asked at once.
        terms_in_slot = find_terms_in_text(term_value or "")
        terms_in_msg = find_terms_in_text(message)
        multi = terms_in_slot[:3] if len(terms_in_slot) >= 2 else (
            terms_in_msg[:3] if len(terms_in_msg) >= 2 and key in terms_in_msg else []
        )
        # Don't split a single matched multi-word phrase (e.g. "aanslag gemeentlike belastingen")
        # into its exact sub-words ("aanslag" + "belastingen").
        if key and match_type in {"exact", "phrase", "fuzzy", "ngram_fuzzy"} and multi:
            key_words = set(normalise(key).split())
            if all(set(normalise(k).split()).issubset(key_words) for k in multi):
                multi = []
        if len(multi) >= 2:
            bullets = "\n".join(f"• {GLOSSARY[k]['explanation']}" for k in multi)
            return (events + _sender_events(tracker, GLOSSARY[multi[0]].get("sender_hint"))
                    + _explained(f"Here is what those terms mean:\n{bullets}", multi[0])
                    + [SlotSet("term", ", ".join(multi))])

        if key and match_type in {"exact", "phrase", "fuzzy", "ngram_fuzzy"}:
            entry = GLOSSARY[key]
            explanation = entry["explanation"]
            if PROCEDURAL_TERM_RE.search(message) and key in PROCEDURAL_TERM_GUIDES:
                explanation = f"{explanation}\n\n{PROCEDURAL_TERM_GUIDES[key]}"
            return events + _sender_events(tracker, entry.get("sender_hint")) + _explained(explanation, key)

        if key and match_type == "suggestion":
            return events + [SlotSet("term_known", False), SlotSet("suggested_term", key),
                             SlotSet("confirm_suggestion", None)]

        # Not a glossary term, but a question we can answer ("how do I know a letter is real?").
        recovered = answer_free_text(message, Memory(tracker))
        if recovered and recovered not in (GREET_TEXT, GOODBYE_TEXT):
            return events + _explained(recovered)

        if is_clearly_off_topic(term_value):
            if failed_attempts(tracker) <= 2:
                dispatcher.utter_message(text=SETTLENL_SCOPE_TEXT)
            return events + _not_found(tracker)
        if is_gibberish(term_value) and is_gibberish(message):
            return events + _not_found(tracker)

        log_unrecognised_term(term_value, message)
        return events + _not_found(tracker)


class ActionConfirmSuggestedTerm(Action):
    """Handle yes/no to 'did you mean X?'. Off-topic or gibberish replies are not read as 'no'."""

    def name(self) -> str:
        return "action_confirm_suggested_term"

    def run(self, dispatcher: CollectingDispatcher, tracker: Tracker, domain: Dict[str, Any]) -> Events:
        latest = latest_text(tracker)
        suggested = tracker.get_slot("suggested_term")

        if latest and (is_gibberish(latest) or is_clearly_off_topic(latest)):
            if failed_attempts(tracker) <= 2:
                dispatcher.utter_message(text=SETTLENL_SCOPE_TEXT if is_clearly_off_topic(latest) else NO_YES_NO_TEXT)
                return rejected(tracker, SlotSet("confirm_suggestion", None))
            return _drop_suggestion(tracker)

        if tracker.get_slot("confirm_suggestion") and suggested in GLOSSARY:
            entry = GLOSSARY[suggested]
            return _sender_events(tracker, entry.get("sender_hint")) + _explained(entry["explanation"], suggested)
        return _drop_suggestion(tracker)


def _drop_suggestion(tracker: Tracker) -> Events:
    """'No' (or no usable answer after three tries): ask for the term again, apologising."""
    return [SlotSet("answer_valid", True), *_not_found(tracker)[1:]]
