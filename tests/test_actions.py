"""Unit tests for SettleNL custom actions, glossary matching, and config integrity."""

from __future__ import annotations

import inspect
import json
import re
import sys
import types
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


from tests.calm_simulator import ensure_rasa_sdk_stub

ensure_rasa_sdk_stub()

import actions as act  # noqa: E402
from rasa_sdk import Action, Tracker  # noqa: E402
from rasa_sdk.executor import CollectingDispatcher  # noqa: E402


def _slots_from_events(events):
    return {e["name"]: e["value"] for e in events if e.get("event") == "slot"}


class TestGlossaryAndLookup(unittest.TestCase):
    def test_external_glossary_loaded_and_expanded(self):
        self.assertGreaterEqual(len(act.GLOSSARY), 45)
        for key, entry in act.GLOSSARY.items():
            self.assertIn("explanation", entry, key)
            self.assertIn("aliases", entry, key)
            self.assertTrue(entry["explanation"].strip(), key)

    def test_exact_alias_diacritic_and_compound_matches(self):
        self.assertEqual(act.lookup_term("aanslag gemeentelijke belastingen"), "aanslag gemeentelijke belastingen")
        self.assertEqual(act.lookup_term("OZB"), "onroerendezaakbelasting")
        self.assertEqual(act.lookup_term("woz waarde"), "woz-waarde")
        self.assertEqual(act.lookup_term("wozwaarde"), "woz-waarde")
        self.assertEqual(act.lookup_term("beëdigd vertaler"), "beedigd vertaler")
        self.assertEqual(act.lookup_term("beedigd vertaler"), "beedigd vertaler")

    def test_typo_and_phrase_fuzzy_matching(self):
        self.assertEqual(act.lookup_term("afvalstofenhefing"), "afvalstoffenheffing")
        self.assertEqual(
            act.lookup_term("what does aanslag gemeentlike belastingen mean?"),
            "aanslag gemeentelijke belastingen",
        )
        self.assertEqual(act.lookup_term("waterschapsbelsting"), "waterschapsbelasting")
        self.assertEqual(act.lookup_term("rioolhefing"), "rioolheffing")
        self.assertEqual(act.lookup_term("kwijtscheldng"), "kwijtschelding")
        self.assertEqual(act.lookup_term("vervaldatm"), "vervaldatum")
        self.assertEqual(act.lookup_term("digdi"), "digid")

    def test_off_topic_sentences_do_not_trigger_false_glossary_suggestions(self):
        for phrase in [
            "I would like to order a pizza",
            "I want a glass of water",
            "Where can I buy a used bicycle?",
            "My dog loves playing in the park",
        ]:
            key, _, match_type = act.lookup_term_match(phrase)
            self.assertEqual(match_type, "none", f"Unexpected match {key} ({match_type}) for {phrase!r}")

    def test_suggestion_tier_and_confirmation_action(self):
        key, score, match_type = act.lookup_term_match("underground container card")
        self.assertEqual(key, "afvalpas")
        self.assertEqual(match_type, "suggestion")
        self.assertGreaterEqual(score, 0.68)

        # Confirmation flow accepts suggestion
        action = act.ActionConfirmSuggestedTerm()
        events = action.run(
            CollectingDispatcher(),
            Tracker({"suggested_term": "afvalpas", "confirm_suggestion": True}),
            {},
        )
        updated = _slots_from_events(events)
        self.assertTrue(updated["term_known"])
        self.assertEqual(updated["term"], "afvalpas")
        self.assertIn("waste pass", updated["term_explanation"].lower())

        # Rejection counts a failed attempt
        events_rej = action.run(
            CollectingDispatcher(),
            Tracker({"suggested_term": "afvalpas", "confirm_suggestion": False, "attempts": 1}),
            {},
        )
        updated_rej = _slots_from_events(events_rej)
        self.assertFalse(updated_rej["term_known"])
        self.assertEqual(updated_rej["attempts"], 2)

    def test_explain_letter_extracts_terms_amounts_and_dates(self):
        letter = (
            "Gemeente Nijmegen - Aanslag gemeentelijke belastingen 2026. "
            "Afvalstoffenheffing € 312,00 en rioolheffing € 184,50. "
            "Vervaldatum: 31-03-2026. U kunt ook automatische incasso gebruiken."
        )
        explanation = act.explain_letter(letter)
        self.assertIsNotNone(explanation)
        self.assertIn("afvalstoffenheffing", explanation.lower())
        self.assertIn("rioolheffing", explanation.lower())
        self.assertIn("€ 312,00", explanation)
        self.assertIn("31-03-2026", explanation)


