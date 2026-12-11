# SettleNL — Newcomer Assistant for the Netherlands (Rasa CALM)

**SettleNL** is a human-centered, inclusive Rasa CALM conversational assistant that helps non-Dutch-speaking newcomers, international students, and migrant workers navigate essential Dutch administrative tasks in plain English.

---

## Core Use Cases (5 Functional Conversation Paths + Repair & Safety)

1. **Official Dutch Letters & Glossary Terms** (`ask_term_meaning`, `share_letter_content`, `explain_letter_actions`):
   - Explains 58 official Dutch terms (`data/glossary.json`) with alias, compound-word, and Damerau-Levenshtein typo matching plus conceptual suggestion confirmation (e.g. `"underground container card"` → *afvalpas*).
   - Summarizes pasted letters or uploaded screenshots (sender, recognised terms, euro amounts, deadlines, and tailored step-by-step next actions).
2. **Local Dutch Taxes & Allowances** (`ask_tax_info`, `explain_woz_not_payment`, `check_allowances_toeslagen`):
   - Answers natural-language questions across 7 local tax categories (waste tax *afvalstoffenheffing*, sewage tax *rioolheffing*, property tax *OZB*, water board tax *waterschapsbelasting*, rental/tenant taxes, general municipal taxes, and tax remission *kwijtschelding* / payment plans).
   - Reassures newcomers who mistake a large *WOZ-waarde* (e.g. €313.000) for a bill, and explains *toeslagen* (*huurtoeslag* / *zorgtoeslag*).
3. **Moving to the Netherlands: Permits & BRP/RNI Registration** (`check_permit_and_registration`):
   - Determines residence-permit and BRP vs. RNI registration rules across 195+ countries (`data/countries.json`) and 342 Dutch municipalities (`data/municipalities.json`), with mid-flow EU clarification, typo correction, and post-answer correction re-evaluation.
4. **Reporting a Move & DigiD Safety** (`check_digid_move`, `explain_digid_setup`, `refuse_credentials_action`):
   - Guides both domestic moves and arrivals from abroad, explains how to set up DigiD, and strictly refuses any request to log in or accept DigiD/banking credentials.
5. **Landlord & Employer-Housing Issues** (`report_housing_issue`, `find_housing_tips`):
   - Routes landlord disputes, overcrowding, and unfair wage deductions to the local municipal *Meldpunt Goed Verhuurderschap*, *Nederlandse Arbeidsinspectie*, *Huurcommissie*, and *Het Juridisch Loket* (distinguishing emergencies `112` and housing search tips).

---

## Advanced & Inclusive Features

- **Hybrid Multimodal Screenshot Analysis (`multimodal.py`, `/api/send_multimodal`):** Drag-and-drop, paste (`Cmd+V`), or upload a screenshot/photo of a Dutch letter. Uses Vision LLM (Gemini or OpenAI) when configured, with automatic zero-key offline **macOS Vision OCR** (`nl-NL` + `en-US`) and optional Tesseract fallback, syncing extracted text into Rasa's `uploaded_letter_text` slot for multi-turn follow-ups.
- **Context-Aware Dynamic Quick-Reply Buttons:** Native Rasa `buttons` adapt at every step of the conversation (`Suggested replies:` vs. `Try asking:`), with a subtle `Cancel` escape hatch and an `Upload screenshot` shortcut on letter prompts while keeping free-text input always open.
- **Voice Interface & Accessibility:** Browser Speech-to-Text (`Web Speech API`), cleaned Text-to-Speech (stripping markdown/URLs) with both global auto-read and per-message **Read aloud** buttons, clickable official links, WCAG/ARIA live regions & focus outlines, and privacy notices.
- **Transcript & Readable Notes Export:** Download JSON transcripts (for evaluation/pilot comparison) **or** plain-text conversation notes (`.txt`) for newcomers to save links and checklists.
- **Structured Session Persistence & Memory:** SQLite `tracker_store` (`endpoints.yml`) + controlled Rasa memory slots (`actions/state.py`) remember municipality, nationality, stay duration, topic, and letter text across flows without scraping chat logs.

---

## Repository Structure

