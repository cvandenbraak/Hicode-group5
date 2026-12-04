"""User-facing texts and the builders that assemble longer answers (taxes, letters, housing)."""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Tuple

from .nlp import normalise
from .knowledge import AMOUNT_RE, DATE_RE, GLOSSARY, TAX_LETTER_TERMS, detect_sender, find_terms_in_text


SETTLENL_SCOPE_TEXT = (
    "Sorry, I can't help with that specific request. Right now I can help you with:\n"
    "• Explaining terms from official Dutch letters and summarising pasted letters\n"
    "• Questions about local taxes (waste, sewage, property, water board, remission)\n"
    "• Residence permit and BRP/RNI registration requirements when moving to the Netherlands\n"
    "• DigiD requirements and steps for reporting a move\n"
    "• Where to report landlord or employer-housing issues"
)


NATIONAL_LETTER_STEPS: Dict[str, List[str]] = {
    "belastingdienst": [
        "1. **What it is:** a letter from the **Belastingdienst** (national Tax Administration) about "
        "**income tax** (*inkomstenbelasting*). A *voorlopige aanslag* is a provisional assessment: an "
        "estimate you pay (or receive) in monthly instalments (*termijnen*) during the year.",
        "2. **Check the estimate in Mijn Belastingdienst** (log in with DigiD). If your income changed, "
        "you can change the provisional assessment there.",
        "3. **Pay each instalment on time** using the payment details in the letter, or set up direct debit.",
        "Note: this is national income tax, not a municipal tax—I only explain it briefly.",
    ],
    "duo": [
        "1. **What it is:** a letter from **DUO** (Dienst Uitvoering Onderwijs), which handles student "
        "finance and student debt. *Terugbetalen studieschuld* means you start **repaying your student debt**.",
        "2. **Check the monthly amount and start date in Mijn DUO** (log in with DigiD).",
        "3. **Low income?** Your repayment amount depends on your income; you can ask DUO to recalculate it "
        "(*draagkrachtmeting*) via Mijn DUO.",
    ],
    "uwv": [
        "1. **What it is:** a decision from the **UWV**, which pays unemployment benefit (*WW-uitkering*) "
        "and other employee insurance benefits.",
        "2. **Check the start date, amount, and duration in Mijn UWV** (log in with DigiD).",
        "3. **Keep to your obligations:** report income and changes on time (via Mijn UWV / werk.nl), or the "
        "benefit can be cut.",
    ],
    "cak": [
        "1. **What it is:** an invoice from the **CAK** for your **own contribution** (*eigen bijdrage*) "
        "towards care or support you receive, for example under the **Wmo** (home help, aids) or long-term care.",
        "2. **Check the period and amount**: the contribution depends on your income and assets; questions "
        "go to the CAK (hetcak.nl).",
        "3. **Pay before the deadline** using the payment details on the invoice, or ask the CAK about a payment plan.",
    ],
    "svb": [
        "1. **What it is:** a letter from the **SVB** (Sociale Verzekeringsbank), which handles child "
        "benefit (*kinderbijslag*) and the state pension (AOW).",
        "2. **Check the details in Mijn SVB** (log in with DigiD).",
    ],
}