class TestCountryAndSpellingRobustness(unittest.TestCase):
    def test_eu_and_non_eu_country_resolution_with_typos(self):
        eu_cases = [
            ("Polan", "Poland"),
            ("Poalnd", "Poland"),
            ("Polish", "Poland"),
            ("Polska", "Poland"),
            ("I'm from Polan", "Poland"),
            ("No, Polan", "Poland"),
            ("Germny", "Germany"),
            ("Itlay", "Italy"),
            ("Italyy", "Italy"),
            ("Spian", "Spain"),
            ("Frnce", "France"),
            ("Belguim", "Belgium"),
            ("Swedn", "Sweden"),
            ("Switzerlan", "Switzerland"),
            ("Netherlnds", "Netherlands"),
            ("Czech Republic", "Czechia"),
        ]
        for raw, expected in eu_cases:
            canon, is_eu, mtype = act.resolve_country(raw)
            self.assertEqual(canon, expected, f"Failed for {raw!r}: got {(canon, is_eu, mtype)}")
            self.assertTrue(is_eu, f"Expected EU=True for {raw!r}")

        non_eu_cases = [
            ("Morroco", "Morocco"),
            ("Tiawan", "Taiwan"),
            ("Ukriane", "Ukraine"),
            ("UK", "United Kingdom"),
            ("USA", "United States"),
            ("United Kingdm", "United Kingdom"),
            ("Turky", "Turkey"),
        ]
        for raw, expected in non_eu_cases:
            canon, is_eu, mtype = act.resolve_country(raw)
            self.assertEqual(canon, expected, f"Failed for {raw!r}: got {(canon, is_eu, mtype)}")
            self.assertFalse(is_eu, f"Expected EU=False for {raw!r}")

    def test_country_resolution_rejects_nonsense_and_false_positives(self):
        for bad in [
            "pizza",
            "I would like to order a pizza",
            "pain",
            "plan",
            "I am hungry",
            "I would like to order a chili",
            "asdf",
            "blabla",
            "???",
            "Where can I buy a used bicycle?",
        ]:
            canon, is_eu, mtype = act.resolve_country(bad)
            self.assertIsNone(canon, f"Unexpected country match {canon} for {bad!r}")
            self.assertEqual(mtype, "none")

    def test_parse_citizenship_input(self):
        self.assertEqual(act.parse_citizenship_input("Polan")[:3], ("country", True, "Poland"))
        self.assertEqual(act.parse_citizenship_input("No, Polan")[:3], ("country", True, "Poland"))
        self.assertEqual(act.parse_citizenship_input("Morroco")[:3], ("country", False, "Morocco"))
        self.assertEqual(act.parse_citizenship_input("Yes")[:3], ("bool", True, None))
        self.assertEqual(act.parse_citizenship_input("No")[:3], ("bool", False, None))
        self.assertEqual(act.parse_citizenship_input("I would like to order a pizza")[:3], ("invalid", None, None))

    def test_parse_stay_duration_handles_numbers_and_typos(self):
        self.assertEqual(act.parse_stay_duration("5 mnths"), "more_than_4_months")
        self.assertEqual(act.parse_stay_duration("4 months"), "less_than_4_months")
        self.assertEqual(act.parse_stay_duration("3 months"), "less_than_4_months")
        self.assertEqual(act.parse_stay_duration("1 yr"), "more_than_4_months")
        self.assertEqual(act.parse_stay_duration("permanntly"), "more_than_4_months")
        self.assertEqual(act.parse_stay_duration("10 wks"), "less_than_4_months")
        self.assertIsNone(act.parse_stay_duration("I would like to order a pizza"))

    def test_permit_action_normalizes_misspelled_nationality_directly(self):
        disp = CollectingDispatcher()
        events = act.ActionEvaluatePermitRegistration().run(
            disp,
            Tracker({"eu_citizen": False, "nationality": "Polan", "stay_duration": "more_than_4_months"}),
            {},
        )
        updated = _slots_from_events(events)
        self.assertEqual(updated["nationality"], "Poland")
        self.assertTrue(updated["eu_citizen"])
        text = disp.messages[0]["text"]
        self.assertIn("As a citizen of Poland", text)
        self.assertIn("do not need a residence permit", text.lower())