```text
├── config.yml                  # Rasa CALM pipeline (SingleStepLLMCommandGenerator + FlowPolicy)
├── domain.yml                  # Slots, responses with contextual buttons, and action registry
├── endpoints.yml               # In-process actions_module, SQLite tracker_store, tutorial LLM
├── data/
│   ├── flows.yml               # 17 modular CALM flows (5 core domains + shared closing flows)
│   ├── patterns.yml            # Customised CALM patterns (chitchat, search, cancel, correction, handoff)
│   ├── glossary.json           # 58 Dutch-English official terms with aliases & conceptual keywords
│   ├── countries.json          # 195+ countries with EU/EEA flags & demonyms
│   └── municipalities.json     # 342 Dutch municipalities + detailed links/phones for 18 major cities
├── actions/                    # Modular custom action package (re-exported in actions/__init__.py)
│   ├── __init__.py             # Package entry point loaded by `actions_module: "actions"`
│   ├── nlp.py, knowledge.py, classify.py, content.py, state.py, router.py
│   └── general.py, fallbacks.py, terms.py, letters.py, taxes.py, permit.py, move.py, housing.py, dialogue.py
├── app.py                      # Flask web & multimodal proxy server (port 3000)
├── multimodal.py               # Hybrid Vision LLM (Gemini/OpenAI) + local macOS Vision OCR / Tesseract
├── frontend/                   # Accessible web chat UI (index.html, css/styles.css, js/app.js, db.js, rasa-api.js)
├── tests/
│   ├── e2e_test_cases.yml      # 22 native Rasa Pro E2E scenarios (raw user text only)
│   ├── test_actions.py         # Unit tests for glossary, parsers, actions, buttons, Flask helpers
│   ├── test_multimodal.py      # Unit tests for OCR/Vision & /api/send_multimodal
│   ├── test_personas.py        # 13 offline persona flow-wiring tests (via calm_simulator.py)
│   └── calm_simulator.py       # Fast offline flow-wiring test harness
├── scripts/
│   ├── run_e2e_tests.sh        # Runs `rasa test e2e --coverage-report`
│   ├── eval_live.sh            # Runs 100-case live Flask+Rasa synthetic suites (baseline, round4, round5)
│   ├── run_synthetic_eval.py   # Live benchmark runner + synthetic_cases_round4.py / round5.py
│   └── compare_evaluations.py  # Compares simulated vs. real pilot participant transcripts
├── evaluations/                # E2E results, coverage reports, 300-case benchmark JSONs, README.md
└── docs/                       # CHANGELOG_AND_DECISIONS.md, evaluation_guide.md, Sub-assignment 7 docs
```

---

## Getting Started

### 1. Environment Setup (macOS / Linux / Codespaces)

```bash
pip install -U pip uv
uv venv --python 3.10 .venv
source .venv/bin/activate
uv pip install --extra-index-url https://europe-west3-python.pkg.dev/rasa-releases/rasa-pro-python/simple rasa-pro
uv pip install -r requirements.txt
```

Create a `.env` file in the repo root with your Rasa Pro license key (and optional Vision LLM keys—without them, screenshot upload automatically uses local macOS Vision OCR):

```env
RASA_LICENSE=<your-rasa-pro-license-key>
# Optional: enable Vision LLM for screenshot analysis (otherwise local macOS Vision OCR is used)
# GEMINI_API_KEY=<your-gemini-key>
# OPENAI_API_KEY=<your-openai-key>
# VISION_PROVIDER=auto   # auto | gemini | openai | ocr
```

### 2. Train the Rasa Model

```bash
source .venv/bin/activate
set -a && source .env && set +a
rasa train
```

> **Note:** When switching branches, run `rasa train` so `models/` matches the checked-out branch.

### 3. Run the Application

**Option 1 — Convenience script (recommended):**
```bash
./run.sh
```
Starts Rasa on port `5005` (`--enable-api --cors "*"`), starts Flask on port `3000`, and opens `http://localhost:3000`. Press `Ctrl+C` to stop both servers.

**Option 2 — Manual (two terminals):**
```bash
# Terminal 1: Rasa server
source .venv/bin/activate && set -a && source .env && set +a
rasa run --enable-api --cors "*"

# Terminal 2: Flask frontend
source .venv/bin/activate
python app.py
```
Then open `http://localhost:3000` (or port `3000` forwarded in Codespaces).

---

## Testing & Evaluation

See [evaluations/README.md](evaluations/README.md), [docs/evaluation_guide.md](docs/evaluation_guide.md), and [docs/CHANGELOG_AND_DECISIONS.md](docs/CHANGELOG_AND_DECISIONS.md) for full methodology, results, and design rationale.

1. **Offline unit, multimodal & persona tests** (52 tests, no LLM calls):
   ```bash
   source .venv/bin/activate
   python -m unittest discover -s tests -v
   ```

2. **Rasa data validation:**
   ```bash
   source .venv/bin/activate && set -a && source .env && set +a
   rasa data validate
   ```

3. **Native Rasa Pro E2E tests with coverage report** (22 scenarios, raw user text only):
   ```bash
   ./scripts/run_e2e_tests.sh
   # Or reuse an already-trained model:
   SKIP_TRAIN=1 ./scripts/run_e2e_tests.sh
   ```

4. **Live full-stack 300-case synthetic benchmark** (Flask + Rasa + OCR):
   ```bash
   SKIP_TRAIN=1 ./scripts/eval_live.sh final baseline round4 round5
   ```

5. **Simulated vs. pilot study transcript comparison:**
   ```bash
   python scripts/compare_evaluations.py --export-simulated
   ```
