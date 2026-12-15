# SettleNL — Newcomer Assistant for the Netherlands (Rasa CALM)

**SettleNL** is a human-centered, inclusive Rasa CALM conversational assistant that helps non-Dutch-speaking newcomers, international students, and migrant workers navigate essential Dutch administrative tasks in plain English.

---

## Core Use Cases (5 Functional Conversation Paths + Repair & Safety)

1. **Official Dutch Letters & Glossary Terms** (`ask_term_meaning`, `share_letter_content`, `explain_letter_actions`):
   - Explains 59 official Dutch terms (`data/glossary.json`, including `aanslagnummer` and voice-ASR aliases) with alias, compound-word, and Damerau-Levenshtein typo matching plus conceptual suggestion confirmation (e.g. `"underground container card"` → *afvalpas*).
   - Summarizes pasted letters or uploaded screenshots (sender, recognised terms, euro amounts, deadlines, and tailored step-by-step next actions—never telling users to pay a *WOZ-waarde* property valuation).
2. **Local Dutch Taxes & Allowances** (`ask_tax_info`, `explain_woz_not_payment`, `check_allowances_toeslagen`):
   - Answers natural-language questions across 7 local tax categories (waste tax *afvalstoffenheffing*, sewage tax *rioolheffing*, property tax *OZB*, water board tax *waterschapsbelasting*, rental/tenant taxes, general municipal taxes, and tax remission *kwijtschelding* / payment plans).
   - Reassures newcomers who mistake a large *WOZ-waarde* (e.g. €313.000) for a bill, and explains *toeslagen* (*huurtoeslag* updated for 2026 rules, plus *zorgtoeslag*).
3. **Moving to the Netherlands: Permits & BRP/RNI Registration** (`check_permit_and_registration`):
   - Determines residence-permit (>90 days for non-EU/EEA) and BRP (>4 months) vs. RNI (≤4 months) registration rules across 206 countries (`data/countries.json`) and 340 Dutch municipalities (`data/municipalities.json`), with mid-flow EU clarification, decimal/negated duration parsing, typo correction, and post-answer correction re-evaluation.
4. **Reporting a Move & DigiD Safety** (`check_digid_move`, `explain_digid_setup`, `refuse_credentials_action`):
   - Guides both domestic moves and arrivals from abroad, explains how to set up DigiD, and strictly refuses any request to log in or accept DigiD/banking credentials.
5. **Landlord & Employer-Housing Issues** (`report_housing_issue`, `find_housing_tips`):
   - Routes landlord disputes, overcrowding, and unfair wage deductions to the local municipal *Meldpunt Goed Verhuurderschap*, *Nederlandse Arbeidsinspectie*, *Huurcommissie*, and *Het Juridisch Loket* (distinguishing emergencies `112` and housing search tips).

---

## Advanced & Inclusive Features

- **Hybrid Multimodal Screenshot Analysis (`multimodal.py`, `/api/send_multimodal`):** Drag-and-drop, paste (`Ctrl+V` / `Cmd+V`), or upload a screenshot/photo of a Dutch letter. Uses Vision LLM (Gemini or OpenAI) when configured, with automatic zero-key offline **macOS Vision OCR** (`nl-NL` + `en-US`, requires `swiftc`) on macOS or **Tesseract OCR** (`tesseract-ocr` + `tesseract-ocr-nld`) on Linux/Codespaces, syncing extracted text into Rasa's `uploaded_letter_text` slot across all paths.
- **Context-Aware Dynamic Quick-Reply Buttons:** Native Rasa `buttons` adapt at every step of the conversation (`Suggested replies:` vs. `Try asking:`), with a subtle `Cancel` escape hatch and an `Upload screenshot` shortcut on letter prompts while keeping free-text input always open.
- **Voice Interface & Accessibility:** Browser Speech-to-Text (`Web Speech API`, preserving drafts for review before sending), cleaned Text-to-Speech (stripping markdown/URLs) with global auto-read and per-message **Read aloud** buttons, clickable full & bare official Dutch links, WCAG 2.1 AA contrast & ARIA live regions, keyboard-accessible screenshot preview, and privacy notices.
- **Transcript & Readable Notes Export:** Download clean plain-text conversation notes (`.txt`, markdown stripped) for newcomers, plus session-scoped JSON transcripts when running in research mode (`?research=1`).
- **Structured Session Persistence & Memory:** SQLite `tracker_store` (`endpoints.yml`) + controlled Rasa memory slots (`actions/state.py`) remember municipality, nationality, stay duration, topic, and letter text across flows (with minimal tracker-event provenance guards against LLM slot hallucination).

---

## Repository Structure

