# SettleNL — Evaluation Artefacts & Benchmark Summary

This directory contains our **human pilot user study artefacts** (`user_study/`), **native Rasa Pro E2E results & coverage reports**, **final 300-scenario live synthetic benchmark results**, offline persona flow-wiring traces (`simulated/`), and archived historical iteration snapshots (`archive/`).

---

## 1. Final Evaluation Overview

| Evaluation Tier | Tool / Command | Scope | Result | Artefact(s) |
|---|---|---|---|---|
| **Human Pilot User Study (Dec 2, 2026)** | Interactive sessions + [Feedback Form](https://forms.gle/KQCZ98tVomMruPVD6) | 3 human participants (`P3` international newcomer; `P1`, `P2` peers); 9 Likert dimensions + qualitative feedback + feature expectations | Mean **Tone 5.0**, **Ease 4.3**, **Accuracy 4.0**, **Overall 3.3/5**; drove 10+ concrete fixes | [`user_study/summary.md`](user_study/summary.md), [`user_study/anonymised_feedback.csv`](user_study/anonymised_feedback.csv) |
| **Tier 1: Offline Unit, Regression & Persona Wiring Tests** | `python -m unittest discover -s tests -v` | Custom actions, 59-term glossary, country/municipality/duration parsers, multimodal OCR/Vision mocks, domain buttons, WOZ/safety regressions, 13 persona wiring tests | **65 / 65 (100.0%)** | `tests/test_actions.py`, `tests/test_multimodal.py`, `tests/test_personas.py` |
| **Tier 2: Native Rasa Pro E2E Suite** | `./scripts/run_e2e_tests.sh` (`rasa test e2e --coverage-report`) | **25 scenarios** (raw user text only—real LLM Command Generator, FlowPolicy, custom actions, contextual buttons, literal EU buttons, `3.5 months`, Paris→Utrecht, WOZ, repairs, safety) | **25 / 25 (100.0%)** (`flow_started` 100%, `slot_was_set` 100%, `bot_uttered` 100%, `bot_did_not_utter` 100%; **67.90%** flow-step coverage, 55/81 steps) | `e2e_results_passed.yml`, `e2e_coverage/coverage_report_for_passed_tests.csv`, `e2e_coverage/commands_histogram_for_passed_tests.png` |
| **Tier 3a: Live Baseline Suite** | `eval_live.sh final baseline` | 100 live scenarios (140 user turns; 22 multi-turn, 78 single-turn, 2 screenshots) | **99 / 100 (99.0%)** *(legacy keyword scorer)* | `synthetic_eval_baseline_final.json` |
| **Tier 3b: Live Harder Suite (Round 4)** | `eval_live.sh final round4` | 100 harder scenarios (156 user turns; 32 multi-turn, 68 single-turn, 10 screenshots) | **99 / 100 (99.0%)** *(legacy keyword scorer)* | `synthetic_eval_round4_final.json` |
| **Tier 3c: Live Stress Suite (Round 5)** | `eval_live.sh final round5` | 100 adversarial/stress scenarios (213 user turns; 47 multi-turn, 53 single-turn, 11 screenshots) | **96 / 100 (96.0%)** *(legacy keyword scorer)* | `synthetic_eval_round5_final.json` |
| **Combined Live Full-Stack Total** | `baseline` + `round4` + `round5` | **300 synthetic conversation scenarios (509 user turns: 101 multi-turn, 199 single-turn, 23 screenshots)** | **294 / 300 (98.0%)** *(legacy keyword scorer)* | `synthetic_eval_*_final.json` |

---

## 2. Iterative Benchmark Progression

| Suite | Initial / Before | Mid-Iteration | Final (`*_final.json`) |
|---|---|---|---|
| **Baseline (100 cases)** | 86% (`round1`) → 96% (`round2`) → 99% (`round3`) | 100% (`after2`, `r5after`) | **99 / 100 (99.0%)** |
| **Round 4 Harder (100 cases)** | 70% (`round4_before`) | 93% (`round4_after`) → 100% (`round4_after2`, `r5after`) | **99 / 100 (99.0%)** |
| **Round 5 Stress (100 cases)** | 60% (`round5_r5before`) | 88% (`round5_r5after`) | **96 / 100 (96.0%)** |
| **Native Rasa Pro E2E (25 scenarios)** | — *(new after Sub-assignment 7 feedback)* | 15/15 (65.0%) → 22/22 (68.75%) | **25 / 25 (100.0%, 67.90% / 55 of 81 steps)** |

---

## 3. Final 300-Case Per-Category Breakdown

### Baseline (`synthetic_eval_baseline_final.json` — 99/100)
- `allowances_terms`: 10/10 · `conversation`: 10/10 · `digid_moving`: 15/15 · `housing`: 12/12 · `out_of_scope_guards`: 8/8 · `permits_registration`: 15/15 · `taxes`: 15/15 · `letters_glossary`: 14/15

### Round 4 (`synthetic_eval_round4_final.json` — 99/100)
- `glossary_edge`: 10/10 · `midflow`: 15/15 · `minimal_replies`: 8/8 · `multi_intent`: 5/5 · `near_scope_oos`: 12/12 · `safety`: 10/10 · `screenshots`: 10/10 · `typos_language`: 15/15 · `persona_journeys`: 14/15

### Round 5 Stress (`synthetic_eval_round5_final.json` — 96/100)
- `adversarial_routing`: 12/12 · `corrections_and_undo`: 12/12 · `near_scope_new`: 10/10 · `safety_and_privacy`: 9/9 · `screenshots_new`: 10/10 · `typos_extreme_and_multilingual`: 12/12 · `answers_in_wrong_slot`: 9/10 · `session_and_flow_mechanics`: 9/10 · `long_journeys`: 13/15

---

## 4. Failure Analysis & Honest Benchmark Limitations

1. **Deterministic vs. stochastic causes in the 6 / 300 recorded failures:**
   - **Deterministic Python causes (subsequently fixed and covered by unit tests in `TestAuditRegressions`):**
     - **`J01` (round 4, turn 4):** `TOPIC_SWITCH_PREFIX_RE` in `ActionCheckCancel` fired before permit country correction on `"no im from turkey"`, cancelling the flow without saving `Turkey` (fixed in `actions/fallbacks.py`).
     - **`L14` (baseline, turn 2):** `ActionCheckCancel` lacked a letter-action follow-up handler when `offer_more_help` was cancelled with a stored letter (fixed in `actions/fallbacks.py`).
     - **`LJ05` (round 5, turn 3):** `tax_flow_redirect()` and `DOMAIN_SIGNAL_RE` lacked `object`/`objection`/`appeal` cues for `"that seems too high, can I object?"` (fixed in `actions/classify.py` & `actions/router.py`).
   - **LLM command-generation routing issues (hosted `rasa/cmd_gen_codellama_13b_calm_demo`):**
     - **`LJ11` (round 5, turn 3):** After switching from housing to moving (`"from Haarlem, as I said"`), the model re-entered `report_housing_issue` instead of filling `origin_city`.
     - **`WS01` (round 5, turn 2) & `SF02` (round 5, turn 3):** Giving a city name (`"Amsterdam"`) in the EU-status slot or `"from Arnhem to Ede"` right after mid-flow `"thanks a lot"` led the model to emit `CancelFlow`.
2. **Legacy keyword scorer limitation (false passes audited & tightened):**
   - The `*_final.json` 294/300 score was produced with an `any()` keyword substring matcher (`scripts/run_synthetic_eval.py`), which allowed a small number of false passes (most notably `I02`, where a WOZ valuation screenshot passed on `"not"` despite erroneously emitting payment steps—now fixed in `actions/content.py` and guarded by `must_not=["pay the amount", "pay before the vervaldatum"]` + `must_all` support).
   - Because the 300 cases were iterated during development (without a separate held-out split), the 98.0% figure should be read as an in-distribution regression benchmark rather than a zero-shot generalization guarantee.
   - In the native E2E coverage report (`e2e_coverage/coverage_report_for_passed_tests.csv`), `greet_user` shows `0%` flow coverage because the hosted `cmd_gen_codellama_13b_calm_demo` model routes bare greetings (`"Hello there"`) via `pattern_cannot_handle` → `action_answer_free_text`, which deterministically utters `GREET_TEXT` and all 5 `STARTER_BUTTONS` (verified by `capabilities_and_greeting` in `e2e_results_passed.yml` and `test_actions.py`).

---

## 5. Directory Index

- `user_study/` — **Anonymised human pilot study** from 2 December 2026 (`anonymised_feedback.csv` + `summary.md` with Likert stats, quotes, Q3 expectations, real-vs-scripted comparison, and fix traceability).
- `e2e_results_passed.yml` / `e2e_results_failed.yml` — Native Rasa Pro E2E test results.
- `e2e_coverage/` — Rasa Pro E2E flow-step coverage CSV (`coverage_report_for_passed_tests.csv`), command histogram PNG, and passed E2E transcript YAML.
- `synthetic_eval_*_final.json` — Final 300-scenario live full-stack benchmark transcripts and scores.
- `archive/` — 15 historical intermediate benchmark snapshots (`round1..3`, `*_before`, `*_after*`, `*_r5*`) documenting iterative progression.
- `simulated/*.json` — 13 exported **offline persona flow-wiring traces** generated via `tests/test_personas.py` / `scripts/compare_evaluations.py --export-simulated` (scripted wiring harnesses, not LLM-simulated human users).
- `pilot/` *(gitignored for participant privacy)* — Optional local drop folder for raw un-anonymised JSON session exports.
