"""Actions for the ask_tax_info flow."""

from __future__ import annotations

import re
from typing import Any, Dict, Optional, Tuple

from rasa_sdk import Action, Tracker
from rasa_sdk.events import SlotSet
from rasa_sdk.executor import CollectingDispatcher

from .nlp import is_gibberish, normalise
from .knowledge import GLOSSARY, find_terms_in_text, infer_tax_question_type, infer_tax_type
from .classify import DEFINITION_Q_RE, GRATITUDE_RE, IBAN_RE, PAY_FOR_ME_RE, is_clearly_off_topic
from .content import REFUSE_PAYMENT_TEXT, SETTLENL_SCOPE_TEXT, build_tax_answer, build_tax_details
from .router import is_tax_payment_answer, screenshot_reply, new_question_answer, tax_flow_redirect
from .state import Events, Memory, accepted, only_collect_ran_this_turn, failed_attempts, latest_text, rejected, remember_topic


class ActionExtractTaxContext(Action):
    """Pre-fill tax_type from the opening message so ask_tax_info answers immediately."""

    def name(self) -> str:
        return "action_extract_tax_context"

    def run(
        self,
        dispatcher: CollectingDispatcher,
        tracker: Tracker,
        domain: Dict[str, Any],
    ) -> Events:
        latest = latest_text(tracker)
        # "Here is my IBAN ..., please pay my tax" -> never handle payments or bank details.
        if IBAN_RE.search(latest) or PAY_FOR_ME_RE.search(normalise(latest)):
            dispatcher.utter_message(text=REFUSE_PAYMENT_TEXT)
            return [SlotSet("handled_elsewhere", True)]
        # "What is automatische incasso?" is a term question, not a request for payment options.
        if DEFINITION_Q_RE.search(normalise(latest)):
            for key in find_terms_in_text(latest):
                if GLOSSARY.get(key, {}).get("category") != "taxes" and key not in {"kwijtschelding", "betalingsregeling"}:
                    dispatcher.utter_message(text=GLOSSARY[key]["explanation"])
                    return [SlotSet("handled_elsewhere", True)]
                break
        inferred = infer_tax_type(latest)
        if inferred:
            return [SlotSet("tax_type", inferred)]
        # Income tax returns, car registration, health insurance terms, toeslagen... are not
        # local taxes: answer them directly and leave the tax flow instead of asking "which tax?".
        redirect = tax_flow_redirect(latest)
        if redirect:
            dispatcher.utter_message(text=redirect)
            return [SlotSet("handled_elsewhere", True)]
        return []


class ActionValidateTaxType(Action):
    """Validate and typo-correct the tax type; reject off-topic or gibberish answers."""

    def name(self) -> str:
        return "action_validate_tax_type"

    def run(self, dispatcher: CollectingDispatcher, tracker: Tracker, domain: Dict[str, Any]) -> Events:
        latest = latest_text(tracker)
        inferred = infer_tax_type(latest)
        if inferred:
            return accepted(SlotSet("tax_type", inferred))
        redirect = tax_flow_redirect(latest) if latest else None
        if redirect:  # "can I also get help paying my rent?" -> toeslagen, not a local tax
            dispatcher.utter_message(text=redirect)
            return accepted(SlotSet("handled_elsewhere", True))
        if latest and (is_gibberish(latest) or is_clearly_off_topic(latest)):
            if is_clearly_off_topic(latest) and failed_attempts(tracker) <= 2:
                dispatcher.utter_message(text=SETTLENL_SCOPE_TEXT)
            return rejected(tracker, SlotSet("tax_type", None))
        if tracker.get_slot("tax_type"):
            return accepted()
        return rejected(tracker, SlotSet("tax_type", None))


class ActionAnswerTaxQuestion(Action):
    """Answer questions about local Dutch taxes naturally based on tax type & question."""

    def name(self) -> str:
        return "action_answer_tax_question"

    def run(
        self,
        dispatcher: CollectingDispatcher,
        tracker: Tracker,
        domain: Dict[str, Any],
    ) -> Events:
        latest_msg = latest_text(tracker)
        tax_type = tracker.get_slot("tax_type") or infer_tax_type(latest_msg)
        inferred = infer_tax_question_type(latest_msg)
        # Prefer the current message's intent unless it is generic and a slot was set
        slot_q = tracker.get_slot("tax_question_type")
        question_type = inferred if (inferred != "what_is_it" or not slot_q or latest_msg) else slot_q
        municipality = tracker.get_slot("municipality") or tracker.get_slot("last_municipality")

        answer = build_tax_answer(tax_type, question_type, municipality=municipality)
        return [SlotSet("tax_question_type", None), SlotSet("tax_answer_text", answer),
                SlotSet("tax_details_given", False), SlotSet("attempts", 0)] + remember_topic("tax")


_TOESLAGEN_RE = re.compile(r"\b(rent\s*support|rent\s*allowance|rent\s*subsidy|huurtoeslag|zorgtoeslag|toeslag\w*)\b")
_SPECIFIC_QUESTIONS = {"payment_frequency", "whats_included", "same_for_everyone", "who_pays", "how_to_pay_or_reduce"}
_TOESLAGEN_ANSWER = (
    "Rent support in the Netherlands is called **huurtoeslag** (part of **toeslagen**, handled by Dienst "
    "Toeslagen at **toeslagen.nl**). To qualify, you must be 18+, registered in the BRP, rent an independent "
    "living space (*zelfstandige woonruimte*), and meet income/rent limits. You can check your eligibility "
    "with a free **Proefberekening** at **toeslagen.nl** and apply with DigiD."
)