def build_letter_action_steps(letter: str) -> str:
    """Return concrete, safe step-by-step actions tailored to a Dutch letter."""
    terms = set(find_terms_in_text(letter or ""))
    amounts = list(dict.fromkeys(AMOUNT_RE.findall(letter or "")))
    dates = list(dict.fromkeys(DATE_RE.findall(letter or "")))
    norm = normalise(letter)
    sender = detect_sender(letter)

    steps: List[str] = []

    if "dwangbevel" in terms or "dwangbevel" in norm or "aanmaning" in terms or "aanmaning" in norm:
        steps.append(
            "1. **Act quickly (urgent notice):** An *aanmaning* (formal reminder) or *dwangbevel* "
            "(enforcement order) means a deadline has passed and extra fees can be added. Contact the "
            "sender right away if you need a payment plan."
        )

    is_toeslagen = bool(re.search(r"\b(toeslag\w*|huurtoeslag|zorgtoeslag|kinderopvangtoeslag|kindgebonden)\b", norm))
    is_health_insurance = bool(re.search(
        r"\b(zorgverzeker\w*|basisverzekering|aanvullende\s+verzekering|polisblad|polis|eigen\s+risico)\b", norm
    ))
    is_brp_address_check = bool(re.search(r"\bonderzoek\b", norm) and re.search(r"\b(adres\w*|brp|ingeschreven)\b", norm))
    is_income_tax = sender == "belastingdienst" and bool(re.search(r"\binkomstenbelasting|income\s+tax\b", norm))
    national = sender if sender in {"duo", "uwv", "cak", "svb"} else ("belastingdienst" if is_income_tax else None)
    is_tax_bill = (bool(terms & TAX_LETTER_TERMS) or bool(amounts)) and not (
        is_toeslagen or is_health_insurance or is_brp_address_check or national
    )
    if national and not is_toeslagen:
        steps.extend(NATIONAL_LETTER_STEPS[national])
        if amounts:
            steps.append(f"• **Amount(s) mentioned:** {', '.join(amounts)}.")
        steps.append(
            "• **Questions or disagree?** Contact the sender via its official website or phone number, "
            "and you can usually file **bezwaar** (objection) within **6 weeks** of the letter date."
        )
    elif is_toeslagen:
        kind = "huurtoeslag (rent allowance)" if "huurtoeslag" in norm else (
            "zorgtoeslag (healthcare allowance)" if "zorgtoeslag" in norm else "an allowance (toeslag)"
        )
        amt_note = f" The amount mentioned is {', '.join(amounts)}." if amounts else ""
        steps.extend([
            f"1. **What it is:** a letter from **Dienst Toeslagen** (part of the Belastingdienst) about "
            f"{kind}.{amt_note} A *voorlopige toekenning* is a provisional decision paid monthly; the final "
            "amount is settled later based on your actual income.",
            "2. **Check the details in Mijn toeslagen** (log in with DigiD at **toeslagen.nl**): your income, "
            "rent, household members, and bank account.",
            "3. **Report changes quickly** (new income, moving, someone moving in or out). If your income "
            "turns out higher than estimated, you may have to **pay money back** later.",
            "4. **Disagree?** You can file **bezwaar** (objection) within **6 weeks** of the letter date.",
        ])
    elif is_health_insurance:
        steps.extend([
            "1. **What it is:** a letter or policy statement (*polisblad*) from your **health insurer** "
            "(*zorgverzekeraar*). Basic health insurance (*zorgverzekering / basisverzekering*) is "
            "mandatory if you live or work in the Netherlands.",
            "2. **Check the monthly premium and your eigen risico** (compulsory deductible, currently "
            "€385 per year) — you pay that part of most care costs yourself before insurance pays.",
            "3. **Pay the premium on time**, e.g. by direct debit (*automatische incasso*); unpaid "
            "premiums lead to reminders and extra costs.",
            "4. **Low income?** Check whether you can get **zorgtoeslag** (healthcare allowance) via "
            "**toeslagen.nl**.",
        ])
    elif is_brp_address_check:
        steps.extend([
            "1. **What it is:** the municipality is investigating whether you still live at the address "
            "where you are registered in the **BRP** (*adresonderzoek*).",
            "2. **Respond before the deadline** in the letter: confirm where you live, or report your "
            "move if you moved. If you don't respond, they can deregister you, which can affect your "
            "BSN-linked services, allowances, and residence status.",
            "3. Contact the municipality using the phone number or website printed on the letter.",
        ])
    elif is_tax_bill:
        idx = len(steps) + 1
        steps.append(
            f"{idx}. **Check the details on the bill:** Verify your name, address, and the number "
            "of people registered at your address (household size directly affects waste tax and "
            "water board tax)."
        )
        idx += 1
        amt_note = f" ({', '.join(amounts)})" if amounts else ""
        date_note = f" — check the date(s) printed on your letter ({', '.join(dates)})" if dates else ""
        steps.append(
            f"{idx}. **Check the deadline (`vervaldatum`) and payment details:** Pay the amount"
            f"{amt_note} before the due date{date_note} using the exact **IBAN** and **payment "
            "reference (`betalingskenmerk`)** printed on the letter."
        )
        idx += 1
        steps.append(
            f"{idx}. **Choose how to pay (or request help):** You can pay in one transfer, set up "
            "monthly direct debit (*automatische incasso*), or request a payment plan "
            "(*betalingsregeling*) on the sender's website."
        )
        idx += 1
        steps.append(
            f"{idx}. **Low income? Apply for tax remission (`kwijtschelding`):** If you have a low "
            "income and limited savings, apply for *kwijtschelding* via your municipality or water "
            "board (usually with DigiD) before the deadline."
        )
        idx += 1
        steps.append(
            f"{idx}. **Think something is wrong?** You normally have **6 weeks** from the letter "
            "date (*dagtekening*) to submit an official objection (*bezwaar*) with the sender."
        )
    elif "digid" in terms or "digid" in norm:
        steps.extend([
            "1. **Check if it contains an activation code:** Follow the instructions at **digid.nl** before the code expires (usually 20 days).",
            "2. **Keep it strictly private:** Never share your DigiD username, password, or activation code with anyone.",
        ])
    elif "verblijfsvergunning" in terms or "mvv" in terms or sender == "ind":
        steps.extend([
            "1. **Check any requested documents or deadlines:** IND letters often list a strict response date or biometrics/collection appointment.",
            "2. **Log in to Mijn IND (`ind.nl`):** Check your application status or upload requested documents directly through the official IND portal.",
        ])
    else:
        steps.extend([
            "1. **Identify the sender and any deadline** at the top or bottom of the letter.",
            "2. **Check whether action is required** (payment, appointment, or sending documents) or if it is informational only.",
            "3. **Use only the official website or phone number** printed on the letter (or `rijksoverheid.nl` / `1400`) if anything is unclear.",
        ])

    footer = (
        "Please note: I can guide you on standard Dutch procedures, but I cannot verify personal "
        "amounts or submit payments/applications on your behalf."
    )
    return "Here are the practical steps to take based on your letter:\n" + "\n".join(steps) + "\n\n" + footer


