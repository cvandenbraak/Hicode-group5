"""Actions for the ask_tax_info flow."""

from __future__ import annotations

import re
from typing import Any, Dict, List

from rasa_sdk import Action, Tracker
from rasa_sdk.events import SlotSet
from rasa_sdk.executor import CollectingDispatcher

from .nlp import is_gibberish, normalise
from .knowledge import GLOSSARY, find_terms_in_text, infer_tax_question_type, infer_tax_type
from .classify import DEFINITION_Q_RE, GRATITUDE_RE, IBAN_RE, PAY_FOR_ME_RE, is_clearly_off_topic
from .content import REFUSE_PAYMENT_TEXT, SETTLENL_SCOPE_TEXT, build_tax_answer, build_tax_details
from .router import is_tax_payment_answer, new_question_answer, tax_flow_redirect


class ActionExtractTaxContext(Action):
    """Pre-fill tax_type from the opening message so ask_tax_info answers immediately."""

    def name(self) -> str:
        return "action_extract_tax_context"

    def run(
        self,
        dispatcher: CollectingDispatcher,
        tracker: Tracker,
        domain: Dict[str, Any],
    ) -> List[Dict[str, Any]]:
        latest = (tracker.latest_message.get("text") or "").strip()
        # "Here is my IBAN ..., please pay my tax" -> never handle payments or bank details.
        if IBAN_RE.search(latest) or PAY_FOR_ME_RE.search(normalise(latest)):
            dispatcher.utter_message(text=REFUSE_PAYMENT_TEXT)
            return [SlotSet("tax_redirected", True)]
        # "What is automatische incasso?" is a term question, not a request for payment options.
        if DEFINITION_Q_RE.search(normalise(latest)):
            for key in find_terms_in_text(latest):
                if GLOSSARY.get(key, {}).get("category") != "taxes" and key not in {"kwijtschelding", "betalingsregeling"}:
                    dispatcher.utter_message(text=GLOSSARY[key]["explanation"])
                    return [SlotSet("tax_redirected", True)]
                break
        inferred = infer_tax_type(latest)
        if inferred:
            return [
                SlotSet("tax_type", inferred),
                SlotSet("tax_valid", True),
                SlotSet("tax_attempts", 0),
                SlotSet("tax_redirected", False),
            ]
        # Income tax returns, car registration, health insurance terms, toeslagen... are not
        # local taxes: answer them directly and leave the tax flow instead of asking "which tax?".
        redirect = tax_flow_redirect(latest)
        if redirect:
            dispatcher.utter_message(text=redirect)
            return [SlotSet("tax_redirected", True)]
        return [SlotSet("tax_redirected", False)]


class ActionValidateTaxType(Action):
    """Validate and typo-correct local tax type; reject off-topic/gibberish inputs."""

    def name(self) -> str:
        return "action_validate_tax_type"

    def run(
        self,
        dispatcher: CollectingDispatcher,
        tracker: Tracker,
        domain: Dict[str, Any],
    ) -> List[Dict[str, Any]]:
        latest = (tracker.latest_message.get("text") or "").strip()
        slot_val = tracker.get_slot("tax_type")

        inferred = infer_tax_type(latest)
        if inferred:
            return [
                SlotSet("tax_type", inferred),
                SlotSet("tax_valid", True),
                SlotSet("tax_attempts", 0),
            ]

        if latest and (is_gibberish(latest) or is_clearly_off_topic(latest)):
            attempts = (tracker.get_slot("tax_attempts") or 0) + 1
            if is_clearly_off_topic(latest) and attempts <= 2:
                dispatcher.utter_message(text=SETTLENL_SCOPE_TEXT)
            return [
                SlotSet("tax_type", None),
                SlotSet("tax_valid", False),
                SlotSet("tax_attempts", attempts),
            ]

        if slot_val:
            return [
                SlotSet("tax_valid", True),
                SlotSet("tax_attempts", 0),
            ]

        attempts = (tracker.get_slot("tax_attempts") or 0) + 1
        return [
            SlotSet("tax_type", None),
            SlotSet("tax_valid", False),
            SlotSet("tax_attempts", attempts),
        ]


