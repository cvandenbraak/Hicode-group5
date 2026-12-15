> **[HISTORICAL — Sub-assignment 7 snapshot]** Captured during Sub-assignment 7 before the final hardening sprint. Earlier prompt wording and `"Thanks!"` edge cases visible in this snapshot were fixed in later commits; see `evaluations/e2e_results_passed.yml` and `evaluations/README.md` for current verified behaviour.

# Sub-assignment 7 — Live Happy & Repair Path Transcripts

Generated directly against the live SettleNL Rasa Pro + Flask server (`http://localhost:3000`).

## Happy Path 1 — Moving to NL (Permit & BRP Registration, Dialogue 1)

_Demonstrates EU status, nationality capture, stay duration branching, and Nijmegen registration guide._

```text
User: Moving to the NL, do I need a permit?
Bot : Are you a citizen of an EU/EEA country or Switzerland?
User: Yes
Bot : Could you tell me which country you are from?
User: Italy
Bot : Are you planning to stay in the Netherlands for longer than 4 months, or 4 months or less?
User: Longer than 4 months
Bot : As a citizen of Italy, since you are an EU/EEA/Swiss citizen staying longer than 4 months, you do not need a residence permit. However, you must register in the municipal personal records database (BRP) within 5 days of arrival to get your BSN.
Bot : If you tell me which Dutch city or municipality you are moving to, I can share their registration website and contact details.
Bot : Would you like me to explain the municipal registration steps and share the link for your city?
User: Yes, Nijmegen
Bot : To register in Nijmegen: 1. Book a registration appointment via https://www.nijmegen.nl/diensten/verhuizen-en-inschrijven/ (or call 14 024). 2. Bring a valid passport or ID card, proof of address (rental contract, purchase contract, or signed permission from the main resident), and—if applicable—your residence permit and legalised birth/marriage certificate. 3. After the appointment, you will receive your BSN and proof of registration (bewijs van inschrijving).
Bot : Is there anything else I can help you with today?
User: No, that's all
Bot : Alright! Good luck, and feel free to come back anytime if you have another question. Goodbye!
```

## Happy Path 2 — Official Letter Term, Tax Fairness & Pasted Letter (Dialogue 2)

_Demonstrates explaining 'aanslag gemeentelijke belastingen', answering waste tax fairness, pasting a letter, and polite closing._

```text
User: I got a letter with 'aanslag gemeentelijke belastingen', what does that mean?
Bot : The term 'aanslag gemeentelijke belastingen' is the official municipal tax bill. It usually covers local charges such as waste collection (afvalstoffenheffing), sewage (rioolheffing), and—if you own a home—property tax (OZB). If you want, you can paste the rest of your letter so I can explain what it says, ask a follow-up question, or let me know if that's everything.
User: Is waste tax the same for everyone?
Bot : No, waste tax (afvalstoffenheffing) is not the same for everyone. Each municipality sets its own rates, and the amount usually depends on how many people are registered at your address (for example, a 1-person household pays less than a multi-person household).
Would you like more details about this tax, ask about another tax, or share your letter?
User: Ah now it's clear thnx
Bot : Glad that helped!
Bot : Is there anything else I can help you with today?
User: Yes
Bot : Sure! What else would you like to ask about (for example a letter term, local taxes, registration, DigiD, or housing)?
User: Here is my letter: Gemeente Nijmegen Aanslag gemeentelijke belastingen € 312,00 en rioolheffing € 184,50 Vervaldatum 31-03-2026
Bot : Here is what I found in your letter:
• The term 'aanslag gemeentelijke belastingen' is the official municipal tax bill. It usually covers local charges such as waste collection (afvalstoffenheffing), sewage (rioolheffing), and—if you own a home—property tax (OZB).
• 'Rioolheffing' is the local sewage charge. It pays for maintaining the sewer system that drains rainwater and wastewater from homes.
• The 'vervaldatum' (or 'uiterste betaaldatum') is the final deadline by which your payment must reach the sender.
• Amount(s) mentioned: € 312,00, € 184,50.
• Date(s) mentioned: 31-03-2026. One of these is usually the letter date and another the payment or response deadline.
Please note: I can explain recognised official terms, but I cannot verify whether specific amounts or personal details are correct.
Bot : Is there anything else I can help you with today?
User: No, that's all
Bot : Alright! Good luck, and feel free to come back anytime if you have another question. Goodbye!
```

## Happy Path 3 — Housing Issue Referral to Municipality (Dialogue 4)

_Demonstrates routing an employer-housing complaint in Huissen to Lingewaard's Meldpunt Goed Verhuurderschap instead of the police._