class TestChitchatAndCannotHandleClassification(unittest.TestCase):
    def test_chitchat_handles_out_of_scope_with_scope_not_thanks(self):
        for msg in [
            "I would like to order a pizza",
            "Where can I buy a used bicycle?",
            "Tell me a joke",
            "What is the weather in Amsterdam?",
        ]:
            disp = CollectingDispatcher()
            act.ActionAnswerFreeText().run(disp, Tracker({}, latest_text=msg), {})
            reply = disp.messages[0]["text"]
            self.assertIn("can't help with that specific request", reply.lower(), msg)
            self.assertNotIn("thanks!", reply.lower(), msg)

    def test_chitchat_handles_why_clarification_gratitude_and_gibberish(self):
        disp_why = CollectingDispatcher()
        act.ActionAnswerFreeText().run(
            disp_why,
            Tracker({}, latest_text="Why do you need to know if I'm an EU citizen?"),
            {},
        )
        self.assertIn("residence permit", disp_why.messages[0]["text"].lower())
        self.assertFalse(disp_why.messages[0]["text"].endswith("?"))

        disp_thx = CollectingDispatcher()
        act.ActionAnswerFreeText().run(disp_thx, Tracker({}, latest_text="thank you!"), {})
        self.assertIn("you're welcome", disp_thx.messages[0]["text"].lower())

        disp_gib = CollectingDispatcher()
        events = act.ActionAnswerFreeText().run(
            disp_gib, Tracker({"rephrase_count": 0}, latest_text="asdf"), {}
        )
        self.assertIn("rephrase", disp_gib.messages[0]["text"].lower())
        self.assertEqual(_slots_from_events(events)["rephrase_count"], 1)

        disp_ref = CollectingDispatcher()
        events_ref = act.ActionAnswerFreeText().run(
            disp_ref, Tracker({"rephrase_count": 2}, latest_text="blabla"), {}
        )
        self.assertIn("having trouble understanding", disp_ref.messages[0]["text"].lower())
        self.assertEqual(_slots_from_events(events_ref)["rephrase_count"], 0)

    def test_cannot_handle_separates_off_topic_from_gibberish(self):
        action = act.ActionAnswerFreeText()
        for off_topic in [
            "I would like to order a pizza",
            "Yes I would like to order a pizza",
            "Where can I buy a used bicycle?",
        ]:
            disp = CollectingDispatcher()
            action.run(disp, Tracker({}, latest_text=off_topic), {})
            self.assertIn("can't help with that specific request", disp.messages[0]["text"].lower(), off_topic)
            self.assertTrue(act.is_clearly_off_topic(off_topic), off_topic)

        for gib in ["???", "asdf", "blabla", "zzz"]:
            disp = CollectingDispatcher()
            action.run(disp, Tracker({}, latest_text=gib), {})
            self.assertIn("rephrase", disp.messages[0]["text"].lower(), gib)

    def test_polite_would_like_in_scope_phrases_are_not_rejected(self):
        self.assertFalse(act.is_clearly_off_topic("Yes I would like a checklist"))
        self.assertFalse(act.is_clearly_off_topic("I would like to move to Nijmegen"))
        disp, _, valid = act.normalize_municipality("I would like to move to Nijmegen")
        self.assertTrue(valid)
        self.assertEqual(disp, "Nijmegen")
        canon, is_eu, _ = act.resolve_country("Could you tell me about Poland?")
        self.assertEqual(canon, "Poland")
        self.assertTrue(is_eu)

    def test_greet_capabilities_goodbye_guards_block_pizza(self):
        d_greet = CollectingDispatcher()
        act.ActionHandleGreet().run(d_greet, Tracker({}, latest_text="I would like to order a pizza"), {})
        self.assertIn("can't help with that specific request", d_greet.messages[0]["text"].lower())
        self.assertNotIn("hi! i'm settlenl", d_greet.messages[0]["text"].lower())

        d_bye = CollectingDispatcher()
        act.ActionHandleGoodbye().run(d_bye, Tracker({}, latest_text="Yes I would like to order a pizza"), {})
        self.assertIn("can't help with that specific request", d_bye.messages[0]["text"].lower())
        self.assertNotIn("goodbye", d_bye.messages[0]["text"].lower())

        d_caps = CollectingDispatcher()
        act.ActionHandleCapabilities().run(d_caps, Tracker({}, latest_text="I would like to order a pizza"), {})
        self.assertIn("can't help with that specific request", d_caps.messages[0]["text"].lower())

    def test_tax_whats_included_question_and_followup(self):
        q1 = "Wait I don't really get it so do I need to pay a separate waste collection and sewage tax on top of that?"
        self.assertEqual(act.infer_tax_question_type(q1), "whats_included")
        ans = act.build_tax_answer("municipal_taxes", "whats_included")
        self.assertIn("combined", ans.lower())
        self.assertIn("waterschapsbelasting", ans.lower())

        # A specific clarifying follow-up is answered directly
        q2 = "No I meant are those things included in the 'aanslag gemeentelijke belastingen' or not"
        events = act.ActionHandleTaxFollowup().run(
            CollectingDispatcher(),
            Tracker({"tax_type": "municipal_taxes", "tax_details_given": False, "tax_followup": "more_info"},
                    latest_text=q2),
            {},
        )
        updated = _slots_from_events(events)
        self.assertIn("combined", updated["tax_answer_text"].lower())
        self.assertIn("do not pay them separately", updated["tax_answer_text"].lower())

    def test_digid_move_from_abroad_gives_abroad_guidance_and_normalizes_reason(self):
        # Context extraction from opening message
        ev_ext = act.ActionExtractMoveContext().run(
            CollectingDispatcher(),
            Tracker(
                {},
                latest_text="Hello I am from India and I am going to move to the Netherlands and I have some issues with figuring out how DigiD works.",
            ),
            {},
        )
        ext_slots = _slots_from_events(ev_ext)
        self.assertEqual(ext_slots["origin_city"], "India")

        # Verbose reason normalized
        ev_reason = act.ActionValidateMoveReason().run(
            CollectingDispatcher(),
            Tracker({"move_reason": "I am gonna work at ASML, but I will live in Eindhoven"}),
            {},
        )
        self.assertEqual(_slots_from_events(ev_reason)["move_reason"], "work")

        # Abroad evaluation does NOT say "within the Netherlands"
        disp = CollectingDispatcher()
        ev_eval = act.ActionEvaluateDigidMove().run(
            disp,
            Tracker({"origin_city": "India", "destination_city": "Eindhoven", "move_reason": "work", "stay_duration": "more_than_4_months"}),
            {},
        )
        text = disp.messages[0]["text"].lower()
        self.assertNotIn("within the netherlands", text)
        self.assertIn("from abroad", text)
        self.assertIn("in-person", text)
        self.assertIn("digid.nl", text)
        self.assertTrue(_slots_from_events(ev_eval)["moving_from_abroad"])