class ActionValidateTaxFollowup(Action):
    """Reject off-topic/gibberish replies and seamlessly switch taxes when asked directly."""

    def name(self) -> str:
        return "action_validate_tax_followup"

    def run(
        self,
        dispatcher: CollectingDispatcher,
        tracker: Tracker,
        domain: Dict[str, Any],
    ) -> List[Dict[str, Any]]:
        latest = (tracker.latest_message.get("text") or "").strip()
        # A new question that is not about another local tax ("can I object?", "what happens
        # if I still don't pay?"): answer it and leave the tax flow.
        if latest and not infer_tax_type(latest):
            new_answer = new_question_answer(latest)
            if new_answer and is_tax_payment_answer(new_answer):
                # Still about this tax bill (objection, paying, remission): answer and stay in
                # the tax flow, so the next follow-up still lands here.
                dispatcher.utter_message(text=new_answer)
                return [
                    SlotSet("tax_followup", None),
                    SlotSet("tax_followup_valid", False),
                ]
            if new_answer:
                dispatcher.utter_message(text=new_answer)
                return [
                    SlotSet("tax_redirected", True),
                    SlotSet("tax_followup_valid", True),
                    SlotSet("tax_followup_attempts", 0),
                ]
        if latest and GRATITUDE_RE.search(normalise(latest)) and len(normalise(latest).split()) <= 7:
            return [
                SlotSet("tax_followup", "confirm_understanding"),
                SlotSet("tax_followup_valid", True),
                SlotSet("tax_followup_attempts", 0),
            ]
        if latest and not infer_tax_type(latest) and (is_gibberish(latest) or is_clearly_off_topic(latest)):
            attempts = (tracker.get_slot("tax_followup_attempts") or 0) + 1
            if attempts <= 2:
                if is_clearly_off_topic(latest):
                    dispatcher.utter_message(text=SETTLENL_SCOPE_TEXT)
                else:
                    dispatcher.utter_message(text="Sorry, I didn't catch that.")
            return [
                SlotSet("tax_followup", None),
                SlotSet("tax_followup_valid", False),
                SlotSet("tax_followup_attempts", attempts),
            ]

        # If the user asked directly about another tax (e.g. "how often do I pay water tax?"),
        # switch tax_type immediately and route to give_tax_details so we answer right away!
        current_tax = tracker.get_slot("tax_type")
        mentioned_tax = infer_tax_type(latest) if latest else None

        # A follow-up about something that is not a local tax (e.g. "can I get money back for my
        # rent?" -> huurtoeslag): answer it and leave the tax flow.
        if latest and not mentioned_tax:
            redirect = tax_flow_redirect(latest)
            if redirect:
                dispatcher.utter_message(text=redirect)
                return [
                    SlotSet("tax_redirected", True),
                    SlotSet("tax_followup_valid", True),
                    SlotSet("tax_followup_attempts", 0),
                ]

        if mentioned_tax and mentioned_tax != current_tax:
            return [
                SlotSet("tax_type", mentioned_tax),
                SlotSet("tax_details_given", False),
                SlotSet("tax_followup", "more_info"),
                SlotSet("tax_followup_valid", True),
                SlotSet("tax_followup_attempts", 0),
            ]

        return [
            SlotSet("tax_followup_valid", True),
            SlotSet("tax_followup_attempts", 0),
        ]