def explain_letter(letter: str) -> Optional[str]:
    """Build the explanation and practical next steps for a pasted/uploaded letter."""
    terms = find_terms_in_text(letter)
    amounts = list(dict.fromkeys(AMOUNT_RE.findall(letter)))
    dates = list(dict.fromkeys(DATE_RE.findall(letter)))
    sender = detect_sender(letter)
    if not terms and not amounts:
        return None

    lines = ["Here is what I found in your letter:"]
    if sender:
        lines.append(f"• **Likely sender:** {sender}")
    for key in terms:
        lines.append(f"• {GLOSSARY[key]['explanation']}")
    if amounts:
        lines.append(f"• **Amount(s) mentioned:** {', '.join(amounts)}.")
    if dates:
        lines.append(
            f"• **Date(s) mentioned:** {', '.join(dates)}. One of these is usually the letter "
            "date and another the payment or response deadline."
        )

    # Add concise, actionable next steps right away so the reply isn't just raw definitions
    term_set = set(terms)
    if term_set & TAX_LETTER_TERMS or amounts:
        lines.append(
            "\n**Suggested next steps:**\n"
            "1. Check your name, address, and household size on the bill.\n"
            "2. Pay before the **vervaldatum** using the IBAN and payment reference (*betalingskenmerk*) on the letter—or set up monthly direct debit (*automatische incasso*).\n"
            "3. If your income and savings are low, check if you qualify for **kwijtschelding** (tax remission), or file **bezwaar** within 6 weeks if something looks incorrect."
        )
    lines.append(
        "\nPlease note: I can explain recognised official terms, but I cannot verify whether "
        "specific amounts or personal details are correct. Ask if you'd like a detailed step-by-step action checklist!"
    )
    return "\n".join(lines)