class TestTaxQAAndNaturalResponses(unittest.TestCase):
    def test_what_is_waste_tax_does_not_say_no(self):
        answer = act.build_tax_answer("waste_tax", "what_is_it")
        self.assertFalse(answer.lower().startswith("no"))
        self.assertIn("waste tax", answer.lower())

    def test_same_for_everyone_answers_directly(self):
        answer = act.build_tax_answer("waste_tax", "same_for_everyone", municipality="Nijmegen")
        self.assertTrue(answer.startswith("No,"))
        self.assertIn("Nijmegen", answer)

    def test_other_tax_types_supported(self):
        for t_type, expected_word in [
            ("sewage_tax", "sewer"),
            ("property_tax", "ozb"),
            ("water_tax", "water"),
            ("remission_payment", "kwijtschelding"),
        ]:
            answer = act.build_tax_answer(t_type, "what_is_it")
            self.assertIn(expected_word, answer.lower())

    def test_tax_details_action_tracks_tax_details_given(self):
        disp = CollectingDispatcher()
        action = act.ActionHandleTaxFollowup()
        events = action.run(disp, Tracker({"tax_type": "waste_tax", "tax_details_given": False,
                                           "tax_followup": "more_info"}, latest_text="tell me more"), {})
        updated = _slots_from_events(events)
        self.assertTrue(updated["tax_details_given"])
        self.assertIn("1 january", updated["tax_answer_text"].lower())

        disp2 = CollectingDispatcher()
        events2 = action.run(
            disp2,
            Tracker({"tax_type": "waste_tax", "tax_details_given": True, "tax_followup": "more_info",
                     "last_municipality": "Nijmegen"}, latest_text="tell me more"),
            {},
        )
        updated2 = _slots_from_events(events2)
        self.assertIn("Nijmegen", updated2["tax_answer_text"])


class TestPermitRegistrationDigidAndHousing(unittest.TestCase):
    def test_permit_registration_four_branches(self):
        action = act.ActionEvaluatePermitRegistration()

        cases = [
            (True, "more_than_4_months", "do not need a residence permit", "brp"),
            (True, "less_than_4_months", "do not need a residence permit", "rni"),
            (False, "more_than_4_months", "residence permit", "brp"),
            (False, "less_than_4_months", "4 months or less", "rni"),
        ]
        for eu, dur, phrase1, phrase2 in cases:
            disp = CollectingDispatcher()
            action.run(disp, Tracker({"eu_citizen": eu, "stay_duration": dur}), {})
            txt = disp.messages[0]["text"].lower()
            self.assertIn(phrase1, txt)
            self.assertIn(phrase2, txt)

    def test_municipality_normalization_typos_and_strict_rejection(self):
        disp, info, valid = act.normalize_municipality("Huissen")
        self.assertTrue(valid)
        self.assertIn("Lingewaard", disp)
        self.assertIn("lingewaard.nl", info["housing_url"])

        for typo, expected_sub in [
            ("Nijmeegn", "Nijmegen"),
            ("Amsterdm", "Amsterdam"),
            ("Roterdam", "Rotterdam"),
            ("Utrech", "Utrecht"),
            ("Huisen", "Lingewaard"),
            ("Gronigen", "Groningen"),
            ("Maastricht", "Maastricht"),
            ("Wageningen", "Wageningen"),
            ("Den Bosch", "Hertogenbosch"),
            ("Zaandam", "Zaanstad"),
        ]:
            d, _, v = act.normalize_municipality(typo)
            self.assertTrue(v, f"Expected valid municipality for {typo!r}")
            self.assertIn(expected_sub, d, f"Unexpected display {d!r} for {typo!r}")

        for invalid in [
            "blabla",
            "Holland",
            "pizza",
            "I would like to order a pizza",
            "banana",
            "qwertyuiop",
            "random nonexistent city",
        ]:
            _, _, v = act.normalize_municipality(invalid)
            self.assertFalse(v, f"Expected invalid municipality for {invalid!r}")

    def test_housing_issue_advises_municipality_not_police(self):
        disp = CollectingDispatcher()
        action = act.ActionHandleHousingIssue()
        events = action.run(
            disp,
            Tracker({"housing_municipality": "Huissen", "housing_issue_type": "overcrowding and wage deductions"}),
            {},
        )
        updated = _slots_from_events(events)
        self.assertTrue(updated["answer_valid"])
        self.assertIn("Lingewaard", updated["housing_municipality"])
        self.assertEqual(updated["last_municipality"], updated["housing_municipality"])
        text = disp.messages[0]["text"].lower()
        self.assertIn("do not go to the police", text)
        self.assertIn("meldpunt goed verhuurderschap", text)
        self.assertIn("arbeidsinspectie", text)

    def test_digid_move_action(self):
        disp = CollectingDispatcher()
        action = act.ActionEvaluateDigidMove()
        events = action.run(
            disp,
            Tracker({"origin_city": "Delft", "destination_city": "Nijmegen", "stay_duration": "more_than_4_months"}),
            {},
        )
        updated = _slots_from_events(events)
        self.assertEqual(updated["last_municipality"], "Nijmegen")
        self.assertTrue(updated["answer_valid"])
        self.assertIn("nijmegen.nl", updated["municipality_website"])
        self.assertEqual(updated["municipality_phone"], "14 024")
        self.assertIn("digid", disp.messages[0]["text"].lower())
        self.assertIn("nijmegen.nl", disp.messages[0]["text"].lower())

        # Invalid destination city increments attempts and clears destination_city
        disp_bad = CollectingDispatcher()
        events_bad = action.run(
            disp_bad,
            Tracker({"destination_city": "Holland", "stay_duration": "more_than_4_months"}),
            {},
        )
        updated_bad = _slots_from_events(events_bad)
        self.assertFalse(updated_bad["answer_valid"])
        self.assertIsNone(updated_bad["destination_city"])
        self.assertEqual(updated_bad["attempts"], 1)

    def test_multi_term_lookup_and_unrecognised_logging(self):
        import tempfile

        action = act.ActionLookupTerm()
        events = action.run(
            CollectingDispatcher(),
            Tracker(
                {"term": "afvalstoffenheffing"},
                latest_text="What do afvalstoffenheffing and rioolheffing mean?",
            ),
            {},
        )
        updated = _slots_from_events(events)
        self.assertTrue(updated["term_known"])
        self.assertIn("afvalstoffenheffing", updated["term_explanation"].lower())
        self.assertIn("rioolheffing", updated["term_explanation"].lower())

        with tempfile.TemporaryDirectory() as tmpdir:
            log_file = Path(tmpdir) / "unrecognised.jsonl"
            act.log_unrecognised_term("xzyabc", "What is xzyabc?", log_path=log_file)
            lines = log_file.read_text(encoding="utf-8").strip().splitlines()
            self.assertEqual(len(lines), 1)
            row = json.loads(lines[0])
            self.assertEqual(row["term_slot"], "xzyabc")
            self.assertEqual(row["raw_message"], "What is xzyabc?")


