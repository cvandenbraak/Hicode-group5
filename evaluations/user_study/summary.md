# SettleNL — Pilot Human User Study Findings (`2026-12-02`)

This document summarises the human pilot user study conducted during the `NWI-IMK016` course (2 December 2026), compares human findings against our offline persona wiring tests and automated stress evaluations, and traces every participant finding to concrete code improvements.

- **Questionnaire:** [SettleNL Chatbot Feedback Form](https://forms.gle/KQCZ98tVomMruPVD6)
- **Anonymised dataset:** [`anonymised_feedback.csv`](anonymised_feedback.csv) *(group identifiers replaced with `P1`–`P3`; exact timestamps generalised to `2026-12-02`)*

---

## 1. Participants & Methodological Limitations

Three course peers (`n = 3`) tested SettleNL interactively on **2 December 2026** using a combination of realistic newcomer scenarios, open-ended exploration, voice input, and adversarial stress probes, followed by the structured post-session questionnaire:

| Participant | International who moved to NL? | Topics tested | Overall (1–5) | Knew what to do next? | Recommend? |
|---|---|---|---|---|---|
| **P1** | No | Registration/BSN/DigiD, Housing, Taxes, Residence permits, *finding a house first* | 4 | Yes | Maybe |
| **P2** | No | Housing, Residence permits, Voice input (`"dicky day"`), Dutch terms (`"aanslag-nummer"`), adversarial phrasing | 3 | Partly | Yes |
| **P3** | **Yes** | Registration/BSN/DigiD, Taxes, Dutch letter (Assignment 1), Rent benefits (*huurtoeslag*), Municipal websites | 3 | Partly | Maybe |

> **Honest limitation (Sub-assignment 6 feedback):** Only **1 of 3 participants (`P3`)** is an international newcomer who personally moved to the Netherlands; `P1` and `P2` are non-international student peers. While `P3`'s ratings (`Understanding: 2`, `Completeness: 2`, `Sources: 2`, `Ease of use: 3`) highlighted critical real-world friction around scope clarity, broken municipal URLs, and non-suggested phrasing (`"erasmus exchange"`), a larger post-course study should recruit additional non-Dutch-speaking newcomers outside the university cohort.

---

## 2. Quantitative Summary (1–5 Likert Scale, `n = 3`)

| Dimension | P1 | P2 | P3 | Mean | Key Takeaway |
|---|---:|---:|---:|---:|---|
| **Tone** (friendly & suitable for internationals) | 5 | 5 | 5 | **5.0** | Consistently strong plain-English tone |
| **Ease of use** | 5 | 5 | 3 | **4.3** | Clear UI; P3 lowered score due to flow friction |
| **Accuracy** (trustworthy information) | 4 | 4 | 4 | **4.0** | Core rules trusted when matched |
| **Relevance** (addressed actual question) | 4 | 3 | 3 | **3.3** | Missed adjacent topics (rent benefits, housing search) |
| **Clarity** (easy to understand) | 4 | 3 | 3 | **3.3** | Clear on happy paths; confusing on scope vs. bugs |
| **Sources** (official links provided) | 4 | 4 | 2 | **3.3** | P3 encountered non-working synthesised municipal URLs |
| **Limits** (redirected instead of guessing) | 2 | 4 | 4 | **3.3** | P1 saw bot guess on unhandled inputs |
| **Overall experience** | 4 | 3 | 3 | **3.3** | Strong foundation; recovery & scope needed work |
| **Understanding** (casual phrasing) | 3 | 3 | 2 | **2.7** | Main weakness: voice ASR, typos, non-button answers |
| **Completeness** (no missing steps/info) | 3 | 2 | 2 | **2.3** | Main weakness: skipped steps & missing newcomer topics |

---

## 3. Qualitative Findings & Expected Additional Functionality (Q3)

1. **Additional functionality users expected/requested:**
   - **Finding housing first** (`P1`: *"i shall have a house first to settle in NL"*) → motivated adding the `find_housing_tips` flow (legitimate Dutch rental portals + anti-scam advice).
   - **Rent benefits / allowances** (`P3`: asked about *"rent benefits"*) → motivated adding `check_allowances_toeslagen` (`huurtoeslag` & `zorgtoeslag` + `Proefberekening` at `toeslagen.nl`).
   - **Broader Dutch letter terminology** (`P2`: *"it didn't knew aanslag-nummer / some terms"*) → motivated expanding `data/glossary.json` to **59 terms**, including `aanslagnummer`.
2. **Voice ASR misrecognition of Dutch terms (`P2`):**
   - Speaking *"DigiD"* into browser speech recognition produced **`"dicky day"`**, which SettleNL failed to understand.
3. **Hardcoded city assumption in starter button (`P2`):**
   - *"the move button at the bottom also assumed I wanted to move to nijmegen."*
4. **Non-working municipal websites (`P3`):**
   - *"the websites it gave me were not working."* Caused by naive URL synthesis (`https://www.<stripped-slug>.nl`) breaking on municipalities with hyphens/apostrophes (e.g., `'s-Hertogenbosch` → `shertogenbosch.nl`) and plain-text bare domains not being clickable.
5. **Scope vs. bug ambiguity & non-button answers (`P1`, `P2`, `P3`):**
   - `P1`: *"may be not to answer the questions when bot cannot understand the question from user."*
   - `P2`: Top priority fix = **`"recovery flow"`**.
   - `P3`: *"It was confusing to understand what the chatbot can actually help me with and what it doesn't know versus what were just bugs from the coding. Also it skipped some steps when I gave a different answer than the suggestions (erasmus exchange instead of study/work/...)."*

---

## 4. Comparison: Human Study vs. Offline Persona Tests & Automated Audits (SA6 Bias Mitigation)

Because scripted offline persona runs (`tests/test_personas.py` → `evaluations/simulated/*.json`) use clean typed inputs and pre-specified flows, comparing them against real human sessions highlights why human testing was essential:

| Category | Findings |
|---|---|
| **Real-user-only insights** *(missed by scripted personas & synthetic benchmarks)* | • Browser voice STT transcribing *"DigiD"* as **`"dicky day"`** (`P2`).<br>• Clicking the starter button `"Reporting a move / DigiD"` unexpectedly assuming Nijmegen (`P2`).<br>• Free-form phrasing **`"erasmus exchange"`** skipping steps when departing from button suggestions (`P3`).<br>• Perceived ambiguity between intentional out-of-scope limits and coding bugs (`P3`).<br>• Live broken municipal websites discovered during interactive clicking (`P3`). |
| **Overlap insights** *(seen in both human study and automated evaluations)* | • Strong need for robust **recovery flows** and honest out-of-scope refusals (`P1`, `P2`, Rounds 4–5).<br>• High user value from **Dutch letter term explanations** and structured happy paths (`P2`, `P3`).<br>• Demand for **rent allowance (`huurtoeslag`)** and **housing search** guidance (`P1`, `P3`). |
| **Automated / audit-only insights** *(missed by small `n = 3` human pilot)* | • WOZ valuation (`EUR 313.000`) erroneously triggering payment instructions in `build_letter_action_steps()` / `explain_letter()`.<br>• 7–8 token EU-status quick-reply payloads failing `parse_citizenship_input()`.<br>• Decimal/negated duration inversions (`"3.5 months"`, `"no more than 4 months"`) and 90-day vs. 4-month threshold nuance.<br>• Violence classifier false positives (`"I hit the wrong button"`) and violence-vs-credential priority inversion.<br>• Cross-platform Linux/Codespaces OCR fallback gap and Vision LLM slot-sync omission. |

---

## 5. Traceability: Pilot Finding → Implemented Change → Verification

| Pilot Finding | Implemented Fix | File(s) & Verification |
|---|---|---|
| `P1`: Stop guessing on unhandled inputs | Strict off-topic guards, gibberish detection, `rephrase_or_refer` (3-attempt limit), honest `SETTLENL_SCOPE_TEXT` | `actions/classify.py`, `actions/fallbacks.py`, `tests/test_actions.py` |
| `P1`: *"i shall have a house first"* | Added `find_housing_tips` flow (verified rental portals + anti-scam tips) | `data/flows.yml`, `actions/general.py`, `tests/e2e_test_cases.yml` |
| `P2`: Voice STT `"dicky day"` → DigiD | Added `"dicky day"`, `"dicki day"`, `"diggy d"`, `"digi day"` aliases to `digid` + `DOMAIN_SIGNAL_RE`, and disabled voice auto-submit so users can review/edit STT text before sending | `data/glossary.json`, `actions/classify.py`, `frontend/js/app.js`, `tests/test_actions.py` |
| `P2`: Move starter button assumed Nijmegen | Changed `"Reporting a move / DigiD"` payload to neutral `"Do I need DigiD to report a move?"` across `domain.yml`, `actions/content.py`, `frontend/js/app.js` | `domain.yml`, `actions/content.py`, `frontend/js/app.js` |
| `P2`: Missing `"aanslag-nummer"` | Added `"aanslagnummer"` (with `"aanslag-nummer"` alias) to 59-term glossary | `data/glossary.json`, `tests/test_actions.py` |
| `P2`: `"recovery flow"` (#1 fix) | Added `ActionCheckCancel` recovery, mid-flow corrections, `pattern_continue_interrupted`, `offer_more_help` retry referral, and 25 native E2E + 300 live cases | `actions/fallbacks.py`, `data/flows.yml`, `tests/e2e_test_cases.yml` |
| `P3`: *"rent benefits"* | Added `check_allowances_toeslagen` flow & updated `huurtoeslag` for 2026 rules | `data/flows.yml`, `actions/content.py`, `data/glossary.json` |
| `P3`: Non-working municipal websites | Added `'s-Hertogenbosch` (`s-hertogenbosch.nl`) to verified `detailed` municipalities, replaced unverified URL synthesis with `rijksoverheid.nl/onderwerpen/gemeenten`, and linkified bare official Dutch domains in `frontend/js/app.js` | `data/municipalities.json`, `actions/knowledge.py`, `frontend/js/app.js`, `tests/test_actions.py` |
| `P3`: `"erasmus exchange"` skipped steps | Added `erasmus|exchange` to `MOVE_REASON_RE` and `_REASON_LABELS` (`"study"`) | `actions/classify.py`, `actions/move.py` |
| `P3`: Scope vs. coding bugs unclear | Unified `SCOPE_ITEMS` across greeting, capabilities, and out-of-scope referrals + context-aware dynamic quick-reply buttons | `actions/content.py`, `domain.yml`, `frontend/js/app.js` |