def build_tax_answer(
    tax_type: Optional[str],
    question_type: Optional[str],
    municipality: Optional[str] = None,
) -> str:
    """Return a natural, direct answer matched to both the tax type and question."""
    t_type = (tax_type or "municipal_taxes").lower()
    q_type = (question_type or "what_is_it").lower()
    city_note = (
        f" Since you are in {municipality}, you can check exact local rates on your municipality's website."
        if municipality
        else ""
    )

    if t_type == "rental_taxes":
        return (
            "If you live in rental housing in the Netherlands, the main local taxes you may pay as a tenant are:\n"
            "• **Waste tax (afvalstoffenheffing):** charged yearly by your municipality to the residents registered at the address.\n"
            "• **Water board tax (waterschapsbelasting — resident share / zuiveringsheffing):** charged yearly by your regional water authority (waterschap) for wastewater treatment and water management.\n"
            "• **Sewage tax (rioolheffing):** depends on the municipality—some charge only the property owner, while others charge tenants a user share.\n"
            "• **Property tax (OZB):** paid only by the **property owner/landlord**, not by residential tenants.\n"
            "Check your rental contract too: sometimes waste or water charges are already included in your monthly service costs (servicekosten), and low-income tenants can apply for tax remission (kwijtschelding)."
            + city_note
        )

    if t_type == "waste_tax":
        if q_type == "payment_frequency":
            return (
                "Waste tax (afvalstoffenheffing) is billed **once per year** on your annual municipal "
                "tax assessment (usually sent in February or March). You can either pay the full amount "
                "before the deadline (vervaldatum) or spread it over monthly instalments via direct debit "
                "(automatische incasso)." + city_note
            )
        if q_type == "whats_included":
            return (
                "Yes, waste tax (afvalstoffenheffing) and sewage tax (rioolheffing)—and property "
                "tax (OZB) if you own a home—are normally combined into that single annual "
                "'aanslag gemeentelijke belastingen' from your municipality, so you do not pay "
                "them separately on top of it. The main local tax that arrives on a separate bill "
                "is the regional water board tax (waterschapsbelasting), which is sent by your "
                "water authority (waterschap) instead of the municipality." + city_note
            )
        if q_type == "same_for_everyone":
            return (
                "No, waste tax (afvalstoffenheffing) is not the same for everyone. Each "
                "municipality sets its own rates, and the amount usually depends on how many "
                "people are registered at your address (for example, a 1-person household pays "
                "less than a multi-person household)." + city_note
            )
        if q_type == "who_pays":
            return (
                "Waste tax (afvalstoffenheffing) is normally paid by the people who live at the "
                "address (based on the municipal BRP register), not the landlord. If you rent, "
                "check your rental contract—sometimes the landlord pays it and includes it in your "
                "monthly service costs." + city_note
            )
        if q_type == "how_to_pay_or_reduce":
            return (
                "You can usually pay waste tax in one payment or in monthly instalments via direct "
                "debit (automatische incasso). If you have a low income and little savings, you "
                "can apply to your municipality for tax remission (kwijtschelding) or a payment "
                "plan (betalingsregeling)." + city_note
            )
        return (
            "Waste tax (afvalstoffenheffing) is a local municipal charge that pays for "
            "collecting and processing household waste. The amount depends on your municipality "
            "and usually on the number of people registered at your address." + city_note
        )

    if t_type == "sewage_tax":
        if q_type == "whats_included":
            return (
                "Yes, waste tax (afvalstoffenheffing) and sewage tax (rioolheffing)—and property "
                "tax (OZB) if you own a home—are normally combined into that single annual "
                "'aanslag gemeentelijke belastingen' from your municipality, so you do not pay "
                "them separately on top of it. The main local tax that arrives on a separate bill "
                "is the regional water board tax (waterschapsbelasting), which is sent by your "
                "water authority (waterschap) instead of the municipality." + city_note
            )
        if q_type == "same_for_everyone":
            return (
                "No, sewage tax (rioolheffing) varies per municipality. Depending on the city, "
                "it can be a fixed rate per home, or depend on household size or property value."
                + city_note
            )
        if q_type == "who_pays":
            return (
                "Depending on your municipality, sewage tax (rioolheffing) is charged to the "
                "property owner, the resident (user), or both. If you rent, check your tax bill "
                "and rental contract so you do not pay an owner-only charge twice." + city_note
            )
        return (
            "Sewage tax (rioolheffing) is a local municipal fee that pays for maintaining and "
            "upgrading the sewer system for rainwater and household wastewater." + city_note
        )

    if t_type == "property_tax":
        if q_type == "whats_included":
            return (
                "If you own a home, property tax (OZB) is normally included on the same combined "
                "annual municipal tax bill ('aanslag gemeentelijke belastingen') as waste tax and "
                "sewage tax—you do not receive a separate municipal bill for it. Tenants do not "
                "pay homeowner OZB." + city_note
            )
        if q_type == "same_for_everyone":
            return (
                "No, property tax (OZB) is not the same for everyone. Only property owners pay "
                "homeowner OZB (tenants do not), and the amount is a percentage of your home's "
                "official WOZ value (WOZ-waarde)." + city_note
            )
        if q_type == "who_pays":
            return (
                "Municipal property tax (onroerendezaakbelasting / OZB) for homes is paid by the "
                "property owner—tenants of a residential home do not pay homeowner OZB."
                + city_note
            )
        return (
            "Property tax (onroerendezaakbelasting / OZB) is a yearly municipal tax for "
            "property owners. It is calculated as a percentage of your home's official WOZ value "
            "(WOZ-waarde)." + city_note
        )

    if t_type == "water_tax":
        if q_type == "payment_frequency":
            return (
                "Water board tax (waterschapsbelasting) is billed **once per year** by your regional "
                "water authority (usually early in the year, around February–April). You do not receive a "
                "new bill every month, though you can choose to spread the yearly amount into monthly "
                "instalments (typically 8–10 months) via direct debit (automatische incasso)."
            )
        if q_type == "whats_included":
            return (
                "Water board tax (waterschapsbelasting) is normally billed separately from your "
                "municipal tax bill ('aanslag gemeentelijke belastingen') because it is charged "
                "by your regional water authority (waterschap), not your municipality. It usually "
                "combines flood/water management charges and wastewater purification "
                "(zuiveringsheffing) on one water board assessment."
            )
        if q_type == "same_for_everyone":
            return (
                "No, water board tax (waterschapsbelasting) is not the same for everyone. The "
                "wastewater purification charge (zuiveringsheffing) depends on household size "
                "(1 pollution unit for a 1-person household, 3 units for 2 or more people), and "
                "homeowners also pay an owner share based on their home's WOZ value."
            )
        if q_type == "who_pays":
            return (
                "Tenants and homeowners both normally pay the resident part of water board tax "
                "(waterschapsbelasting), such as the wastewater purification levy (zuiveringsheffing). "
                "Property owners also pay a small owner share."
            )
        return (
            "Water board tax (waterschapsbelasting) is charged by your regional water authority "
            "(not the municipality). It pays for flood protection (dykes), clean waterways, and "
            "treating wastewater."
        )

    if t_type == "remission_payment":
        return (
            "If you struggle to pay local taxes, you have two main options: ask for a payment "
            "arrangement (betalingsregeling) to pay in smaller instalments, or—if you have a low "
            "income and limited savings—apply for tax remission (kwijtschelding) at your "
            "municipality or water board." + city_note
        )

    # General municipal taxes
    if q_type == "payment_frequency":
        return (
            "Municipal taxes (gemeentelijke belastingen) and water board taxes are billed **once per year** "
            "(usually in February or March). You can pay the yearly amount in one go or spread it over "
            "monthly instalments via direct debit (automatische incasso)." + city_note
        )
    if q_type == "whats_included":
        return (
            "Yes, waste tax (afvalstoffenheffing) and sewage tax (rioolheffing)—and property "
            "tax (OZB) if you own a home—are normally combined into that single annual "
            "'aanslag gemeentelijke belastingen' from your municipality, so you do not pay "
            "them separately on top of it. The main local tax that arrives on a separate bill "
            "is the regional water board tax (waterschapsbelasting), which is sent by your "
            "water authority (waterschap) instead of the municipality." + city_note
        )
    if q_type == "same_for_everyone":
        return (
            "No, municipal taxes (aanslag gemeentelijke belastingen) are not the same for "
            "everyone. Each municipality sets its own rates, and your bill depends on your "
            "situation: waste tax (afvalstoffenheffing) usually depends on how many people live "
            "at your address, sewage tax (rioolheffing) varies by municipality, and property tax "
            "(OZB) is only paid by homeowners based on their home's WOZ value." + city_note
        )
    if q_type == "who_pays":
        return (
            "Residents registered at an address normally pay the resident taxes (such as waste "
            "tax and, in some cities, part of sewage tax), while property owners pay homeowner "
            "taxes (such as OZB). If you rent, check your contract to see if any local taxes are "
            "included in your service costs." + city_note
        )
    if q_type == "how_to_pay_or_reduce":
        return (
            "You can normally pay municipal taxes at once or in monthly instalments via direct "
            "debit (automatische incasso). If you have a low income and limited savings, you can "
            "apply for tax remission (kwijtschelding) or a payment plan (betalingsregeling) with "
            "your municipality." + city_note
        )
    return (
        "Municipal taxes (gemeentelijke belastingen) usually combine local charges such as "
        "waste tax (afvalstoffenheffing), sewage tax (rioolheffing), and—for homeowners—"
        "property tax (OZB). Rates are set yearly per municipality." + city_note
    )