class TestConfigConsistency(unittest.TestCase):
    def test_external_data_files_valid(self):
        glossary = json.loads((ROOT / "data" / "glossary.json").read_text(encoding="utf-8"))
        self.assertIsInstance(glossary, dict)

        countries = json.loads((ROOT / "data" / "countries.json").read_text(encoding="utf-8"))
        self.assertIsInstance(countries, dict)
        eu_count = sum(1 for v in countries.values() if v.get("eu_eea"))
        self.assertGreaterEqual(eu_count, 31)
        self.assertGreaterEqual(len(countries), 190)

        muni = json.loads((ROOT / "data" / "municipalities.json").read_text(encoding="utf-8"))
        self.assertIsInstance(muni, dict)
        self.assertGreaterEqual(len(muni.get("municipalities", [])), 300)

    def test_flows_references_exist_in_domain_and_actions(self):
        domain_text = (ROOT / "domain.yml").read_text(encoding="utf-8")
        flows_text = (ROOT / "data" / "flows.yml").read_text(encoding="utf-8")
        patterns_text = (ROOT / "data" / "patterns.yml").read_text(encoding="utf-8")
        combined_flows = flows_text + "\n" + patterns_text

        # Every concrete Action subclass in actions.py
        defined_action_names = set()
        for _, obj in inspect.getmembers(act, inspect.isclass):
            if issubclass(obj, Action) and obj is not Action:
                defined_action_names.add(obj().name())

        # Every custom action referenced in flows/patterns should exist in domain.yml and actions.py
        action_refs = set(re.findall(r"action:\s+(action_[a-z0-9_]+)", combined_flows))
        built_in = {"action_cancel_flow", "action_cancel_interrupted_flows", "action_correct_flow_slot"}
        registered_actions = set(re.findall(r"^\s*-\s+(action_[a-z0-9_]+)\s*$", domain_text, re.M))
        for ref in action_refs - built_in:
            self.assertIn(ref, registered_actions, f"Missing {ref} in domain.yml actions")
            self.assertIn(ref, defined_action_names, f"Missing {ref} class in actions/actions.py")

        for reg in registered_actions:
            self.assertIn(reg, defined_action_names, f"Registered action {reg} not found in actions.py")

        # Every utter_* referenced in flows/patterns should exist in domain.yml
        utter_refs = set(re.findall(r"(?:action|utter):\s+(utter_[a-z0-9_]+)", combined_flows))
        utter_built_in = {"utter_corrected_previous_input"}
        defined_utters = set(re.findall(r"^\s{2}(utter_[a-z0-9_]+):\s*$", domain_text, re.M))
        for ref in utter_refs - utter_built_in:
            self.assertIn(ref, defined_utters, f"Missing {ref} in domain.yml responses")

        # Every collect, set_slots, slots.<name>, and persisted_slots must be declared in domain.yml
        declared_slots = set(re.findall(r"^\s{2}([a-z0-9_]+):\s*$", domain_text.split("responses:")[0], re.M))
        collect_slots = set(re.findall(r"collect:\s+([a-z0-9_]+)", combined_flows))
        cond_slots = set(re.findall(r"slots\.([a-z0-9_]+)", combined_flows + "\n" + domain_text))
        set_slot_names = set(re.findall(r"^\s+-\s+([a-z0-9_]+):\s+", combined_flows, re.M))
        # Filter out flow step keywords like id/action/collect/noop/if/then/else/next/link/utter/set_slots
        step_keywords = {
            "id", "action", "collect", "noop", "if", "then", "else", "next",
            "link", "call", "utter", "set_slots", "ask_before_filling", "description",
        }
        set_slot_names -= step_keywords

        for slot in collect_slots | cond_slots | set_slot_names:
            self.assertIn(slot, declared_slots, f"Missing slot {slot} in domain.yml")

    def test_domain_contextual_buttons_valid_natural_language(self):
        import yaml

        domain = yaml.safe_load((ROOT / "domain.yml").read_text(encoding="utf-8"))
        responses = domain.get("responses", {})
        ask_responses = [k for k in responses if k.startswith("utter_ask_")]
        self.assertGreaterEqual(len(ask_responses), 10)
        for name in ask_responses:
            for variant in responses[name]:
                buttons = variant.get("buttons")
                self.assertTrue(buttons, f"{name} is missing contextual buttons")
                for btn in buttons:
                    title = (btn.get("title") or "").strip()
                    payload = (btn.get("payload") or "").strip()
                    self.assertTrue(title, f"Empty button title in {name}")
                    self.assertTrue(payload, f"Empty button payload in {name}")
                    self.assertFalse(
                        payload.startswith("/"),
                        f"CALM button payload must be natural language, not slash intent: {payload!r} in {name}",
                    )