def tax_details(message: str, tax_type: Optional[str], details_given: bool, switched: bool,
                municipality: Optional[str]) -> Tuple[str, bool]:
    """Text for 'tell me more': a specific follow-up answer, the details, or 'that is all I know'.

    Returns (text, details_given).
    """
    if message and _TOESLAGEN_RE.search(normalise(message)):
        return _TOESLAGEN_ANSWER, details_given
    if message:
        specific = infer_tax_question_type(message)
        if specific in _SPECIFIC_QUESTIONS:
            return build_tax_answer(tax_type, specific, municipality=municipality), details_given
        if switched:
            return build_tax_answer(tax_type, specific, municipality=municipality), False
        if details_given and infer_tax_type(message) == tax_type:
            # The user named this tax again ("what is ozb tax"): answer that question again.
            return build_tax_answer(tax_type, specific, municipality=municipality), True
    if details_given:
        contact = (f"the Municipality of {municipality}" if municipality
                   else "your municipality (for example Nijmegen on 14 024 or nijmegen.nl)")
        return ("That is all the general information I have on this tax. For questions about your personal "
                f"bill, please contact {contact}."), True
    return build_tax_details(tax_type), True


class ActionHandleTaxFollowup(Action):
    """Handle the reply to 'more details, another tax, or share your letter?'.

    * A new question outside this tax: answer it and leave the flow (`handled_elsewhere`).
    * A question still about this bill (paying, objecting, remission), "more info", or another named
      tax: put the answer in `tax_answer_text` and set `tax_followup` to "more_info", so the flow asks
      the follow-up question again under that answer.
    * Off-topic or gibberish: a failed attempt.
    """

    def name(self) -> str:
        return "action_handle_tax_followup"

    def run(self, dispatcher: CollectingDispatcher, tracker: Tracker, domain: Dict[str, Any]) -> Events:
        latest = latest_text(tracker)
        norm = normalise(latest)
        current = tracker.get_slot("tax_type")
        mentioned = infer_tax_type(latest) if latest else None
        municipality = tracker.get_slot("last_municipality")

        # A new screenshot always gets its own answer, even if it is about the same tax.
        shot = screenshot_reply(latest)
        if shot:
            dispatcher.utter_message(text=shot)
            return accepted(SlotSet("handled_elsewhere", True), *remember_topic("letter"))
        if latest and not mentioned:
            new_answer = new_question_answer(latest, Memory(tracker))
            if new_answer and is_tax_payment_answer(new_answer):
                return accepted(SlotSet("tax_followup", "more_info"), SlotSet("tax_answer_text", new_answer))
            if new_answer:
                dispatcher.utter_message(text=new_answer)
                topic = getattr(new_answer, "topic", None)
                return accepted(SlotSet("handled_elsewhere", True), *(remember_topic(topic) if topic else []))
        if latest and GRATITUDE_RE.search(norm) and len(norm.split()) <= 7:
            return accepted(SlotSet("tax_followup", "confirm_understanding"))
        if latest and not mentioned and (is_gibberish(latest) or is_clearly_off_topic(latest)):
            if failed_attempts(tracker) <= 2:
                dispatcher.utter_message(text=SETTLENL_SCOPE_TEXT if is_clearly_off_topic(latest)
                                         else "Sorry, I didn't catch that.")
            return rejected(tracker, SlotSet("tax_followup", None))
        if latest and not mentioned:
            redirect = tax_flow_redirect(latest)
            if redirect:
                dispatcher.utter_message(text=redirect)
                return accepted(SlotSet("handled_elsewhere", True))

        switched = bool(mentioned and mentioned != current)
        if switched or tracker.get_slot("tax_followup") == "more_info":
            tax_type = mentioned if switched else current
            given = False if switched else bool(tracker.get_slot("tax_details_given"))
            text, given = tax_details(latest, tax_type, given, switched, municipality)
            return accepted(SlotSet("tax_type", tax_type), SlotSet("tax_followup", "more_info"),
                            SlotSet("tax_answer_text", text), SlotSet("tax_details_given", given))
        return accepted()


class ValidateTaxFollowup(Action):
    """`validate_tax_followup` hook: Rasa runs it after every message while the follow-up question is
    open. If the LLM left the slot empty but the message is a new screenshot or a new question, fill
    it so action_handle_tax_followup answers instead of the question being repeated."""

    def name(self) -> str:
        return "validate_tax_followup"

    def run(self, dispatcher: CollectingDispatcher, tracker: Tracker, domain: Dict[str, Any]) -> Events:
        if tracker.get_slot("tax_followup") is not None or not only_collect_ran_this_turn(tracker):
            return []
        latest = latest_text(tracker)
        if latest and (screenshot_reply(latest) or new_question_answer(latest, Memory(tracker))):
            return [SlotSet("tax_followup", "more_info")]
        return []
