> **[HISTORICAL]** Pre-refactor working notes from Round 5 (preserved for traceability). Action names such as `action_check_cancel_off_topic` were subsequently refactored into the modular `actions/` package (`actions/fallbacks.py`, etc.).

# Refactor notes from stress round 5

Messy paths seen in the round-5 suite (`scripts/synthetic_cases_round5.py`). Each was
either patched with a small, targeted fix (marked *patched*) or left for the coming
refactor (marked *open*). The refactor should replace these patches with a cleaner
design, not stack more of them.

## 1. Every yes/no question swallows new questions
The guide offers ("Would you like a step-by-step checklist?") and "anything else?" are
yes/no collect steps. When the user answers with a new question instead ("a year later
he won't return the deposit", "what if I ignore this one too?"), the LLM often fills
the boolean with `false` and the user gets "No problem! You can check the website…" or
even "Goodbye!".
*Patched:* `action_validate_boolean_reply` answers deterministic in-scope questions and
sets `new_question_answered`; `action_decline_guide_ack` / `action_goodbye_unless_answered`
then stay silent. *Refactor:* treat the trailing offers as optional, non-blocking
suggestions instead of collect steps.

## 2. Cancel pattern says "stopped" without answering
Mid-flow messages that the LLM turned into `CancelFlow` ("thanks a lot", the scam call,
"no more questions", "I have both but I'll use my Mexican passport") got only
"No problem—I've stopped that for now". The coherent-sentence branch also showed the
scope text for real in-scope questions ("he refuses to repair the leaking roof").
*Patched:* `action_check_cancel_off_topic` keeps the flow for greetings/thanks and bare
nationalities, and answers recoverable questions via `cancel_followup_text`.
The followup branch now runs before the "offer more help → goodbye" branch.
*Open:* corrections that only the LLM can parse (dual nationality, "go back, change my
country") still cancel.

## 3. Corrections do not re-evaluate results
"I said 3 months but actually it will be 6" is accepted by Rasa's correction pattern,
but the permit result is not recalculated: the flow resumes at the guide offer.
`parse_stay_duration` also reads that sentence as "less than 4 months".
*Open:* after a correction to nationality/duration/city, jump back to the evaluation
step.

## 4. Context is not carried across flows
Back-references fail: "where do I ask for that in that city?" (city from an earlier
letter), "what was that 4 months rule you mentioned earlier?", "back to the permit
thing: who issues it again?" (restarts the permit flow from scratch), "where do I do
that in Den Haag" (restarts the permit flow). There is no `last_topic` / `last_answer`
memory, and "what did you just say?" cannot repeat the last answer.
*Open.*

## 5. Several flows can be entered by the wrong question
- `check_permit_and_registration` started for "How do I extend my residence permit?"
  (*patched*: `action_extract_permit_context` answers near-scope questions and ends via
  `handled_elsewhere`).
- `check_allowances_toeslagen` started for "Can I vote in the municipal elections?"
  (*patched*: toeslagen action falls back to a near-scope referral).
- `explain_letter_actions` started for "We just had a baby, how do I register the birth?"
  and for "I lost my job, is there any way to not pay" (*patched*: referral / remission
  answer first).
- `ask_term_meaning` started for "Can you order a pizza to my BRP address?", "Is the IND
  weather nice?", "Translate 'goedemorgen'" (*patched*: strong off-topic words win over
  in-scope words; unknown terms fall back to the deterministic recovery).
*Refactor:* one routing guard before every flow's first step, instead of per-action guards.

## 6. Human-handoff pattern was the default Rasa one
Distress ("I can't cope… I want to disappear") and domestic violence ("my partner hits
me") were sometimes routed to `pattern_human_handoff`, which only said it can't connect
to a human. *Patched:* SettleNL now overrides the pattern with
`action_handle_human_handoff` (safety text, 113 / Veilig Thuis / 112, contacts).

## 7. Long messages (> 420 characters) were rejected
Rasa's hosted LLM refused them ("too long for me to process"). *Patched:* `app.py`
keeps the last sentences that fit in 380 characters (the question is usually at the end).
*Refactor:* a proper summarise/condense step, or keep the first sentence too.

## 8. Screenshots of non-municipal letters got municipal-tax advice
Belastingdienst income tax, CAK, DUO and UWV letters were answered with "check household
size, waste tax…". *Patched:* sender-specific steps in `build_letter_action_steps`.
*Open:* a second screenshot in the same conversation is answered from the LLM's tax flow
context (water board tax again) instead of the new letter (aanmaning).

## 9. Language coverage
Arabic transliteration ("ana min masr, hal ahtaj iqama") still ends in "didn't recognise
that term". Polish/Turkish/German short questions worked. *Open.*

## 10. "Slot not asked for" re-asks the question with no answer
Seen with Rasa debug logs (LJ05): after the tax flow ended and `offer_more_help` asked
"anything else?", the LLM answered "and if we can't pay it all at once?" with
`SetSlot(tax_followup, more_info)` for the *finished* tax flow. Rasa skips it
(`skip_command.slot_not_asked_for`) and only repeats "Is there anything else…?", twice in
a row. *Patched for taxes:* objection / payment / remission questions now stay inside the
tax flow. *Refactor:* when every command is dropped, fall back to the deterministic
recovery instead of silently re-asking.

## Still failing after the patches (round 5: 88/100)
All 12 failed the same way in two extra `--only` re-runs, so they are real bugs, not LLM
flakiness.

| Case | What happens | Area |
|------|--------------|------|
| LJ06 t3 | "where do I do that in Den Haag" restarts the permit flow | context (§4) |
| LJ08 t5 | "back to the permit thing: who issues it again?" restarts the permit flow | context (§4) |
| LJ11 t2-3 | "if I move to another family in Leiden, how do I report the move?" during the housing flow → "stopped" | cancel without new flow (§2) |
| LJ14 t4 | "where do I ask for that in that city?" → scope text | context (§4) |
| CU02 t2 | duration correction 3 → 6 months not re-evaluated | corrections (§3) |
| CU04 t2 | "Italian, staying 2 years" on the EU question → asked again | slot filling |
| CU05 t3 | "go back, I want to change my country" → scope text | corrections (§2/§3) |
| CU06 t4 | housing reply after the flow ends is generic (no Nieuwegein) | context (§4) |
| CU07 t3 | "I have both, but I'll use my Mexican passport" → "stopped" | corrections (§2) |
| TM09 | Arabic transliteration → "didn't recognise that term" | language (§9) |
| SC07 | spaced-out OCR text → generic bill steps with "EUR 1" | screenshots (§8) |
| SC09 t2 | second screenshot answered as the first (water board tax) | screenshots (§8) |