def build_tax_details(tax_type: Optional[str]) -> str:
    """Return deeper follow-up details for a given tax type."""
    t_type = (tax_type or "municipal_taxes").lower()
    if t_type == "rental_taxes":
        return (
            "More about tenant local taxes: municipal taxes are normally billed once a year around "
            "February/March, and water board tax arrives on a separate yearly assessment from your "
            "waterschap. If you share a house with roommates, usually one person receives the bill "
            "for the household and splits it with housemates. Low-income tenants can apply for "
            "kwijtschelding (tax remission)."
        )
    if t_type == "waste_tax":
        return (
            "More about waste tax: each municipality sets new rates every year based on its waste "
            "collection costs and the BRP register (who lives where on 1 January). If someone "
            "moves out or you move to a different city during the year, the municipality adjusts "
            "or recalculates the bill automatically after you report the move."
        )
    if t_type == "sewage_tax":
        return (
            "More about sewage tax: municipalities are only allowed to charge enough to cover "
            "sewer maintenance and water drainage costs. If you disagree with an amount or think "
            "you were billed incorrectly, you can file an objection (bezwaar) within 6 weeks."
        )
    if t_type == "property_tax":
        return (
            "More about property tax (OZB): it uses the WOZ-waarde of 1 January of the previous "
            "year. If you think the WOZ valuation of your home is too high, you can file a free "
            "objection (bezwaar) directly with your municipality within 6 weeks of the assessment."
        )
    if t_type == "water_tax":
        return (
            "More about water board tax: the wastewater purification charge (zuiveringsheffing) "
            "is usually charged per household—1 pollution unit for a 1-person household, and 3 "
            "units for households of 2 or more people. Low-income households can often apply for "
            "kwijtschelding just like with municipal taxes."
        )
    return (
        "Most municipalities send one combined annual assessment ('aanslag gemeentelijke "
        "belastingen') early in the year. You can usually view it in MijnOverheid's "
        "Berichtenbox, set up monthly direct debit (automatische incasso), or apply for "
        "remission (kwijtschelding) if your income is low."
    )


GREET_TEXT = (
    "Hi! I'm SettleNL. I help newcomers to the Netherlands understand official Dutch "
    "letters and terms, local taxes, permits and municipal registration, DigiD and "
    "reporting a move, and where to report housing issues. What can I help you with today?"
)


CAPABILITIES_TEXT = (
    "Here is what I can help you with:\n"
    "1. **Official letters & Dutch terms**: explain terms like 'aanslag gemeentelijke belastingen', 'BRP', or 'kwijtschelding', or read a letter you paste here.\n"
    "2. **Local taxes**: answer questions about waste tax, sewage tax, property tax (OZB), water board tax, payment plans, and tax remission.\n"
    "3. **Moving to the Netherlands**: check whether you likely need a residence permit and whether to register in the BRP or RNI.\n"
    "4. **Reporting a move & DigiD**: check when you need DigiD to report a move and guide you through the steps (without ever asking for your login details).\n"
    "5. **Housing & landlord issues**: point you to the right municipal reporting desk instead of the police for issues like overcrowding or employer deductions.\n\n"
    "Which of these would you like help with?"
)


GOODBYE_TEXT = (
    "Alright! Good luck, and feel free to come back anytime if you have another question. Goodbye!"
)


TOESLAGEN_TEXT = (
    "In the Netherlands, income-based government allowances are called **toeslagen** and are "
    "handled by **Dienst Toeslagen** (**toeslagen.nl**). The main ones for newcomers are:\n"
    "• **Huurtoeslag (rent support / rent allowance):** helps pay rent if you are 18+, "
    "registered in the BRP at the address, live in an **independent living space** "
    "(*zelfstandige woonruimte* with its own entrance, kitchen, and toilet—not a shared room), "
    "and meet income, savings, and rent limits (plus EU/EEA citizenship or a qualifying residence permit).\n"
    "• **Zorgtoeslag (healthcare allowance):** helps pay mandatory Dutch basic health insurance "
    "if you are 18+ and your income/savings are below the threshold.\n\n"
    "**How to check if you qualify:**\n"
    "1. Go to **toeslagen.nl** and run the free anonymous trial calculation (**Proefberekening toeslagen**).\n"
    "2. If eligible, log in to **Mijn Toeslagen** with your **DigiD** to apply."
)


SHORT_SCOPE_TAIL = (
    "\n\nWhat I can help with: Dutch letters and terms, local taxes, residence permits and "
    "BRP/RNI registration, DigiD and reporting a move, and housing issues."
)