class ActionAnswerTaxQuestion(Action):
    """Answer questions about local Dutch taxes naturally based on tax type & question."""

    def name(self) -> str:
        return "action_answer_tax_question"

    def run(
        self,
        dispatcher: CollectingDispatcher,
        tracker: Tracker,
        domain: Dict[str, Any],
    ) -> List[Dict[str, Any]]:
        latest_msg = tracker.latest_message.get("text") or ""
        tax_type = tracker.get_slot("tax_type") or infer_tax_type(latest_msg)
        inferred = infer_tax_question_type(latest_msg)
        # Prefer the current message's intent unless it is generic and a slot was set
        slot_q = tracker.get_slot("tax_question_type")
        question_type = inferred if (inferred != "what_is_it" or not slot_q or latest_msg) else slot_q
        municipality = tracker.get_slot("municipality") or tracker.get_slot("last_municipality")

        answer = build_tax_answer(tax_type, question_type, municipality=municipality)
        return [
            SlotSet("tax_question_type", None),
            SlotSet("tax_answer_text", answer),
            SlotSet("tax_details_given", False),
            SlotSet("tax_followup_attempts", 0),
        ]


class ActionGiveTaxDetails(Action):
    """Provide deeper details for the currently discussed tax, or answer a specific follow-up directly."""

    def name(self) -> str:
        return "action_give_tax_details"

    def run(
        self,
        dispatcher: CollectingDispatcher,
        tracker: Tracker,
        domain: Dict[str, Any],
    ) -> List[Dict[str, Any]]:
        latest_msg = (tracker.latest_message.get("text") or "").strip()
        tax_type = tracker.get_slot("tax_type")
        municipality = tracker.get_slot("municipality") or tracker.get_slot("last_municipality")

        # If the user asks about rent support / toeslagen during a tax follow-up, answer directly!
        if latest_msg and re.search(
            r"\b(rent\s*support|rent\s*allowance|rent\s*subsidy|huurtoeslag|zorgtoeslag|toeslag\w*)\b",
            normalise(latest_msg),
        ):
            toeslagen_ans = (
                "Rent support in the Netherlands is called **huurtoeslag** (part of **toeslagen**, "
                "handled by Dienst Toeslagen at **toeslagen.nl**). To qualify, you must be 18+, "
                "registered in the BRP, rent an independent living space (*zelfstandige woonruimte*), "
                "and meet income/rent limits. You can check your eligibility with a free "
                "**Proefberekening** at **toeslagen.nl** and apply with DigiD."
            )
            return [
                SlotSet("tax_answer_text", toeslagen_ans),
                SlotSet("tax_followup_attempts", 0),
            ]

        # If the user asked a specific clarifying question (e.g. "are those included or not?"
        # or "how often do I pay water tax?") answer that specific question directly.
        if latest_msg:
            specific_q = infer_tax_question_type(latest_msg)
            if specific_q in {
                "payment_frequency",
                "whats_included",
                "same_for_everyone",
                "who_pays",
                "how_to_pay_or_reduce",
            }:
                specific_ans = build_tax_answer(tax_type, specific_q, municipality=municipality)
                return [
                    SlotSet("tax_answer_text", specific_ans),
                    SlotSet("tax_followup_attempts", 0),
                ]
            # If we just switched directly to a new tax (tax_details_given is False and user named it)
            if infer_tax_type(latest_msg) == tax_type and not tracker.get_slot("tax_details_given"):
                ans = build_tax_answer(tax_type, specific_q, municipality=municipality)
                return [
                    SlotSet("tax_answer_text", ans),
                    SlotSet("tax_followup_attempts", 0),
                ]

        if tracker.get_slot("tax_details_given"):
            contact = (
                f"the Municipality of {municipality}"
                if municipality
                else "your municipality (for example Nijmegen on 14 024 or nijmegen.nl)"
            )
            no_more = (
                f"That is all the general information I have on this tax. For questions about "
                f"your personal bill, please contact {contact}."
            )
            return [SlotSet("tax_answer_text", no_more), SlotSet("tax_followup_attempts", 0)]

        details = build_tax_details(tax_type)
        return [
            SlotSet("tax_answer_text", details),
            SlotSet("tax_details_given", True),
            SlotSet("tax_followup_attempts", 0),
        ]