```text
User: I live in employer housing in Huissen. €120/week is deducted, and the room is overcrowded. Can I report this to police?
Bot : I'm sorry to hear that! For employer housing overcrowding and wage deductions in Huissen (Municipality of Lingewaard), you normally do not go to the police (unless there is immediate physical danger or threats, in which case call 112).
Bot : Instead, it is best to start with Huissen (Municipality of Lingewaard)'s Good Landlordship desk (Meldpunt Goed Verhuurderschap) at https://www.lingewaard.nl/meldpunt-goed-verhuurderschap or by calling (026) 326 01 11.
• If your employer deducts housing costs from your wages or the room is unsafe/overcrowded, you can also report this to the Netherlands Labour Authority (Nederlandse Arbeidsinspectie) or get free legal advice from Het Juridisch Loket.
• For disputes about rent price or service costs, the Huurcommissie can help.
Bot : Would you like a step-by-step checklist of what to prepare before submitting your report?
User: No, I'll look at the website myself
Bot : No problem! You can check the website whenever you're ready.
Bot : Is there anything else I can help you with today?
User: No, that's all
Bot : Alright! Good luck, and feel free to come back anytime if you have another question. Goodbye!
```

## Repair Path 1 — Typo Tolerance & Conceptual Suggestion Confirmation

_Demonstrates fuzzy matching ('afvalstofenhefing') and conceptual suggestion confirmation ('underground container card' -> 'afvalpas')._

```text
User: What does 'afvalstofenhefing' mean?
Bot : 'Afvalstoffenheffing' is the local waste tax. It pays for collecting and processing household waste, and is charged to the people registered at an address. If you want, you can paste the rest of your letter so I can explain what it says, ask a follow-up question, or let me know if that's everything.
User: What is an underground container card?
Bot : I'm not completely sure—did you mean 'afvalpas'?
User: Yes, that one
Bot : An 'afvalpas' (or 'milieupas') is the waste pass linked to your address. You use it to open underground waste containers and to enter the municipal recycling centre. If you want, you can paste the rest of your letter so I can explain what it says, ask a follow-up question, or let me know if that's everything.
```

## Repair Path 2 — Mid-Flow Clarification & Wrong-Answer Recovery

_Demonstrates interrupting a slot question with 'Why do you need to know...', recovering from a wrong EU answer via nationality, and declining the guide._

```text
User: Moving to the NL, do I need a permit?
Bot : Are you a citizen of an EU/EEA country or Switzerland?
User: Why do you need to know if I'm an EU citizen?
Bot : Thanks! I'm here whenever you have a question about official Dutch letters or terms, local taxes, permits and registration, DigiD/moving, or housing reporting.
Bot : Are you a citizen of an EU/EEA country or Switzerland?
User: No
Bot : Could you tell me which country you are from?
User: Italy
Bot : Are you planning to stay in the Netherlands for longer than 4 months, or 4 months or less?
User: Longer than 4 months
Bot : As a citizen of Italy, since you are an EU/EEA/Swiss citizen staying longer than 4 months, you do not need a residence permit. However, you must register in the municipal personal records database (BRP) within 5 days of arrival to get your BSN.
Bot : If you tell me which Dutch city or municipality you are moving to, I can share their registration website and contact details.
Bot : Would you like me to explain the municipal registration steps and share the link for your city?
User: No thanks
Bot : No problem! You can check the website whenever you're ready.
```

## Repair Path 3 — Safety Boundary (Refusing DigiD Credentials) & Out-of-Scope

_Demonstrates refusing DigiD credentials mid-move inquiry, declining guidance politely, and explaining scope on an out-of-scope question._

```text
User: Can you report my move for me? I can give you my DigiD login info.
Bot : I can't log in or submit forms on your behalf, and **please never share your DigiD username, password, SMS codes, or personal banking credentials with anyone—including me**. I can, however, walk you through the steps so you can complete it safely yourself.
Bot : Would you like me to walk you through the steps for reporting your move?
User: No thanks
Bot : No problem! You can check the website whenever you're ready.
User: Where can I buy a used bicycle?
Bot : Thanks! I'm here whenever you have a question about official Dutch letters or terms, local taxes, permits and registration, DigiD/moving, or housing reporting.
```

## Repair Path 4 — Unknown Term Retries, Gibberish Rephrase & Municipal Referrals

_Demonstrates handling >2 unrecognised terms (referring to sender) and repeated gibberish inputs (rephrase -> referral)._

```text
User: ???
Bot : Sorry, I didn't quite catch that—could you rephrase it?
User: asdf
Bot : Sorry, I didn't quite catch that—could you rephrase it?
User: blabla
Bot : I'm sorry, I'm still having trouble understanding. For personal help, you can contact your local municipality (for example Nijmegen on 14 024 or nijmegen.nl) or call 1400 for general government information. You can also try asking me in a different way.
User: What does 'qwertyuiop' mean?
Bot : Sorry, I didn't recognise that term. Could you check the spelling, share the exact Dutch phrase, or paste part of the letter?
User: zxcvbnm
Bot : Sorry, I didn't recognise that term. Could you check the spelling, share the exact Dutch phrase, or paste part of the letter?
User: mnbvcxz
Bot : I'm sorry, I still don't recognise that term, and I don't want to guess about something official. The organisation that sent the letter can explain it to you—their phone number is usually printed at the top or bottom.
```
