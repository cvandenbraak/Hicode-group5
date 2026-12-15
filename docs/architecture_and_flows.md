# SettleNL — Final System Architecture & 17-Flow Diagram

This document provides the up-to-date architectural and conversational flow diagrams matching the **17 business/shared flows** (`data/flows.yml`) and **8 CALM repair/safety patterns** (`data/patterns.yml`).

---

## 1. End-to-End System Architecture

```mermaid
flowchart LR
    subgraph Browser["Accessible Web UI (frontend/)"]
        UI["Chat UI + Dynamic Quick Replies\n(index.html, app.js, styles.css)"]
        VOICE["Web Speech STT (review before send)\n+ Cleaned TTS / Read Aloud"]
        EXP["Export: Plain-Text Notes (.txt)\n+ Research JSON (?research=1)"]
        IDB["Session-Scoped Display Cache\n(db.js — Dexie / Memory fallback)"]
    end

    subgraph Flask["Flask Web & Multimodal Proxy (app.py, :3000)"]
        MSG["/api/send_message\n(Long pasted-letter sync & condense)"]
        MM["/api/send_multimodal\n(multimodal.py)"]
        RST["/api/reset_session & /api/check_rasa"]
    end

    subgraph Vision["Hybrid Multimodal Engine (multimodal.py)"]
        VLLM["Vision LLM (Optional)\nGemini (x-goog-api-key) / OpenAI"]
        OCR["Zero-Key Local OCR + despace_ocr()\nmacOS Vision (nl-NL/en-US) / Tesseract"]
    end

    subgraph Rasa["Rasa Pro 3.15 CALM (:5005)"]
        GEN["SingleStepLLMCommandGenerator\n(rasa/cmd_gen_codellama_13b_calm_demo)"]
        POL["FlowPolicy\n17 Flows + 8 Patterns"]
        ACT["In-Process Custom Actions (actions/)\nnlp → knowledge → classify → content\n→ state → router → flow actions"]
        DB["SQLite tracker_store\n(rasa_trackers.db + controlled memory slots)"]
        KB["External JSON Knowledge Bases\nglossary.json (59) · countries.json (206)\nmunicipalities.json (340, 19 detailed)"]
    end

    UI <--> MSG
    UI <--> MM
    UI <--> RST
    UI --- VOICE
    UI --- EXP
    UI --- IDB

    MM --> VLLM
    VLLM -. "fallback on error / no key" .-> OCR
    VLLM -- "sync uploaded_letter_text" --> DB
    OCR -- "sync uploaded_letter_text" --> DB
    OCR --> GEN
    MSG -- "sync full pasted letter" --> DB
    MSG --> GEN

    GEN --> POL
    POL <--> ACT
    ACT <--> DB
    ACT --> KB
```

---

## 2. All 17 CALM Flows & Shared Continuation Graph (`data/flows.yml`)

```mermaid
flowchart TD
    USER(["User Utterance / Quick Reply / Screenshot"])

    subgraph Entry["Entry & Discovery (2 flows)"]
        F1["1. greet_user\n(action_handle_greet)"]
        F2["2. explain_capabilities\n(action_handle_capabilities)"]
    end

    subgraph Letters["Official Letters & Glossary (3 flows)"]
        F3["3. ask_term_meaning\n(59-term fuzzy lookup + suggestion confirm)"]
        F4["4. share_letter_content\n(explain sender, terms, amounts, safe steps)"]
        F5["5. explain_letter_actions\n(WOZ-safe checklist, anti-fraud IBAN check)"]
    end

    subgraph Taxes["Local Taxes & Allowances (3 flows)"]
        F6["6. ask_tax_info\n(7 tax types × 7 question types + followup loop)"]
        F7["7. explain_woz_not_payment\n(reassure WOZ-waarde is not a bill)"]
        F8["8. check_allowances_toeslagen\n(2026 huurtoeslag & zorgtoeslag rules)"]
    end

    subgraph Immigration["Permits & Registration (1 flow)"]
        F9["9. check_permit_and_registration\n(EU/country + stay duration, 90d IND vs 4m BRP/RNI)"]
    end

    subgraph MoveDigiD["Reporting a Move & DigiD (3 flows)"]
        F10["10. check_digid_move\n(domestic vs foreign city/abroad + reason + stay)"]
        F11["11. explain_digid_setup\n(BSN → digid.nl → activation letter)"]
        F12["12. refuse_credentials_action\n(refuse DigiD/IBAN + safety-first check)"]
    end

    subgraph Housing["Housing & Landlord Issues (2 flows)"]
        F13["13. report_housing_issue\n(Meldpunt Goed Verhuurderschap / 112 safety)"]
        F14["14. find_housing_tips\n(verified portals + anti-scam rules)"]
    end

    subgraph Shared["Shared Continuation & Closing (3 flows)"]
        F15["15. offer_guide\n(municipality lookup + tailored checklist)"]
        F16["16. offer_more_help\n(anything else? → how_else / goodbye / retry_referral)"]
        F17["17. end_conversation\n(action_handle_goodbye)"]
    end

    USER --> Entry
    USER --> Letters
    USER --> Taxes
    USER --> Immigration
    USER --> MoveDigiD
    USER --> Housing
    USER --> F17

    F3 --> F16
    F4 --> F16
    F5 --> F16
    F6 --> F16
    F7 --> F16
    F8 --> F16
    F11 --> F16
    F12 --> F16
    F14 --> F16

    F9 -- "link: offer_guide" --> F15
    F10 -- "link: offer_guide" --> F15
    F13 -- "link: offer_guide" --> F15
    F15 -- "link: offer_more_help" --> F16
```

---

## 3. Cross-Cutting Repair & Safety Pattern Layer (`data/patterns.yml`)

All 8 custom CALM patterns operate across every active flow without duplicating repair logic inside individual flows:

| # | Pattern | Handler / Behaviour | Purpose |
|---|---|---|---|
| 1 | `pattern_chitchat` | `action_answer_free_text` | Handles greetings, gratitude, identity, safety/crisis, near-scope referrals, and deterministic recovery |
| 2 | `pattern_search` | `action_answer_free_text` | Deterministic fallback when the LLM emits `SearchAndReply()` on domain questions, screenshots, or typos |
| 3 | `pattern_cannot_handle` | `action_answer_free_text` | Recovers valid questions, prompts rephrase on gibberish (max 3 attempts), or explains scope clearly |
| 4 | `pattern_cancel_flow` | `action_check_cancel` → `action_after_cancel` | Distinguishes real cancel/goodbye from mid-flow corrections (`J01`), `"why?"` clarifications, letter follow-ups (`L14`), and topic switches |
| 5 | `pattern_correction` | `action_recheck_after_correction` | Re-evaluates permit/move guidance immediately when a user corrects nationality, duration, or city |
| 6 | `pattern_continue_interrupted` | `utter_continue_interrupted` | Smoothly resumes an interrupted flow after a side question |
| 7 | `pattern_human_handoff` | `action_human_handoff` | Directs users to municipality (`14 + area code`), Het Juridisch Loket (`0800-8020`), `113`, `Veilig Thuis` (`0800-2000`), or `112` |
| 8 | `pattern_completed` | `action_mark_flow_completed` | Cleanly closes completed flows without extra noise |
