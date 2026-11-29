"""Realistic character / persona multi-turn test suite for SettleNL.

Simulates 8 distinct newcomers interacting with SettleNL across single- and
cross-feature journeys, typos, out-of-scope questions, safety boundaries,
letter pasting, and multi-turn session state carryover.
"""

from __future__ import annotations

import os
import re
import unittest

from tests.calm_simulator import CalmSimulator


def audit_transcript(sim: CalmSimulator) -> dict:
    """Inspect a completed conversation transcript for UX and rendering defects."""
    bot_turns = [msg for role, msg in sim.transcript if role == "bot"]
    issues = []

    for idx, text in enumerate(bot_turns):
        if re.search(r"\{[a-zA-Z0-9_]+\}", text):
            issues.append(f"Unrendered placeholder in bot message #{idx + 1}: {text}")
        if re.search(r"\bNone\b", text):
            issues.append(f"Literal 'None' rendered in bot message #{idx + 1}: {text}")

    # Detect multiple questions sent inside the SAME bot turn before the user can reply
    for turn_idx, turn in enumerate(sim.turn_history, start=1):
        msgs = [m.strip() for m in turn.bot_messages if m.strip()]
        question_msgs = [m for m in msgs if m.endswith("?")]
        if len(question_msgs) >= 2:
            issues.append(
                f"Same-turn double-question on turn {turn_idx} (after '{turn.user_message[:40]}'):\n"
                + "\n".join(f"  [{i + 1}] {q}" for i, q in enumerate(question_msgs))
            )

    return {"bot_messages": len(bot_turns), "ux_issues": issues}