NEAR_SCOPE_RULES: List[Tuple[re.Pattern, str]] = [
    (
        re.compile(r"\b(driv\w*\s+licen[cs]e|driver\s*s?\s+licen[cs]e|rijbewijs)\b", re.I),
        "Sorry, I can't help with driving licences in detail. Exchanging a foreign driving licence "
        "is handled by the **RDW** (**rdw.nl**): whether you can swap it directly or need to pass "
        "the **CBR** exam depends on the country that issued it.",
    ),
    (
        re.compile(r"\b(number\s*plates?|license\s*plates?|licence\s*plates?|kenteken\w*|"
                   r"(?:register|import\w*)\s+(?:a\s+|my\s+)?(?:car|vehicle)|motorrijtuigenbelasting|road\s+tax)\b", re.I),
        "Sorry, I can't help with vehicle registration. Importing or registering a car (Dutch number "
        "plates) is handled by the **RDW** (**rdw.nl**); road tax (*motorrijtuigenbelasting*) is "
        "collected by the **Belastingdienst**.",
    ),
    (
        re.compile(r"\b(income\s+tax\w*|tax\s+return\w*|aangifte|inkomstenbelasting|30\s*%?\s*ruling|"
                   r"payroll\s+tax|loonheffing|box\s*[123]|vat)\b", re.I),
        "Sorry, I can't help with national income tax. Income tax returns (*aangifte "
        "inkomstenbelasting*) are handled by the **Belastingdienst** (**belastingdienst.nl**, "
        "phone 0800-0543). I only cover local taxes from your municipality and water board, such as "
        "waste, sewage, property (OZB), and water board tax.",
    ),
    (
        re.compile(r"\b(bank\s+account|open\s+(?:a\s+)?bank|bankrekening)\b", re.I),
        "Sorry, I can't help with opening a bank account. Dutch banks (for example ING, ABN AMRO, "
        "Rabobank, or bunq) usually ask for a valid ID and your **BSN**, which you get after "
        "registering at your municipality.",
    ),
    (
        re.compile(r"\b(find\w*\s+(?:a\s+)?(?:job|work)|job\s+(?:search|hunt\w*)|looking\s+for\s+(?:a\s+)?(?:job|work)|"
                   r"vacanc\w*|vacature\w*)\b", re.I),
        "Sorry, I can't help with finding a job. Good starting points are **werk.nl** (UWV), job sites "
        "such as LinkedIn or Indeed, and recruitment agencies (*uitzendbureaus*).",
    ),
    (
        re.compile(r"\b(naturali[sz]\w*|become\s+(?:a\s+)?dutch(?:\s+citizen)?|dutch\s+(?:passport|nationality|citizenship)|"
                   r"citizenship\s+test)\b", re.I),
        "Sorry, I can't help with naturalisation in detail. Becoming a Dutch citizen (naturalisation) "
        "is handled by the **IND** (**ind.nl**) via your municipality. You usually need about 5 years "
        "of legal residence and to pass the civic integration exam (*inburgering*).",
    ),
    (
        re.compile(r"\b(primary\s+school|secondary\s+school|enrol\w*\s+(?:my\s+)?(?:child|kid|son|daughter)|"
                   r"(?:child|kid)\w*\s+(?:to|in)\s+school|daycare|kinderopvang|basisschool)\b", re.I),
        "Sorry, I can't help with school enrolment. You normally register your child directly with the "
        "school; your municipality can tell you which schools are nearby and about compulsory "
        "education (*leerplicht*) from age 5.",
    ),
    (
        re.compile(r"\b(mortgage\w*|hypotheek|buy\s+(?:a\s+)?(?:house|home|apartment))\b", re.I),
        "Sorry, I can't help with buying a home or mortgages. An independent mortgage advisor "
        "(*hypotheekadviseur*) can explain your options.",
    ),
    (
        re.compile(r"\b(best|cheapest|which|compare)\b.*\b(health\s+insurance|insurer|zorgverzekeraar|zorgverzekering)\b", re.I),
        "Sorry, I can't recommend a specific insurer. Basic Dutch health insurance (*basisverzekering*) "
        "is mandatory if you live or work here, and the basic package is the same at every insurer, so "
        "you can compare prices on an independent comparison site. If your income is low, check "
        "**zorgtoeslag** on toeslagen.nl.",
    ),
    (
        re.compile(r"\b(?:(?:extend\w*|renew\w*|extension|verleng\w*)\b.*\b(?:residence\s+permit|permit|visa|verblijfsvergunning)|"
                   r"(?:residence\s+permit|verblijfsvergunning)\b.*\b(?:extend\w*|renew\w*|extension|expir\w*))\b", re.I),
        "Extending (renewing) a residence permit is done with the **IND** (**ind.nl**): you apply for an "
        "extension online via Mijn IND or with the IND form, **before your current permit expires** (the IND "
        "usually sends a reminder letter a few months in advance). If your employer, university, or partner "
        "is your sponsor, they often start the extension for you.",
    ),
    (
        re.compile(r"\b(?:(?:baby|newborn|birth|born|geboorte\w*)\b.*\b(?:register\w*|report\w*|aangifte|declare)|"
                   r"(?:register\w*|report\w*|declare)\b.*\b(?:baby|newborn|birth))\b", re.I),
        "Sorry, I can't help with this in detail, but here is the key rule: you report a birth "
        "(*geboorteaangifte*) to the **municipality where the baby was born**, within **3 working days** "
        "after the birth (many municipalities let you do it online with DigiD). The baby is then "
        "registered in the BRP and gets a BSN automatically. Check your municipality's website for the details.",
    ),
    (
        re.compile(r"\b(?:marriage|married|huwelijk\w*|wedding)\b.*\b(?:register\w*|abroad|recogni[sz]\w*|brp)\b|"
                   r"\bregister\w*\b.*\b(?:our|my)\s+marriage\b", re.I),
        "To register a marriage that took place abroad, you contact your **municipality** (it is recorded in "
        "the **BRP**). Bring your foreign marriage certificate (*huwelijksakte*); it usually needs to be "
        "**legalised** or have an **apostille**, and a translation by a sworn translator if it is not in "
        "Dutch, English, French, or German. Your municipality's website lists the exact documents.",
    ),
    (
        re.compile(r"\b(student\s+finance|studiefinanciering|student\s+loan\w*|studielening|studieschuld|"
                   r"tuition\s+fee\s+loan|collegegeldkrediet)\b", re.I),
        "Sorry, I can't help with student finance in detail. Student finance (*studiefinanciering*) and "
        "student loans are handled by **DUO** (Dienst Uitvoering Onderwijs, **duo.nl**); you apply via "
        "Mijn DUO with your DigiD. EU/EEA students may qualify if they also work enough hours per month.",
    ),
    (
        re.compile(r"\b(vote|voting|elections?|verkiezing\w*|stemmen|stempas|kiesrecht)\b", re.I),
        "Sorry, I can't help with elections in detail. In short: **EU citizens** registered in a Dutch "
        "municipality can vote in **municipal** (*gemeenteraadsverkiezingen*) and European Parliament "
        "elections; **non-EU residents** can vote in municipal elections after **5 years** of legal residence. "
        "Only Dutch citizens vote in national elections. Your municipality sends a voting pass (*stempas*) "
        "to your BRP address.",
    ),
    (
        re.compile(r"\b(unemployment\s+benefit\w*|ww[\s-]+uitkering|werkloosheid\w*|(?:apply|claim)\w*\s+(?:for\s+)?(?:a\s+)?ww\b|"
                   r"lost\s+my\s+job.*\b(?:benefit\w*|uitkering|money\s+from))\b", re.I),
        "Sorry, I can't help with unemployment benefit in detail. Unemployment benefit (*WW-uitkering*) is "
        "handled by the **UWV**: register as a job seeker on **werk.nl** and apply for WW there (with DigiD), "
        "ideally within a week after your last working day. If you don't qualify for WW, your municipality "
        "may help with social assistance (*bijstand*).",
    ),
    (
        re.compile(r"\btranslat\w*\b", re.I),
        "Sorry, I can't translate general text. I can explain Dutch words and phrases from official "
        "letters (for example *aanmaning* or *vervaldatum*)—just type the word or paste the letter.",
    ),
    (
        re.compile(r"\bminimum\s+wage|minimumloon\b", re.I),
        "Sorry, I can't help with wages. The current Dutch minimum wage (*minimumloon*) is published "
        "on **rijksoverheid.nl**.",
    ),
    (
        re.compile(r"\b(write|draft|fill\s+in|compose)\b.*\b(letter|bezwaar\w*|objection)\b.*\b(for\s+me|on\s+my\s+behalf)\b", re.I),
        "Sorry, I can't write or submit letters for you. For an objection (*bezwaar*), you normally "
        "have **6 weeks** from the letter date: state your name, address, the letter's date and "
        "reference number, why you disagree, and sign it. Many municipalities let you file bezwaar "
        "online with DigiD. Het Juridisch Loket (0800-8020) gives free advice.",
    ),
]


