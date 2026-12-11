"""Actions for pasted or uploaded letters."""

from __future__ import annotations

import re
from typing import Any, Dict, List

from rasa_sdk import Action, Tracker
from rasa_sdk.events import SlotSet
from rasa_sdk.executor import CollectingDispatcher

from .nlp import normalise
from .knowledge import AMOUNT_RE, detect_sender, find_terms_in_text
from .classify import NON_PAYMENT_RE, PAY_IN_PARTS_RE, REMISSION_CUE_RE, is_clearly_off_topic, is_scam_report
from .content import (
    NON_PAYMENT_TEXT,
    SCAM_WARNING_TEXT,
    SETTLENL_SCOPE_TEXT,
    build_letter_action_steps,
    build_tax_answer,
    explain_letter,
)
from .general import answered_elsewhere
from .router import near_scope_referral, screenshot_reply, what_is_this
from .state import latest_text, remember_topic, richest_letter_text


class ActionCheckLetterInMessage(Action):
    """Capture verbatim letter text if the user already pasted it in their message."""

    def name(self) -> str:
        return "action_check_letter_in_message"

    def run(
        self,
        dispatcher: CollectingDispatcher,
        tracker: Tracker,
        domain: Dict[str, Any],
    ) -> List[Dict[str, Any]]:
        message = latest_text(tracker)
        is_meta_question = message.endswith("?") and len(message) < 150 and not AMOUNT_RE.search(message)
        looks_like_letter = not is_meta_question and (
            len(message) >= 150
            or (len(message) >= 60 and bool(AMOUNT_RE.search(message) or find_terms_in_text(message)))
        )
        events: List[Dict[str, Any]] = []
        if looks_like_letter:
            events.append(SlotSet("letter_content", message))
            detected_sender = detect_sender(message)
            if detected_sender:
                events.append(SlotSet("sender", detected_sender))
        return events


class ActionExplainLetter(Action):
    """Explain recognised terms, amounts, and dates from the stored letter."""

    def name(self) -> str:
        return "action_explain_letter"

    def run(
        self,
        dispatcher: CollectingDispatcher,
        tracker: Tracker,
        domain: Dict[str, Any],
    ) -> List[Dict[str, Any]]:
        slot_letter = (tracker.get_slot("letter_content") or "").strip()
        latest = latest_text(tracker)
        # Preserve the full raw user message if the LLM shortened it while filling the slot
        letter = latest if len(latest) > len(slot_letter) else slot_letter

        events: List[Dict[str, Any]] = []
        if letter and letter != slot_letter:
            events.append(SlotSet("letter_content", letter))

        detected_sender = detect_sender(letter)
        if detected_sender and not tracker.get_slot("sender"):
            events.append(SlotSet("sender", detected_sender))

        explanation = explain_letter(letter)
        if explanation is None:
            if is_clearly_off_topic(letter) and len(letter) < 120:
                dispatcher.utter_message(text=SETTLENL_SCOPE_TEXT)
            elif letter.endswith("?") and len(letter) < 160:
                dispatcher.utter_message(
                    text=(
                        "I'd be happy to help! You can attach or paste a screenshot of the letter, "
                        "paste the main text (leaving out personal details like your name, BSN, or "
                        "bank account), or simply ask me about any specific Dutch word or phrase on it."
                    )
                )
            else:
                dispatcher.utter_message(
                    text=(
                        "I'm sorry, I could not recognise any official terms in that text, so I "
                        "cannot explain it reliably. You can contact the organisation that sent "
                        "the letter—their phone number is normally printed at the top or bottom."
                    )
                )
        else:
            dispatcher.utter_message(text=explanation)
            if letter:
                events.append(SlotSet("uploaded_letter_text", letter[:4000]))
            events += remember_topic("letter")
        return events


class ActionExplainLetterActions(Action):
    """Give a detailed step-by-step action checklist based on the user's previously shared letter."""

    def name(self) -> str:
        return "action_explain_letter_actions"

    def run(
        self,
        dispatcher: CollectingDispatcher,
        tracker: Tracker,
        domain: Dict[str, Any],
    ) -> List[Dict[str, Any]]:
        handled = answered_elsewhere(dispatcher, tracker, on_topic=True)
        if handled is not None:
            return handled
        latest = latest_text(tracker)
        # "bad photo sorry, what is it" + screenshot: say what the letter is, not just the steps.
        if latest and what_is_this(latest):
            explained = screenshot_reply(latest)
            if explained:
                dispatcher.utter_message(text=explained)
                return remember_topic("letter")
        if latest and NON_PAYMENT_RE.search(normalise(latest)):
            dispatcher.utter_message(text=NON_PAYMENT_TEXT)
            return remember_topic("remission")
        if latest and is_scam_report(latest):
            dispatcher.utter_message(text=SCAM_WARNING_TEXT)
            return []
        user_typed = re.split(r"\bscreenshot\s+text\s*:", latest, maxsplit=1, flags=re.I)[0]
        if user_typed and not AMOUNT_RE.search(user_typed):
            other = near_scope_referral(user_typed)
            topic = None
            if other is None and REMISSION_CUE_RE.search(normalise(user_typed)):
                other, topic = build_tax_answer("remission_payment", "how_to_pay_or_reduce"), "remission"
            if other:
                dispatcher.utter_message(text=other)
                return remember_topic(topic) if topic else []
        # The LLM sometimes overwrites letter_content with a short paraphrase; the uploaded
        # screenshot text is kept separately in a controlled slot, so prefer the richer one.
        letter = richest_letter_text(tracker)
        # Only look at what the user typed, not the OCR text appended after "Screenshot text:".
        user_part = re.split(r"\bscreenshot\s+text\s*:", latest, maxsplit=1, flags=re.I)[0]
        # (A pasted letter can itself mention "automatische incasso"; only short questions count.)
        if (
            user_part
            and len(user_part) <= 160
            and not AMOUNT_RE.search(user_part)
            and PAY_IN_PARTS_RE.search(normalise(user_part))
        ):
            answer = build_tax_answer("remission_payment", "how_to_pay_or_reduce")
            if letter and re.search(r"\b(termijn\w*|automatische\s+incasso)\b", letter, re.I):
                answer += (
                    "\n\nYour letter itself already offers this: you can pay in instalments "
                    "(termijnen) via direct debit (automatische incasso)."
                )
            dispatcher.utter_message(text=answer)
            return remember_topic("remission")
        source_text = letter or latest
        dispatcher.utter_message(text=build_letter_action_steps(source_text))
        return remember_topic("letter")
