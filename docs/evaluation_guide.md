# SettleNL Pilot User Study & Evaluation Guide

This guide updates the Sub-assignment 6 evaluation plan to incorporate instructor feedback before the **December 2 pilot user study** and the **final evaluation**.

---

## 1. Participant Selection (Non-Dutch Speakers vs. Fellow Students)

- **Preference for non-Dutch-speaking participants**: Recruit non-Dutch-speaking participants whenever possible (e.g., international students or newcomers). Dutch speakers already understand terms like *afvalstoffenheffing*, *aanslag gemeentelijke belastingen*, or *kwijtschelding*, so they cannot genuinely experience the comprehension barrier or the **perceived vs. actual understanding** gap.
- **If fellow Dutch-speaking students must be used in class**: Treat their sessions strictly as *usability & flow-navigation checks* (can they find features, recover from errors, paste text?), and explicitly note in the report that language-comprehension findings require non-Dutch speakers.

---

## 2. Why Qualitative Methods Fit This Evaluation

- SettleNL is in an iterative design stage where the key risks are **misunderstood explanations**, **unnatural transitions**, and **false confidence** (*perceived vs. actual understanding*).
- Quantitative metrics alone (e.g., a single SUS score on a small pilot `N`) tell us *whether* users struggled, not *which phrasing, missing term, or broken transition* caused the breakdown.
- Combining **think-aloud observation + post-task interviews + transcript inspection** lets us identify exact repair loops, confusing Dutch terms, and unmet user expectations, while lightweight counts (task completion, turns to complete, retry/referral counts) still ground our comparisons across versions.

---

## 3. Updated December 2 Pilot Protocol

### Before each session
1. Start the local app (`./run.sh` → `http://localhost:3000`) and confirm the header badge shows **Rasa online**.
2. Click **Clear chat** (`broom` icon) so each participant starts with a fresh `session_id` and welcome screen.

### Tasks (short open scenarios, no scripts)
- **Task A (Letters & Taxes — core scenario)**: *"You received a letter mentioning `aanslag gemeentelijke belastingen` and do not understand it. Use SettleNL to find out what it means and whether everyone pays the same."*
- **Task B (Secondary feature / cross-feature transition)**: Give one of the expanded SettleNL scenarios (e.g., moving to the Netherlands and checking permit/BRP registration, checking DigiD requirements for reporting a move, or reporting an employer-housing issue).

### Post-task interview questions (updated per feedback)
1. **Usability & clarity**: *"Which parts of the chatbot's answers were clear, and was anything confusing or unnatural?"*
2. **Actual understanding check** (to test *perceived vs. actual understanding*): *"In your own words, what does the letter/tax mean and what would you do next?"*
3. **Expectations & future scope** *(new)*: *"What else would you expect or want a chatbot like SettleNL to help you with after receiving an official letter or moving to the Netherlands?"*

### After each session
- Click the **Download / Export Transcript** icon in the top-right header and save the JSON file into `evaluations/pilot/<participant_id>.json` (note: `evaluations/pilot/` should remain local / anonymized if real participant data is stored).

---

## 4. Mitigating Simulated-User Bias (Comparing Simulated vs. Real Users)

To mitigate the risk that LLM-simulated users are overly polite, unrealistically structured, or biased:

1. **Export simulated transcripts**:
   ```bash
   python scripts/compare_evaluations.py --export-simulated
   ```
2. **Inspect realism manually**: Check generated simulated dialogues for:
   - Unrealistic full sentences vs. real users' fragmented queries / keywords / typos (covered by our low-English ESL persona in `tests/test_personas.py`).
   - Overly cooperative answers to slot-filling questions (e.g., real users answering `"Does everyone pay the same?"` immediately instead of answering `"Is there anything else?"` with `"Yes"`).
3. **Compare simulated vs. real pilot transcripts**:
   ```bash
   python scripts/compare_evaluations.py
   ```
   Document in your final report:
   - **Overlap**: Issues seen in *both* simulated and human sessions (e.g., double-questions, unclear referrals, missing terms).
   - **Real-user-only insights**: Unexpected phrasings, out-of-scope feature requests, hesitation, or false comprehension revealed only by human think-aloud.
   - **Simulated-only insights**: Edge-case stress tests (e.g., 3× gibberish referrals, DigiD credential safety refusal, all 4 permit/registration branches) that short class sessions did not hit—and critically evaluate whether each simulated-only insight reflects a plausible real-world risk.

---

## 5. Three-Tier Evaluation Architecture (Addressing Sub-assignment 7 Feedback)

To address the limitation of evaluating only with the offline simulator (where `start_flow` and `set_slots` are pre-specified), SettleNL now uses three complementary testing tiers:

1. **Fast offline unit & flow-wiring tests** (`python -m unittest discover -s tests -v`):
   - `tests/test_actions.py`, `tests/test_multimodal.py`, and `tests/test_personas.py` (`tests/calm_simulator.py`) run offline in seconds with zero LLM latency. They verify custom action logic, fuzzy/typo matching, slot persistence, multimodal OCR/Vision fallbacks, and flow-graph wiring.
2. **Native Rasa Pro E2E tests with coverage reporting** (`./scripts/run_e2e_tests.sh` → `rasa test e2e --endpoints endpoints.yml --coverage-report tests/e2e_test_cases.yml`):
   - Sends **raw user utterances only** (no pre-specified flows or slots) through the trained CALM model (`SingleStepLLMCommandGenerator` + `FlowPolicy` + in-process custom actions).
   - Asserts `flow_started`, `slot_was_set`, `bot_uttered` (including `utter_name`, `text_matches`, and contextual `buttons`), and `bot_did_not_utter` safety checks, and outputs a Rasa flow/command coverage report under `evaluations/e2e_coverage/`.
3. **Live full-stack synthetic/stress evals & pilot comparison** (`./scripts/eval_live.sh`, `python scripts/compare_evaluations.py`):
   - Exercises the full Flask + Rasa stack (including screenshot uploads via `/api/send_multimodal`) across 100-case baseline, round-4, and round-5 suites, and compares simulated transcripts against exported pilot participant transcripts.

---

## 6. Context-Aware Dynamic Quick-Reply Buttons

Following Sub-assignment 7 feedback, the bottom suggestion bar in the web UI now adapts dynamically to the current conversation state rather than staying fixed to static starter prompts:

- Every `utter_ask_*` and terminal response in `domain.yml` (plus key single-step custom actions and direct multimodal letter replies) emits native Rasa `buttons` with plain natural-language payloads.
- `app.py` forwards the latest turn's buttons as `suggestions`, and `frontend/js/app.js` updates the bottom bar (`Suggested replies:` vs. `Try asking:`), includes a subtle `Cancel` escape hatch mid-flow and an `Upload screenshot` shortcut on letter prompts, and persists button state across refreshes while keeping free-text input always available.