class TestFeedbackFixesAndButtons(unittest.TestCase):
    def test_fuzzy_multiword_term_not_split_into_subwords(self):
        for typo_phrase in ("aanslag gemeentlike belastingen", "aanslag gemeentlijk belasting"):
            action = act.ActionLookupTerm()
            events = action.run(
                CollectingDispatcher(),
                Tracker({"term": typo_phrase}, latest_text=f"What does '{typo_phrase}' mean?"),
                {},
            )
            updated = _slots_from_events(events)
            self.assertTrue(updated.get("term_known"), typo_phrase)
            self.assertEqual(updated.get("last_term"), "aanslag gemeentelijke belastingen", typo_phrase)
            self.assertIn("municipal tax bill", (updated.get("term_explanation") or "").lower())

    def test_genuine_multi_term_query_still_explains_both(self):
        action = act.ActionLookupTerm()
        msg = "What do rioolheffing and afvalstoffenheffing mean?"
        events = action.run(
            CollectingDispatcher(),
            Tracker({"term": "rioolheffing and afvalstoffenheffing"}, latest_text=msg),
            {},
        )
        updated = _slots_from_events(events)
        self.assertTrue(updated.get("term_known"))
        expl = (updated.get("term_explanation") or "").lower()
        self.assertIn("rioolheffing", expl)
        self.assertIn("afvalstoffenheffing", expl)

    def test_hyphenated_duration_extraction(self):
        from actions.knowledge import extract_duration_from_text

        self.assertEqual(extract_duration_from_text("a 3-month research visit"), "less_than_4_months")
        self.assertEqual(extract_duration_from_text("a 6-month internship"), "more_than_4_months")
        self.assertEqual(extract_duration_from_text("2-year master program"), "more_than_4_months")

    def test_flask_process_rasa_response_extracts_suggestions(self):
        import app as flask_app

        rasa_msgs = [
            {"recipient_id": "u1", "text": "Got it—Italy is an EU/EEA country."},
            {
                "recipient_id": "u1",
                "text": "Are you planning to stay longer than 4 months?",
                "buttons": [
                    {"title": "Longer than 4 months", "payload": "Longer than 4 months"},
                    {"title": "4 months or less", "payload": "4 months or less"},
                ],
            },
        ]
        res = flask_app.process_rasa_response(rasa_msgs, {"session_id": "u1"})
        self.assertEqual(len(res["suggestions"]), 2)
        self.assertEqual(res["suggestions"][0]["title"], "Longer than 4 months")

        res_no_buttons = flask_app.process_rasa_response(
            [{"recipient_id": "u1", "text": "Hello!"}], {"session_id": "u1"}
        )
        self.assertEqual(res_no_buttons["suggestions"], [])