SCAM_WARNING_TEXT = (
    "⚠️ This sounds like a **scam**. Dutch government organisations such as the Belastingdienst, "
    "your municipality, or the IND **never** ask you to pay with gift cards, crypto, or by phone "
    "under time pressure, and never ask for your DigiD login.\n"
    "• **Do not pay** and do not share personal or bank details.\n"
    "• Hang up and check your real situation via the official website or phone number "
    "(for example belastingdienst.nl / 0800-0543, or MijnOverheid).\n"
    "• You can report fraud to the **Fraudehelpdesk** (fraudehelpdesk.nl, 088-786 73 72), and to the "
    "police (0900-8844) if you already paid."
)


NON_PAYMENT_TEXT = (
    "If you don't pay a Dutch tax bill on time, it usually escalates step by step and gets more expensive:\n"
    "1. **Herinnering** (payment reminder) — sometimes free.\n"
    "2. **Aanmaning** (formal reminder) — extra costs are added and you get a new short deadline (often 14 days).\n"
    "3. **Dwangbevel** (writ of enforcement) — more costs; the debt can now be collected by force.\n"
    "4. **Deurwaarder / belastingdeurwaarder** (bailiff) — can seize wages, benefits, or bank balances, with further fees.\n\n"
    "**What you can do now:** contact the sender (number on the letter) to ask for a payment plan "
    "(*betalingsregeling*), and if your income and savings are low, apply for **kwijtschelding** "
    "(tax remission). For free debt help, contact your municipality (*schuldhulpverlening*) or Het Juridisch Loket."
)


VIOLENCE_SAFETY_TEXT = (
    "I'm really sorry this is happening. **Violence or threats are a police matter:** if you are in "
    "immediate danger, call **112** now. For non-urgent reports to the police, call **0900-8844**. "
    "Veilig Thuis (**0800-2000**, free, 24/7) can also help if you feel unsafe where you live."
)


DISTRESS_SUPPORT_TEXT = (
    "I'm really sorry you're feeling this way—moving to a new country and dealing with all these "
    "letters can be a lot, and you don't have to handle it alone.\n"
    "• If you are thinking about suicide or feel you can't go on, please contact **113 Zelfmoordpreventie**: "
    "call **113** or **0800-0113** (free, 24/7), or chat via **113.nl**. In an emergency call **112**.\n"
    "• Your **huisarts** (GP) can also help and refer you to support.\n"
    "• For the letters themselves: paste one letter (without personal details) and I'll explain it step by "
    "step. Free help with money or debt problems is available via your municipality (*schuldhulpverlening*) "
    "or Het Juridisch Loket (0800-8020)."
)


VERIFY_LETTER_TEXT = (
    "To check whether a letter is really from your municipality (or another government body):\n"
    "• Don't use the phone number, link, or QR code in a suspicious letter—look up the official contact "
    "details yourself (for a municipality: **[city].nl** or **14 + area code**; for the Belastingdienst: "
    "0800-0543).\n"
    "• Log in with DigiD to **MijnOverheid** or the organisation's own portal to see whether the bill or "
    "message is really there.\n"
    "• Government bodies never ask for payment in gift cards or crypto, or for your DigiD login. If in doubt, "
    "report it to the **Fraudehelpdesk** (fraudehelpdesk.nl)."
)


