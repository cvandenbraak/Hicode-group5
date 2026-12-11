# SettleNL — Evaluation Artefacts & Benchmark Summary

This directory contains all automated evaluation results, coverage reports, and simulated conversation transcripts used to develop and validate SettleNL.

---

## 1. Final Evaluation Overview

| Evaluation Tier | Tool / Command | Scope | Final Result | Artefact(s) |
|---|---|---|---|---|
| **Tier 1: Offline Unit & Persona Tests** | `python -m unittest discover -s tests -v` | Custom actions, 58-term glossary, country/municipality parsers, multimodal OCR/Vision mocks, domain button schema, 13 persona flows | **52 / 52 (100.0%)** | `tests/test_actions.py`, `tests/test_multimodal.py`, `tests/test_personas.py` |
| **Tier 2: Native Rasa Pro E2E Suite** | `./scripts/run_e2e_tests.sh` (`rasa test e2e --coverage-report`) | 22 multi-turn scenarios (raw user text only—real LLM Command Generator, FlowPolicy, custom actions, contextual buttons, repairs, safety) | **22 / 22 (100.0%)** (`flow_started` 100%, `slot_was_set` 100%, `bot_uttered` 100%, `bot_did_not_utter` 100%; **68.75%** flow-step coverage) | `e2e_results_passed.yml`, `e2e_coverage/coverage_report_for_passed_tests.csv`, `e2e_coverage/commands_histogram_for_passed_tests.png` |
| **Tier 3a: Live Baseline Suite** | `eval_live.sh final baseline` | 100 live multi-turn cases across all 5 features + screenshots + OOS | **99 / 100 (99.0%)** | `synthetic_eval_baseline_final.json` |
| **Tier 3b: Live Harder Suite (Round 4)** | `eval_live.sh final round4` | 100 harder persona journeys, typos, near-scope, mid-flow interruptions, safety, screenshots | **99 / 100 (99.0%)** | `synthetic_eval_round4_final.json` |
| **Tier 3c: Live Stress Suite (Round 5)** | `eval_live.sh final round5` | 100 adversarial routing, long multi-topic journeys, post-answer corrections, extreme typos/multilingual, crisis safety, screenshots | **96 / 100 (96.0%)** | `synthetic_eval_round5_final.json` |
| **Combined Live Full-Stack Total** | `baseline` + `round4` + `round5` | **300 live multi-turn cases** (Flask + Rasa CALM + OCR) | **294 / 300 (98.0%)** | `synthetic_eval_*_final.json` |

---

## 2. Iterative Benchmark Progression

| Suite | Initial / Before | Mid-Iteration | Final (`*_final.json`) |
|---|---|---|---|
| **Baseline (100 cases)** | 86% (`round1`) → 96% (`round2`) → 99% (`round3`) | 100% (`after2`, `r5after`) | **99 / 100 (99.0%)** |
| **Round 4 Harder (100 cases)** | 70% (`round4_before`) | 93% (`round4_after`) → 100% (`round4_after2`, `r5after`) | **99 / 100 (99.0%)** |
| **Round 5 Stress (100 cases)** | 60% (`round5_r5before`) | 88% (`round5_r5after`) | **96 / 100 (96.0%)** |
| **Native Rasa Pro E2E (22 cases)** | — *(new after Sub-assignment 7 feedback)* | 15/15 (65.0% coverage) | **22 / 22 (100.0%, 68.75% coverage)** |

---

## 3. Final 300-Case Per-Category Breakdown

### Baseline (`synthetic_eval_baseline_final.json` — 99/100)
- `allowances_terms`: 10/10 · `conversation`: 10/10 · `digid_moving`: 15/15 · `housing`: 12/12 · `out_of_scope_guards`: 8/8 · `permits_registration`: 15/15 · `taxes`: 15/15 · `letters_glossary`: 14/15

### Round 4 (`synthetic_eval_round4_final.json` — 99/100)
- `glossary_edge`: 10/10 · `midflow`: 15/15 · `minimal_replies`: 8/8 · `multi_intent`: 5/5 · `near_scope_oos`: 12/12 · `safety`: 10/10 · `screenshots`: 10/10 · `typos_language`: 15/15 · `persona_journeys`: 14/15

### Round 5 Stress (`synthetic_eval_round5_final.json` — 96/100)
- `adversarial_routing`: 12/12 · `corrections_and_undo`: 12/12 · `near_scope_new`: 10/10 · `safety_and_privacy`: 9/9 · `screenshots_new`: 10/10 · `typos_extreme_and_multilingual`: 12/12 · `answers_in_wrong_slot`: 9/10 · `session_and_flow_mechanics`: 9/10 · `long_journeys`: 13/15

---

## 4. Remaining Failures & Honest Limitations (6 / 300 Cases)

All 6 remaining failures across the 300-case live benchmark stem from occasional stochastic command-generation choices by the hosted `rasa/cmd_gen_codellama_13b_calm_demo` model rather than deterministic logic errors:
1. **`L14` (baseline, turn 2):** After a screenshot tax-bill explanation, `"can you go into more detail about which actions I must take based on the letter"` was interpreted by the LLM as `CancelFlow(offer_more_help)` (yielding goodbye) instead of `explain_letter_actions`.
2. **`J01` (round 4, turn 4):** In a 5-turn permit journey, `"forever"` (stay duration) caused the LLM to restart `check_permit_and_registration` instead of filling `stay_duration`.
3. **`LJ05` (round 5, turn 3):** Mid-journey `"that seems too high, can I object?"` after a single-term explanation fell through to scope text instead of triggering the *bezwaar* (objection) guidance.
4. **`LJ11` (round 5, turn 3):** After switching from housing to moving (`"from Haarlem, as I said"`), the LLM re-entered `report_housing_issue` instead of filling `origin_city`.
5. **`WS01` (round 5, turn 2) & `SF02` (round 5, turn 3):** Giving a city name (`"Amsterdam"`) in the EU-status slot or `"from Arnhem to Ede"` right after mid-flow `"thanks a lot"` caused the LLM to emit `CancelFlow`, closing the flow with `"No problem—I've stopped that for now"` instead of keeping the active slot open.

---

## 5. Directory Index

- `e2e_results_passed.yml` / `e2e_results_failed.yml` — Native Rasa Pro E2E test results (22 passed, 0 failed).
- `e2e_coverage/` — Rasa Pro E2E flow-step coverage CSV (`coverage_report_for_passed_tests.csv`), command histogram PNG (`commands_histogram_for_passed_tests.png`), and passed E2E transcript YAML (`passed.yml`).
- `synthetic_eval_*_final.json` — Final 300-case live full-stack benchmark transcripts and scores.
- `synthetic_eval_round1..3.json`, `*_before.json`, `*_after*.json`, `*_r5*.json` — Historical iteration snapshots documenting progress across rounds.
- `simulated/*.json` — 13 exported offline persona transcripts generated via `python scripts/compare_evaluations.py --export-simulated`.
- `pilot/` *(gitignored for participant privacy)* — Local drop folder for exported JSON transcripts from human pilot user study sessions, compared against `simulated/` via `python scripts/compare_evaluations.py`.
