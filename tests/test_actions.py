"""Unit tests for SettleNL custom actions, glossary matching, and config integrity."""

from __future__ import annotations

import json
import re
import sys
import types
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


def _install_rasa_sdk_stub() -> None:
    """Install a lightweight rasa_sdk stub if rasa_sdk is not installed."""
    if "rasa_sdk" in sys.modules:
        return

    rasa_sdk = types.ModuleType("rasa_sdk")
    events_mod = types.ModuleType("rasa_sdk.events")
    executor_mod = types.ModuleType("rasa_sdk.executor")

    class Action:
        def name(self) -> str:
            raise NotImplementedError

    class Tracker:
        def __init__(self, slots=None, latest_text=""):
            self.slots = slots or {}
            self.latest_message = {"text": latest_text}

        def get_slot(self, key):
            return self.slots.get(key)

    class CollectingDispatcher:
        def __init__(self):
            self.messages = []

        def utter_message(self, text=None, **kwargs):
            self.messages.append({"text": text, **kwargs})

    def SlotSet(key, value=None):  # noqa: N802
        return {"event": "slot", "name": key, "value": value}

    rasa_sdk.Action = Action
    rasa_sdk.Tracker = Tracker
    events_mod.SlotSet = SlotSet
    executor_mod.CollectingDispatcher = CollectingDispatcher

    sys.modules["rasa_sdk"] = rasa_sdk
    sys.modules["rasa_sdk.events"] = events_mod
    sys.modules["rasa_sdk.executor"] = executor_mod


_install_rasa_sdk_stub()

from actions import actions as act  # noqa: E402
from rasa_sdk import Tracker  # noqa: E402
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

        # Rejection increments term_attempts
        events_rej = action.run(
            CollectingDispatcher(),
            Tracker({"suggested_term": "afvalpas", "confirm_suggestion": False, "term_attempts": 1}),
            {},
        )
        updated_rej = _slots_from_events(events_rej)
        self.assertFalse(updated_rej["term_known"])
        self.assertEqual(updated_rej["term_attempts"], 2)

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
        action = act.ActionGiveTaxDetails()
        events = action.run(disp, Tracker({"tax_type": "waste_tax", "tax_details_given": False}), {})
        updated = _slots_from_events(events)
        self.assertTrue(updated["tax_details_given"])
        self.assertIn("1 january", updated["tax_answer_text"].lower())

        disp2 = CollectingDispatcher()
        events2 = action.run(disp2, Tracker({"tax_type": "waste_tax", "tax_details_given": True, "municipality": "Nijmegen"}), {})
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

    def test_municipality_normalization_and_validation(self):
        disp, info, valid = act.normalize_municipality("Huissen")
        self.assertTrue(valid)
        self.assertIn("Lingewaard", disp)
        self.assertIn("lingewaard.nl", info["housing_url"])

        disp2, _, valid2 = act.normalize_municipality("Nijmeegn")
        self.assertTrue(valid2)
        self.assertEqual(disp2, "Nijmegen")

        _, _, valid3 = act.normalize_municipality("blabla")
        self.assertFalse(valid3)

    def test_housing_issue_advises_municipality_not_police(self):
        disp = CollectingDispatcher()
        action = act.ActionHandleHousingIssue()
        events = action.run(
            disp,
            Tracker({"municipality": "Huissen", "housing_issue_type": "overcrowding and wage deductions"}),
            {},
        )
        updated = _slots_from_events(events)
        self.assertTrue(updated["municipality_valid"])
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
        self.assertEqual(updated["municipality"], "Nijmegen")
        self.assertTrue(updated["municipality_valid"])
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
        self.assertFalse(updated_bad["municipality_valid"])
        self.assertIsNone(updated_bad["destination_city"])
        self.assertEqual(updated_bad["municipality_attempts"], 1)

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
    def test_glossary_json_valid(self):
        data = json.loads((ROOT / "data" / "glossary.json").read_text(encoding="utf-8"))
        self.assertIsInstance(data, dict)

    def test_flows_references_exist_in_domain_and_actions(self):
        domain_text = (ROOT / "domain.yml").read_text(encoding="utf-8")
        flows_text = (ROOT / "data" / "flows.yml").read_text(encoding="utf-8")
        patterns_text = (ROOT / "data" / "patterns.yml").read_text(encoding="utf-8")
        combined_flows = flows_text + "\n" + patterns_text

        # Every custom action referenced in flows/patterns should exist in domain.yml and actions.py
        action_refs = set(re.findall(r"action:\s+(action_[a-z0-9_]+)", combined_flows))
        built_in = {"action_cancel_flow"}
        registered_actions = set(re.findall(r"^\s*-\s+(action_[a-z0-9_]+)\s*$", domain_text, re.M))
        for ref in action_refs - built_in:
            self.assertIn(ref, registered_actions, f"Missing {ref} in domain.yml actions")

        # Every utter_* referenced in flows/patterns should exist in domain.yml
        utter_refs = set(re.findall(r"(?:action|utter):\s+(utter_[a-z0-9_]+)", combined_flows))
        utter_built_in = {"utter_flow_cancelled_rasa"}
        defined_utters = set(re.findall(r"^\s{2}(utter_[a-z0-9_]+):\s*$", domain_text, re.M))
        for ref in utter_refs - utter_built_in:
            self.assertIn(ref, defined_utters, f"Missing {ref} in domain.yml responses")

        # Every collect slot must be declared in domain.yml slots
        collect_slots = set(re.findall(r"collect:\s+([a-z0-9_]+)", combined_flows))
        declared_slots = set(re.findall(r"^\s{2}([a-z0-9_]+):\s*$", domain_text.split("responses:")[0], re.M))
        for slot in collect_slots:
            self.assertIn(slot, declared_slots, f"Missing slot {slot} in domain.yml")


if __name__ == "__main__":
    unittest.main()