class TestAuditRegressions(unittest.TestCase):
    """Targeted regression tests for P0/P1 audit findings and real user-study feedback."""

    def test_woz_only_letter_never_instructs_payment(self):
        woz_letter = (
            "Gemeente Nijmegen\n"
            "WOZ-beschikking 2026\n"
            "WOZ-waarde per 1 januari 2025: EUR 313.000\n"
            "Bent u het niet eens met de WOZ-waarde? Dien dan binnen 6 weken bezwaar in."
        )
        steps = act.build_letter_action_steps(woz_letter).lower()
        self.assertNotIn("pay the amount", steps)
        self.assertIn("do not pay", steps)
        self.assertIn("bezwaar", steps)

        explained = (act.explain_letter(woz_letter) or "").lower()
        self.assertNotIn("pay before the **vervaldatum**", explained)
        self.assertIn("do not pay", explained)
        self.assertIn("your municipality (gemeente)", explained)

        # Combined bill with both WOZ valuation and payable tax never tells user to pay 313.000
        combined = (
            "Gemeente Nijmegen\n"
            "Aanslag gemeentelijke belastingen 2026\n"
            "WOZ-waarde: EUR 313.000\n"
            "Afvalstoffenheffing: EUR 312,00\n"
            "Vervaldatum: 31-03-2026"
        )
        combined_steps = act.build_letter_action_steps(combined)
        self.assertIn("EUR 312,00", combined_steps)
        self.assertNotIn("EUR 313.000", combined_steps)
        self.assertIn("verify the iban", combined_steps.lower())

    def test_aanmaning_steps_numbered_sequentially(self):
        letter = "Belastingdienst\nAanmaning huurtoeslag\nTerug te betalen: EUR 120,00"
        steps = act.build_letter_action_steps(letter)
        self.assertIn("\n1. ", steps)
        self.assertIn("\n2. ", steps)
        self.assertEqual(steps.count("\n1. "), 1)

    def test_eu_quick_reply_button_payloads_accepted(self):
        for payload, expected in [
            ("Yes, I am an EU/EEA citizen", True),
            ("No, I am not an EU/EEA citizen", False),
            ("Yes", True),
            ("No", False),
        ]:
            kind, is_eu, _, _ = act.parse_citizenship_input(payload)
            self.assertEqual(kind, "bool", f"Rejected payload {payload!r}")
            self.assertEqual(is_eu, expected)

    def test_duration_parsing_decimals_negations_units_and_words(self):
        self.assertEqual(act.parse_stay_duration("3.5 months"), "less_than_4_months")
        self.assertEqual(act.parse_stay_duration("3,5 months"), "less_than_4_months")
        self.assertEqual(act.parse_stay_duration("no more than 4 months"), "less_than_4_months")
        self.assertEqual(act.parse_stay_duration("not longer than 4 months"), "less_than_4_months")
        self.assertEqual(act.parse_stay_duration("six months"), "more_than_4_months")
        self.assertEqual(act.parse_stay_duration("actually six months"), "more_than_4_months")
        self.assertEqual(act.parse_stay_duration("half a year"), "more_than_4_months")
        self.assertIsNone(act.parse_stay_duration("more than 4 weeks"))
        self.assertIsNone(act.parse_stay_duration("less than 4 years"))

    def test_non_eu_100_days_mentions_90_day_permit_rule(self):
        disp = CollectingDispatcher()
        tracker = Tracker({"eu_citizen": False, "nationality": "Japan", "stay_duration": "less_than_4_months"}, latest_text="100 days")
        act.ActionEvaluatePermitRegistration().run(disp, tracker, {})
        text = disp.messages[0]["text"].lower()
        self.assertIn("90 days", text)
        self.assertIn("residence permit", text)
        self.assertIn("rni", text)

    def test_foreign_city_moves_from_abroad_and_no_doubled_phrase(self):
        for city in ("Paris", "London", "Berlin"):
            disp = CollectingDispatcher()
            ev = act.ActionEvaluateDigidMove().run(
                disp,
                Tracker({"origin_city": city, "destination_city": "Utrecht", "move_reason": "work", "stay_duration": "more_than_4_months"}),
                {},
            )
            text = disp.messages[0]["text"].lower()
            self.assertTrue(_slots_from_events(ev)["moving_from_abroad"], city)
            self.assertIn("from abroad", text)
            self.assertNotIn("within the netherlands", text)

        # No doubled "from abroad ... from abroad"
        disp_abroad = CollectingDispatcher()
        act.ActionEvaluateDigidMove().run(
            disp_abroad,
            Tracker({"origin_city": "abroad", "destination_city": "Nijmegen", "move_reason": "work", "stay_duration": "more_than_4_months"}),
            {},
        )
        self.assertEqual(disp_abroad.messages[0]["text"].lower().count("from abroad"), 1)

        # Invalid placeholder increments attempts instead of infinite loop
        ev_inv = act.ActionValidateOriginCity().run(
            CollectingDispatcher(),
            Tracker({"origin_city": "Netherlands", "attempts": 0}, latest_text="Netherlands"),
            {},
        )
        self.assertEqual(_slots_from_events(ev_inv).get("attempts"), 1)

    def test_safety_false_positives_and_priority(self):
        for safe_msg in ("I hit the wrong button", "I hit submit twice", "My rent increase hurts"):
            self.assertFalse(act.mentions_violence(safe_msg), safe_msg)

        self.assertTrue(act.mentions_violence("my landlord hit me and threatens me, what do I do"))
        combined = act.answer_free_text("My partner hits me and took my password")
        self.assertIsNotNone(combined)
        self.assertIn("112", str(combined))
        self.assertIn("never share", str(combined).lower())

    def test_tax_natural_openings_and_payment_branches(self):
        q_how_much = act.infer_tax_question_type("How much is waste tax?")
        ans_how_much = act.build_tax_answer("waste_tax", q_how_much)
        self.assertFalse(ans_how_much.startswith("No,"))

        q_cover = act.infer_tax_question_type("What does waste tax cover?")
        ans_cover = act.build_tax_answer("waste_tax", q_cover)
        self.assertFalse(ans_cover.startswith("Yes,"))

        ans_water_pay = act.build_tax_answer("water_tax", act.infer_tax_question_type("What is waterschapsbelasting and how do I pay?"))
        self.assertIn("kwijtschelding", ans_water_pay.lower())
        self.assertIn("automatische incasso", ans_water_pay.lower())

        ans_sewage_freq = act.build_tax_answer("sewage_tax", act.infer_tax_question_type("How often do I pay sewage tax?"))
        self.assertIn("once per year", ans_sewage_freq.lower())

    def test_user_study_terms_fuzzy_edges_2026_huurtoeslag_and_den_bosch(self):
        # Participant 2 terms: aanslag-nummer & voice STT "dicky day" -> DigiD
        k_num, _, m_num = act.lookup_term_match("aanslag-nummer")
        self.assertEqual(k_num, "aanslagnummer")
        self.assertEqual(m_num, "exact")

        k_digid, _, _ = act.lookup_term_match("dicky day")
        self.assertEqual(k_digid, "digid")

        # Fuzzy guards: "dig it" not DigiD, mixed exact+typo extracts both
        k_digit_phrase, _, m_digit_phrase = act.lookup_term_match("dig it")
        self.assertNotEqual((k_digit_phrase, m_digit_phrase), ("digid", "fuzzy"))
        self.assertEqual(set(act.find_terms_in_text("BRP and rioolhefing")), {"brp", "rioolheffing"})

        # 2026 huurtoeslag update
        self.assertNotIn("below the rent limit", act.GLOSSARY["huurtoeslag"]["explanation"].lower())
        self.assertIn("2026", act.TOESLAGEN_TEXT)

        # Den Bosch verified URL & non-detailed fallback to rijksoverheid directory
        disp_db, info_db, ok_db = act.normalize_municipality("Den Bosch")
        self.assertTrue(ok_db)
        self.assertEqual(info_db["website"], "https://www.s-hertogenbosch.nl")
        _, info_ede, ok_ede = act.normalize_municipality("Ede")
        self.assertTrue(ok_ede)
        self.assertIn("rijksoverheid.nl", info_ede["website"])

    def test_j01_l14_lj05_deterministic_fixes(self):
        # J01: "no im from turkey" inside check_permit_and_registration keeps flow & saves Turkey
        tracker_j01 = Tracker({"nationality": "Germany"}, latest_text="no im from turkey")
        tracker_j01.stack = [
            {"type": "flow", "flow_id": "check_permit_and_registration"},
            {"type": "pattern_cancel_flow", "canceled_name": "check_permit_and_registration"},
        ]
        disp_j01 = CollectingDispatcher()
        ev_j01 = act.ActionCheckCancel().run(disp_j01, tracker_j01, {})
        slots_j01 = _slots_from_events(ev_j01)
        self.assertEqual(slots_j01.get("cancel_mode"), "keep")
        self.assertEqual(slots_j01.get("nationality"), "Turkey")

        # LJ05: tax_flow_redirect handles objection questions
        redir = act.tax_flow_redirect("that seems too high, can I object?")
        self.assertIsNotNone(redir)
        self.assertIn("bezwaar", redir.lower())

        # L14: ActionCheckCancel returns letter steps on follow-up when letter is stored
        tracker_l14 = Tracker(
            {"uploaded_letter_text": "Gemeente Nijmegen\nAfvalstoffenheffing EUR 312,00\nVervaldatum 31-03-2026"},
            latest_text="can you go into more detail about which actions I must take based on the letter",
        )
        disp_l14 = CollectingDispatcher()
        ev_l14 = act.ActionCheckCancel().run(disp_l14, tracker_l14, {})
        slots_l14 = _slots_from_events(ev_l14)
        self.assertEqual(slots_l14.get("cancel_mode"), "cancel")
        self.assertIn("312,00", slots_l14.get("cancel_followup_text", ""))

    def test_flask_vision_and_long_letter_sync_slots(self):
        from unittest.mock import patch
        import io
        import app as flask_app

        client = flask_app.app.test_client()
        # Vision LLM Path 1 syncs extracted_text to Rasa
        fake_analysis = {
            "mode": "vision_llm",
            "provider": "gemini",
            "label": "Gemini Vision",
            "extracted_text": "Gemeente Nijmegen\nAfvalstoffenheffing EUR 312,00",
            "direct_answer": "This is your waste tax bill.",
            "rasa_message": None,
            "image_size": [400, 300],
        }
        with patch("app.analyze_screenshot", return_value=fake_analysis), patch(
            "app._sync_letter_slot_to_rasa"
        ) as mock_sync:
            resp = client.post(
                "/api/send_multimodal",
                data={"image": (io.BytesIO(b"fake"), "letter.png"), "sender_id": "vis-1", "message": "explain"},
                content_type="multipart/form-data",
            )
            self.assertEqual(resp.status_code, 200)
            mock_sync.assert_called_once()

        # Long pasted letter (>380 chars) syncs full text and condenses message instead of tail-truncating
        long_letter = (
            "Gemeente Nijmegen\nAanslag gemeentelijke belastingen 2026\n"
            "Afvalstoffenheffing: EUR 312,00\nRioolheffing: EUR 145,00\nVervaldatum: 31-03-2026\n"
            + ("Dit is algemene toelichting over uw gemeentelijke belastingaanslag. " * 8)
        )
        with patch("app._sync_letter_slot_to_rasa") as mock_sync2, patch(
            "app._post_to_rasa", return_value=[{"text": "Explained"}]
        ) as mock_post:
            resp2 = client.post("/api/send_message", json={"sender_id": "ltr-1", "message": long_letter})
            self.assertEqual(resp2.status_code, 200)
            self.assertGreaterEqual(mock_sync2.call_count, 1)
            sent_msg = mock_post.call_args[0][1]
            self.assertLessEqual(len(sent_msg), flask_app.MAX_RASA_MESSAGE_CHARS)
            self.assertIn("Nijmegen", sent_msg)


if __name__ == "__main__":
    unittest.main()