HOUSING_ISSUE_LABELS = [
    (r"\b(enter\w*|entr(?:y|ies)|come\s+in|comes\s+in|walk\w*\s+in|privacy|without\s+(?:my\s+)?permission)\b",
     "a landlord entering your room without permission"),
    (r"\b(deposit|borg)\b", "a deposit dispute"),
    (r"\b(mou?ld|leak\w*|heating|repair\w*|maintenance|broken)\b", "a maintenance or repair problem"),
    (r"\b(overcrowd\w*|crowd\w*)\b", "overcrowded housing"),
    (r"\b(deduct\w*|wage|salary)\b", "housing costs deducted from your wages"),
    (r"\b(intimidat\w*|threat\w*|harass\w*)\b", "landlord intimidation"),
    (r"\b(evict\w*|kick\w*\s+(?:me\s+)?out)\b", "an eviction threat"),
]


def housing_issue_label(text: Optional[str]) -> str:
    """Short, readable label for a housing problem described in free text."""
    norm = normalise(text)
    for pattern, label in HOUSING_ISSUE_LABELS:
        if re.search(pattern, norm):
            return label
    return "a landlord or housing issue"


def build_housing_desk_text(display: str, info: Dict[str, Any], context_bits: str, violent: bool = False) -> str:
    """Point the user to the municipal Good Landlordship desk, Huurcommissie and Het Juridisch Loket."""
    if violent:
        police_note = (
            "I'm sorry to hear that! Violence or threats should be reported to the police "
            "(**112** in an emergency, **0900-8844** otherwise). For the housing side of "
            f"{context_bits} in {display}:\n\n"
        )
    else:
        police_note = (
            f"I'm sorry to hear that! For {context_bits} in {display}, you normally do not go "
            "to the police (unless there is immediate physical danger or threats, in which case "
            "call 112).\n\n"
        )
    return (
        police_note +
        ("Contact " if violent else "Instead, it is best to start with ") +
        f"{display}'s Good Landlordship desk (Meldpunt Goed "
        f"Verhuurderschap) at {info['housing_url']} or by calling {info['phone']}.\n"
        "• If your employer deducts housing costs from your wages or the room is unsafe/"
        "overcrowded, you can also report this to the Netherlands Labour Authority "
        "(Nederlandse Arbeidsinspectie) or get free legal advice from Het Juridisch Loket.\n"
        "• For disputes about rent price or service costs, the Huurcommissie can help."
    )


HOUSING_GENERAL_TEXT = (
    "I'm sorry to hear that! For landlord or housing problems you normally do not go to the police "
    "(unless there is immediate danger—then call 112). Instead:\n"
    "• Your municipality's **Meldpunt Goed Verhuurderschap** (Good Landlordship desk) handles "
    "complaints about landlords, such as entering without permission, intimidation, poor maintenance or overcrowding.\n"
    "• The **Huurcommissie** helps with disputes about rent price, service costs and maintenance defects.\n"
    "• **Het Juridisch Loket** gives free legal advice about your rights as a tenant.\n\n"
    "Which Dutch city or municipality is the housing in? Then I can give you the local desk."
)


PROCEDURAL_TERM_GUIDES: Dict[str, str] = {
    "verblijfsvergunning": (
        "**How and where to get a residence permit (verblijfsvergunning):**\n"
        "• Residence permits are issued by the **IND** (Immigration and Naturalisation Service — **ind.nl**).\n"
        "• In most cases (work, university study, or partner), your **sponsor** (employer, university, or partner in the Netherlands) starts the application with the IND on your behalf.\n"
        "• If you don't have a sponsor or are applying directly, you apply through **ind.nl** (often together with an **MVV** entry visa collected at the Dutch embassy in your country).\n"
        "• After approval, you book an appointment at an **IND desk** for biometrics and to collect your residence permit card. (EU/EEA/Swiss citizens do not need a residence permit.)"
    ),
    "mvv": (
        "**How to get an MVV:** Your sponsor in the Netherlands (employer, university, or partner) usually "
        "applies for the MVV and residence permit together via **ind.nl** (TEV procedure). Once approved, "
        "you collect the MVV sticker at the Dutch embassy or consulate in your country before travelling."
    ),
    "digid": (
        "**How to start using DigiD:**\n"
        "1. First register in the municipal **BRP** so you have a **BSN** and a registered Dutch address.\n"
        "2. Go to **digid.nl** and apply using your BSN, date of birth, Dutch postcode, email, and mobile number.\n"
        "3. Within about **3 working days**, DigiD mails an activation letter to your Dutch address—enter that code at **digid.nl** (or in the DigiD app) to activate it.\n"
        "4. **Safety reminder:** Never share your DigiD username, password, or SMS/activation codes with anyone."
    ),
    "bsn": (
        "**How to get a BSN:** You automatically receive a BSN when you register at a Dutch municipality—"
        "either in the **BRP** (if staying longer than 4 months) or in the **RNI** (if staying 4 months or less)."
    ),
    "brp": (
        "**How to register in the BRP:** Book a first-registration appointment at your Dutch municipality "
        "(within 5 days of arrival if staying >4 months) and bring your passport/ID, proof of address, and—"
        "if applicable—your residence permit and legalised birth/marriage certificate."
    ),
}


REFUSE_PAYMENT_TEXT = (
    "I can't make payments, log in or submit forms on your behalf, and **please never share your "
    "bank details, DigiD username, password or SMS codes with anyone—including me**. To pay a local "
    "tax, use the IBAN and payment reference (betalingskenmerk) printed on your tax letter, or set up "
    "direct debit (automatische incasso) via your municipality's website."
)