```text
├── config.yml                  # Rasa CALM pipeline (SingleStepLLMCommandGenerator + FlowPolicy)
├── domain.yml                  # Slots, responses with contextual buttons, and action registry
├── endpoints.yml               # In-process actions_module, SQLite tracker_store, tutorial LLM
├── data/
│   ├── flows.yml               # 17 modular CALM flows (5 core domains + shared closing flows)
│   ├── patterns.yml            # Customised CALM patterns (chitchat, search, cancel, correction, handoff)
│   ├── glossary.json           # 59 Dutch-English official terms with aliases & conceptual keywords
│   ├── countries.json          # 206 countries with EU/EEA flags & demonyms
│   └── municipalities.json     # 340 Dutch municipalities + verified links/phones for 19 major cities
├── actions/                    # Modular custom action package (re-exported in actions/__init__.py)
│   ├── __init__.py             # Package entry point loaded by `actions_module: "actions"`
│   ├── nlp.py, knowledge.py, classify.py, content.py, state.py, router.py
│   └── general.py, fallbacks.py, terms.py, letters.py, taxes.py, permit.py, move.py, housing.py, dialogue.py
├── app.py                      # Flask web & multimodal proxy server (port 3000)
├── multimodal.py               # Hybrid Vision LLM (Gemini/OpenAI) + local macOS Vision OCR / Tesseract
├── frontend/                   # Accessible web chat UI (index.html, css/styles.css, js/app.js, db.js, rasa-api.js)
├── tests/
│   ├── e2e_test_cases.yml      # 25 native Rasa Pro E2E scenarios (raw user text only)
│   ├── test_actions.py         # Unit & regression tests for glossary, parsers, actions, buttons, Flask helpers
│   ├── test_multimodal.py      # Unit tests for OCR/Vision & /api/send_multimodal
│   ├── test_personas.py        # 13 offline persona flow-wiring tests (via calm_simulator.py)
│   └── calm_simulator.py       # Fast offline flow-wiring test harness
├── scripts/
│   ├── run_e2e_tests.sh        # Runs `rasa test e2e --coverage-report` using an isolated temp tracker DB
│   ├── eval_live.sh            # Runs 100-case live Flask+Rasa synthetic suites using an isolated temp tracker DB
│   ├── run_synthetic_eval.py   # Live benchmark runner + synthetic_cases_round4.py / round5.py
│   └── compare_evaluations.py  # Compares offline persona wiring traces vs. pilot transcripts
├── evaluations/                # user_study/ (Dec 2 human pilot), E2E reports, final 300-case JSONs, archive/
└── docs/                       # architecture_and_flows.md, CHANGELOG_AND_DECISIONS.md, evaluation_guide.md
```

---

## Getting Started

### 1. Environment Setup (macOS / Linux / Codespaces)

On **GitHub Codespaces**, `.devcontainer/devcontainer.json` automatically installs Linux OCR (`tesseract-ocr` + `tesseract-ocr-nld`), creates `.venv`, installs pinned `rasa-pro==3.15.19` together with `requirements.txt`, and forwards port `3000`. Set `RASA_LICENSE` as a Codespace secret (or in a local `.env` file).

For **local setup**:
```bash
# On Linux (optional, for offline screenshot OCR without Vision API keys):
# sudo apt-get install -y tesseract-ocr tesseract-ocr-nld
# On macOS: Xcode Command Line Tools (`swiftc`) provide built-in offline Apple Vision OCR.

pip install -U pip uv
uv venv --python 3.10 .venv
source .venv/bin/activate
uv pip install --extra-index-url https://europe-west3-python.pkg.dev/rasa-releases/rasa-pro-python/simple 'rasa-pro==3.15.19' -r requirements.txt
```

Copy `.env.example` to `.env` and add your Rasa Pro license key (never commit `.env`):
```bash
cp .env.example .env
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
Starts Rasa on port `5005` (`--enable-api --cors "*"`), verifies Rasa readiness, starts Flask on port `3000`, and prints `http://localhost:3000` (open it in your browser, or use the forwarded port in Codespaces). Press `Ctrl+C` to stop both servers.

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

See [docs/architecture_and_flows.md](docs/architecture_and_flows.md), [evaluations/user_study/summary.md](evaluations/user_study/summary.md), [evaluations/README.md](evaluations/README.md), [docs/evaluation_guide.md](docs/evaluation_guide.md), and [docs/CHANGELOG_AND_DECISIONS.md](docs/CHANGELOG_AND_DECISIONS.md) for full architecture diagrams, human pilot findings, methodology, and design rationale.

1. **Offline unit, multimodal & persona wiring tests** (65 tests, no LLM calls):
   ```bash
   source .venv/bin/activate
   python -m unittest discover -s tests -v
   ```

2. **Rasa data validation:**
   ```bash
   source .venv/bin/activate && set -a && source .env && set +a
   rasa data validate --endpoints endpoints.yml
   ```
   > **Expected warnings:** Rasa Pro prints `free_form_string` warnings for natural-language quick-reply button payloads in `domain.yml`. These are intentional for CALM (no `/intent` slash payloads).

3. **Native Rasa Pro E2E tests with coverage report** (25 scenarios, raw user text only, isolated temporary tracker DB):
   ```bash
   ./scripts/run_e2e_tests.sh
   # Or reuse an already-trained model:
   SKIP_TRAIN=1 ./scripts/run_e2e_tests.sh
   ```

4. **Live full-stack 300-scenario synthetic benchmark** (509 user turns across Flask + Rasa + OCR, isolated temporary tracker DB):
   ```bash
   SKIP_TRAIN=1 ./scripts/eval_live.sh final baseline round4 round5
   ```

5. **Simulated vs. pilot study transcript comparison:**
   ```bash
   python scripts/compare_evaluations.py --export-simulated
   ```