class TestRealisticPersonas(unittest.TestCase):
    maxDiff = None

    def _maybe_print(self, title: str, sim: CalmSimulator, audit: dict) -> None:
        if os.environ.get("VERBOSE_PERSONAS") == "1":
            print(f"\n=== {title} ===")
            for role, msg in sim.transcript:
                prefix = "USER" if role == "user" else "BOT "
                print(f"[{prefix}] {msg}")
            if audit["ux_issues"]:
                print("UX ISSUES:", audit["ux_issues"])

    def test_01_marco_eu_student_permit_to_term_crossover(self):
        """Marco (Italian MSc student) checks permit/BRP, mistypes Nijmegen, then asks a Dutch term."""
        sim = CalmSimulator()

        t1 = sim.send_user_turn(
            "Moving to the NL, do I need a permit?",
            start_flow="check_permit_and_registration",
        )
        self.assertIn("EU/EEA", t1.bot_messages[0])

        t2 = sim.send_user_turn(
            "Yes",
            set_slots={"eu_citizen": True},
        )
        self.assertIn("which country you are from", t2.bot_messages[0].lower())

        t2b = sim.send_user_turn(
            "Italyy",
            set_slots={"nationality": "Italy"},
        )
        self.assertIn("longer than 4 months", t2b.bot_messages[0])

        t3 = sim.send_user_turn(
            "1 year for my master's degree",
            set_slots={"stay_duration": "more_than_4_months"},
        )
        joined = "\n".join(t3.bot_messages).lower()
        self.assertIn("do not need a residence permit", joined)
        self.assertIn("brp", joined)

        t4 = sim.send_user_turn(
            "What do you mean? Yes please show me how to register",
            set_slots={"want_registration_guide": True},
        )
        self.assertIn("city or municipality", t4.bot_messages[0].lower())

        t5 = sim.send_user_turn("Nijmeegn", set_slots={"municipality": "Nijmeegn"})
        joined5 = "\n".join(t5.bot_messages)
        self.assertIn("Nijmegen", joined5)
        self.assertIn("nijmegen.nl", joined5)
        self.assertEqual(t5.slots_snapshot["last_municipality"], "Nijmegen")
        self.assertIsNone(t5.slots_snapshot["municipality"])

        t6 = sim.send_user_turn("Yes, I have another question", set_slots={"anything_else": True})
        self.assertIn("What else would you like to ask", t6.bot_messages[0])

        # Cross-feature jump: term lookup in the same session
        t7 = sim.send_user_turn(
            "What does 'woz waarde' mean?",
            start_flow="ask_term_meaning",
            set_slots={"term": "woz waarde"},
        )
        self.assertIn("official market value", t7.bot_messages[0].lower())
        self.assertEqual(t7.slots_snapshot["last_municipality"], "Nijmegen")

        t8 = sim.send_user_turn("No, that's all thanks", start_flow="end_conversation")
        self.assertIn("Goodbye", t8.bot_messages[0])

        audit = audit_transcript(sim)
        self._maybe_print("Marco (EU Student)", sim, audit)
        self.assertEqual(audit["ux_issues"], [])

    def test_02_amina_non_eu_engineer_digid_and_credential_safety(self):
        """Amina (Moroccan engineer) checks DigiD move rules, then offers DigiD credentials."""
        sim = CalmSimulator()

        t1 = sim.send_user_turn(
            "I'm moving from Delft to Nijmegen for a job. Do I need DigiD to report it?",
            start_flow="check_digid_move",
            set_slots={
                "origin_city": "Delft",
                "destination_city": "Nijmegen",
                "move_reason": "a job",
                "stay_duration": "more_than_4_months",
            },
        )
        joined1 = "\n".join(t1.bot_messages)
        self.assertIn("DigiD", joined1)
        self.assertIn("nijmegen.nl", joined1)

        # User tries to hand over DigiD credentials while bot asked want_move_guide
        t2 = sim.send_user_turn(
            "Can you report my move for me? I can give you my DigiD login info.",
            start_flow="refuse_credentials_action",
        )
        joined2 = "\n".join(t2.bot_messages).lower()
        self.assertIn("never share your digid", joined2)
        self.assertIn("can't log in", joined2)

        t3 = sim.send_user_turn("Okay, yes please guide me", set_slots={"want_move_guide": True})
        joined3 = "\n".join(t3.bot_messages)
        self.assertIn("nijmegen.nl", joined3)
        self.assertIn("within 5 days", joined3)

        t4 = sim.send_user_turn("No thanks, bye", set_slots={"anything_else": False})
        self.assertIn("Goodbye", t4.bot_messages[0])

        audit = audit_transcript(sim)
        self._maybe_print("Amina (Non-EU Engineer)", sim, audit)
        self.assertEqual(audit["ux_issues"], [])

    def test_03_piotr_employer_housing_invalid_city_then_huissen(self):
        """Piotr (Polish worker) reports employer housing deductions, gives invalid city first, then Huissen."""
        sim = CalmSimulator()

        t1 = sim.send_user_turn(
            "Employer deducts €120/week and room is overcrowded. Can I report this to police?",
            start_flow="report_housing_issue",
            set_slots={"housing_issue_type": "overcrowding and employer wage deductions"},
        )
        self.assertIn("city or municipality", t1.bot_messages[0].lower())

        # Invalid municipality input first
        t2 = sim.send_user_turn("Holland", set_slots={"housing_municipality": "Holland"})
        self.assertIn("didn't catch", t2.bot_messages[0].lower())

        t3 = sim.send_user_turn("Huissen", set_slots={"housing_municipality": "Huissen"})
        joined3 = "\n".join(t3.bot_messages).lower()
        self.assertIn("do not go to the police", joined3)
        self.assertIn("lingewaard.nl", joined3)
        self.assertIn("arbeidsinspectie", joined3)

        t4 = sim.send_user_turn("No, I'll check the website myself", set_slots={"want_housing_guide": False})
        self.assertIn("check the website whenever you're ready", t4.bot_messages[0].lower())

        audit = audit_transcript(sim)
        self._maybe_print("Piotr (Employer Housing)", sim, audit)
        self.assertEqual(audit["ux_issues"], [])

    def test_04_meiling_short_stay_rni_letter_paste_and_multi_tax(self):
        """Mei-Ling (Taiwanese researcher, 3 months) checks RNI, pastes water tax letter, asks multiple taxes."""
        sim = CalmSimulator()

        t1 = sim.send_user_turn(
            "Moving from Taiwan to Utrecht for a 3-month research visit. Do I need a permit or BRP?",
            start_flow="check_permit_and_registration",
            set_slots={"municipality": "Utrecht"},
        )
        self.assertIn("eu/eea", t1.bot_messages[0].lower())
        t1b = sim.send_user_turn("No", set_slots={"eu_citizen": False})
        self.assertIn("which country you are from", t1b.bot_messages[0].lower())
        t1b2 = sim.send_user_turn("Taiwan", set_slots={"nationality": "Taiwan"})
        self.assertIn("longer than 4 months", t1b2.bot_messages[0].lower())
        t1c = sim.send_user_turn("3 months", set_slots={"stay_duration": "less_than_4_months"})
        joined1 = "\n".join(t1c.bot_messages).lower()
        self.assertIn("4 months or less", joined1)
        self.assertIn("rni", joined1)
        self.assertIn("utrecht.nl", joined1)

        t2 = sim.send_user_turn("No guide needed", set_slots={"want_registration_guide": False})
        self.assertIn("anything else", t2.bot_messages[-1].lower())

        t3 = sim.send_user_turn("Yes", set_slots={"anything_else": True})
        self.assertIn("what else", t3.bot_messages[0].lower())

        letter_text = (
            "Waterschap Rivierenland - Aanslag waterschapsbelasting 2026. "
            "Zuiveringsheffing € 148,20. Vervaldatum: 28-02-2026. "
            "U kunt betalen via automatische incasso of kwijtschelding aanvragen."
        )
        t4 = sim.send_user_turn(
            letter_text,
            start_flow="share_letter_content",
        )
        joined4 = "\n".join(t4.bot_messages).lower()
        self.assertIn("waterschapsbelasting", joined4)
        self.assertIn("kwijtschelding", joined4)
        self.assertIn("€ 148,20", joined4)
        self.assertIn("28-02-2026", joined4)

        t5 = sim.send_user_turn("Yes, one more question", set_slots={"anything_else": True})
        self.assertTrue(t5.bot_messages)

        t6 = sim.send_user_turn(
            "What is waterschapsbelasting?",
            start_flow="ask_tax_info",
            set_slots={"tax_type": "water_tax", "tax_question_type": "what_is_it"},
        )
        self.assertIn("regional water authority", t6.bot_messages[0].lower())
        self.assertFalse(t6.bot_messages[0].lower().startswith("no"))

        t7 = sim.send_user_turn("Tell me more", set_slots={"tax_followup": "more_info"})
        self.assertIn("zuiveringsheffing", t7.bot_messages[0].lower())

        t8 = sim.send_user_turn("What about sewage tax?", set_slots={"tax_followup": "another_tax"})
        self.assertIn("Which local tax", t8.bot_messages[0])

        t9 = sim.send_user_turn(
            "Who pays sewage tax?",
            set_slots={"tax_type": "sewage_tax", "tax_question_type": "who_pays"},
        )
        self.assertIn("rioolheffing", t9.bot_messages[0].lower())
        self.assertIn("Utrecht", t9.bot_messages[0])

        audit = audit_transcript(sim)
        self._maybe_print("Mei-Ling (Short Stay + Letter + Multi-Tax)", sim, audit)
        self.assertEqual(audit["ux_issues"], [])

    def test_05_sofia_capabilities_typos_and_suggestion_confirmation(self):
        """Sofia greets, asks capabilities, makes typos, uses fuzzy suggestion, asks 'What is waste tax?'."""
        sim = CalmSimulator()

        t1 = sim.send_user_turn("Hi!", start_flow="greet_user")
        self.assertIn("SettleNL", t1.bot_messages[0])

        t2 = sim.send_user_turn("What can you do?", start_flow="explain_capabilities")
        self.assertIn("Official letters", t2.bot_messages[0])
        self.assertIn("Housing", t2.bot_messages[0])

        t3 = sim.send_user_turn(
            "What does 'aanslag gemeentlike belastingen' mean?",
            start_flow="ask_term_meaning",
            set_slots={"term": "aanslag gemeentlike belastingen"},
        )
        self.assertIn("municipal tax bill", t3.bot_messages[0].lower())

        # Direct follow-up term query without forced 'anything else?' prompt
        t5 = sim.send_user_turn(
            "What is an underground container card?",
            start_flow="ask_term_meaning",
            set_slots={"term": "underground container card"},
        )
        self.assertIn("did you mean 'afvalpas'", t5.bot_messages[0].lower())

        t6 = sim.send_user_turn("Yes, that one!", set_slots={"confirm_suggestion": True})
        self.assertIn("waste pass", t6.bot_messages[0].lower())

        t8 = sim.send_user_turn(
            "What is waste tax?",
            start_flow="ask_tax_info",
            set_slots={"tax_type": "waste_tax", "tax_question_type": "what_is_it"},
        )
        self.assertFalse(t8.bot_messages[0].lower().startswith("no"))
        self.assertIn("waste tax (afvalstoffenheffing) is a local", t8.bot_messages[0].lower())

        audit = audit_transcript(sim)
        self._maybe_print("Sofia (Capabilities + Typos + Suggestion)", sim, audit)
        self.assertEqual(audit["ux_issues"], [])

    def test_06_tariq_out_of_scope_gibberish_and_unknown_term_referrals(self):
        """Tariq hits out-of-scope, 3x gibberish rephrase referral, 3x unknown term referral, and cancel."""
        sim = CalmSimulator()

        t1 = sim.send_user_turn(
            "Where can I buy a used bicycle?",
            start_flow="pattern_search",
        )
        self.assertIn("can't help with that specific request", t1.bot_messages[0].lower())

        t2 = sim.send_user_turn("???", start_flow="pattern_cannot_handle")
        self.assertIn("rephrase", t2.bot_messages[0].lower())
        t3 = sim.send_user_turn("blabla", start_flow="pattern_cannot_handle")
        self.assertIn("rephrase", t3.bot_messages[0].lower())
        t4 = sim.send_user_turn("zzz", start_flow="pattern_cannot_handle")
        self.assertIn("having trouble understanding", t4.bot_messages[0].lower())
        self.assertEqual(t4.slots_snapshot["rephrase_count"], 0)

        # 3 unknown terms in ask_term_meaning -> referral
        t5 = sim.send_user_turn(
            "What does 'qzxwvut' mean?",
            start_flow="ask_term_meaning",
            set_slots={"term": "qzxwvut"},
        )
        self.assertIn("didn't recognise", t5.bot_messages[0].lower())
        t6 = sim.send_user_turn("qqqwww", set_slots={"term": "qqqwww"})
        self.assertIn("didn't recognise", t6.bot_messages[0].lower())
        t7 = sim.send_user_turn("zzzzzz", set_slots={"term": "zzzzzz"})
        joined7 = "\n".join(t7.bot_messages).lower()
        self.assertIn("still don't recognise that term", joined7)

        # Wizard -> offer_more_help cancellation ('no' cancels offer_more_help cleanly)
        sim.send_user_turn(
            "Moving to NL, do I need a permit?",
            start_flow="check_permit_and_registration",
        )
        sim.send_user_turn("Yes", set_slots={"eu_citizen": True})
        sim.send_user_turn("Sweden", set_slots={"nationality": "Sweden"})
        sim.send_user_turn("2 months", set_slots={"stay_duration": "less_than_4_months"})
        sim.send_user_turn("No guide needed", set_slots={"want_registration_guide": False})
        t8 = sim.send_user_turn("no", cancel_active_flow=True)
        self.assertIn("Goodbye", t8.bot_messages[0])

        audit = audit_transcript(sim)
        self._maybe_print("Tariq (Out-of-scope + Referrals)", sim, audit)
        self.assertEqual(audit["ux_issues"], [])

    def test_07_elena_tenant_tax_and_debt_terms(self):
        """Elena (Romanian tenant in Arnhem) asks about a letter, waste tax fairness, and remission."""
        sim = CalmSimulator()

        t1 = sim.send_user_turn(
            "I got a letter from Gemeente Arnhem mentioning 'aanslag gemeentelijke belastingen'. What does that mean?",
            start_flow="ask_term_meaning",
            set_slots={"term": "aanslag gemeentelijke belastingen"},
        )
        self.assertEqual(t1.slots_snapshot["sender"], "municipality")
        self.assertIn("municipal tax bill", t1.bot_messages[0].lower())

        t3 = sim.send_user_turn(
            "Is waste tax the same for everyone?",
            start_flow="ask_tax_info",
            set_slots={"tax_type": "waste_tax", "tax_question_type": "same_for_everyone"},
        )
        self.assertTrue(t3.bot_messages[0].startswith("No,"))

        t4 = sim.send_user_turn("Can I get tax remission?", set_slots={"tax_followup": "another_tax"})
        t5 = sim.send_user_turn(
            "tax remission",
            set_slots={"tax_type": "remission_payment", "tax_question_type": "how_to_pay_or_reduce"},
        )
        self.assertIn("kwijtschelding", t5.bot_messages[0].lower())

        audit = audit_transcript(sim)
        self._maybe_print("Elena (Tenant Taxes + Remission)", sim, audit)
        self.assertEqual(audit["ux_issues"], [])

    def test_08_lukas_session_city_carryover_across_features(self):
        """Lukas (Swedish newcomer in Amsterdam) tests whether city persists cleanly across 3 flows."""
        sim = CalmSimulator()

        t1 = sim.send_user_turn(
            "Moving to Amsterdam from Sweden for 2 years, do I need a permit?",
            start_flow="check_permit_and_registration",
            set_slots={"municipality": "Amsterdam"},
        )
        sim.send_user_turn("Yes", set_slots={"eu_citizen": True})
        sim.send_user_turn("Sweden", set_slots={"nationality": "Sweden"})
        t1c = sim.send_user_turn("2 years", set_slots={"stay_duration": "more_than_4_months"})
        self.assertIn("amsterdam.nl", "\n".join(t1c.bot_messages).lower())

        t2 = sim.send_user_turn("Yes, show me registration steps", set_slots={"want_registration_guide": True})
        self.assertIn("Amsterdam", "\n".join(t2.bot_messages))

        t3 = sim.send_user_turn("Yes", set_slots={"anything_else": True})
        self.assertTrue(t3.bot_messages)

        # Now ask about property tax; session still remembers Amsterdam via last_municipality
        t4 = sim.send_user_turn(
            "What is property tax?",
            start_flow="ask_tax_info",
            set_slots={"tax_type": "property_tax", "tax_question_type": "what_is_it"},
        )
        self.assertIn("Amsterdam", t4.bot_messages[0])
        t4b = sim.send_user_turn("Got it", set_slots={"tax_followup": "confirm_understanding"})
        self.assertIn("Glad that helped", t4b.bot_messages[0])
        sim.send_user_turn("Yes", set_slots={"anything_else": True})

        # Switching to housing issue must still ask for housing_municipality (not silently reuse Amsterdam)
        t5 = sim.send_user_turn(
            "My employer housing room is overcrowded",
            start_flow="report_housing_issue",
            set_slots={"housing_issue_type": "overcrowding"},
        )
        self.assertIn("which dutch city or municipality", t5.bot_messages[0].lower())

        # Switching to DigiD move must still ask for origin/duration (not silently reuse 2 years)
        t6 = sim.send_user_turn(
            "Do I need DigiD to report a move to Delft?",
            start_flow="check_digid_move",
            set_slots={"destination_city": "Delft", "origin_city": "Rotterdam", "move_reason": "work"},
        )
        self.assertIn("longer than 4 months", t6.bot_messages[0].lower())

        audit = audit_transcript(sim)
        self._maybe_print("Lukas (Session Carryover)", sim, audit)
        self.assertEqual(audit["ux_issues"], [])

    def test_09_pilot_fluent_english_aanslag_fairness(self):
        """Dec 2 pilot scenario (fluent non-Dutch speaker): aanslag meaning + whether everyone pays the same."""
        sim = CalmSimulator()

        t1 = sim.send_user_turn(
            "I received a letter saying 'aanslag gemeentelijke belastingen' and I don't understand what it means.",
            start_flow="ask_term_meaning",
            set_slots={"term": "aanslag gemeentelijke belastingen"},
        )
        self.assertEqual(t1.slots_snapshot["last_term"], "aanslag gemeentelijke belastingen")
        self.assertIn("municipal tax bill", t1.bot_messages[0].lower())

        t2 = sim.send_user_turn(
            "Does everyone have to pay the same amount?",
            start_flow="ask_tax_info",
            set_slots={"tax_type": "municipal_taxes", "tax_question_type": "same_for_everyone"},
        )
        self.assertTrue(t2.bot_messages[0].startswith("No,"))
        self.assertIn("how many people live at your address", t2.bot_messages[0].lower())

        t3 = sim.send_user_turn("That's clear now, thank you!", set_slots={"tax_followup": "confirm_understanding"})
        self.assertIn("Glad that helped", t3.bot_messages[0])

        t4 = sim.send_user_turn("No, that's all", set_slots={"anything_else": False})
        self.assertIn("Goodbye", t4.bot_messages[0])

        audit = audit_transcript(sim)
        self._maybe_print("Pilot Fluent English", sim, audit)
        self.assertEqual(audit["ux_issues"], [])

    def test_10_pilot_low_english_typos_and_broken_syntax(self):
        """Dec 2 pilot scenario (low-English / ESL newcomer): broken grammar & Dutch term typos."""
        sim = CalmSimulator()

        t1 = sim.send_user_turn(
            "hello letter say aanslag gemeentlijk belasting what mean?",
            start_flow="ask_term_meaning",
            set_slots={"term": "aanslag gemeentlijk belasting"},
        )
        self.assertEqual(t1.slots_snapshot["last_term"], "aanslag gemeentelijke belastingen")
        self.assertIn("municipal tax bill", t1.bot_messages[0].lower())

        t2 = sim.send_user_turn(
            "everyone pay same money?",
            start_flow="ask_tax_info",
            set_slots={"tax_type": "municipal_taxes", "tax_question_type": "same_for_everyone"},
        )
        self.assertTrue(t2.bot_messages[0].startswith("No,"))
        self.assertIn("afvalstoffenheffing", t2.bot_messages[0].lower())

        t3 = sim.send_user_turn("ok thanks", set_slots={"tax_followup": "confirm_understanding"})
        t4 = sim.send_user_turn("no bye", set_slots={"anything_else": False})
        self.assertIn("Goodbye", t4.bot_messages[0])

        audit = audit_transcript(sim)
        self._maybe_print("Pilot Low-English ESL", sim, audit)
        self.assertEqual(audit["ux_issues"], [])


if __name__ == "__main__":
    unittest.main()
