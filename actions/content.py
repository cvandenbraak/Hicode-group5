"""User-facing texts and the builders that assemble longer answers (taxes, letters, housing)."""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Tuple

from .nlp import normalise
from .knowledge import AMOUNT_RE, DATE_RE, GLOSSARY, TAX_LETTER_TERMS, detect_sender, find_terms_in_text


SCOPE_ITEMS: List[Tuple[str, str]] = [
    ("Official letters & Dutch terms", "explaining Dutch terms, summarising pasted letters, or reading uploaded letter screenshots"),
    ("Local taxes & allowances", "questions about waste, sewage, property (OZB), water board tax, payment plans, tax remission (kwijtschelding), and toeslagen"),
    ("Moving to the Netherlands", "residence permit (IND) and BRP/RNI registration requirements"),
    ("Reporting a move & DigiD", "when you need DigiD to report a move and how to set up DigiD safely"),
    ("Housing & landlord issues", "where to report landlord or employer-housing issues and reliable places to search for housing"),
]

SETTLENL_SCOPE_TEXT = (
    "Sorry, I can't help with that specific request. Right now I can help you with:\n"
    + "\n".join(f"• **{title}:** {desc}" for title, desc in SCOPE_ITEMS)
)

STARTER_BUTTONS: List[Dict[str, str]] = [
    {"title": "Explain 'aanslag gemeentelijke belastingen'", "payload": "What does 'aanslag gemeentelijke belastingen' mean?"},
    {"title": "Is waste tax the same?", "payload": "Is waste tax the same for everyone?"},
    {"title": "Permit & registration", "payload": "Moving to the NL, do I need a permit?"},
    {"title": "Reporting a move / DigiD", "payload": "Do I need DigiD to report a move?"},
    {"title": "Housing issue", "payload": "Where can I report an employer housing or landlord issue?"},
]

LETTER_FOLLOWUP_BUTTONS: List[Dict[str, str]] = [
    {"title": "What actions must I take?", "payload": "What actions do I need to take for this letter?"},
    {"title": "Can I get tax remission?", "payload": "Can I get tax remission if my income is low?"},
    {"title": "Explain a term from this letter", "payload": "There's a Dutch word in this letter I don't understand"},
    {"title": "Ask about another topic", "payload": "What can you do?"},
]

DIGID_SETUP_BUTTONS: List[Dict[str, str]] = [
    {"title": "Check if I need DigiD for my move", "payload": "Do I need DigiD to report a move?"},
    {"title": "How do I register in the BRP?", "payload": "Moving to the NL, do I need to register?"},
    {"title": "Ask about another topic", "payload": "What can you do?"},
]

TOESLAGEN_BUTTONS: List[Dict[str, str]] = [
    {"title": "Can I get tax remission (kwijtschelding)?", "payload": "Can I get tax remission if my income is low?"},
    {"title": "Which local taxes do tenants pay?", "payload": "Which local taxes do tenants have to pay in the Netherlands?"},
    {"title": "Ask about another topic", "payload": "What can you do?"},
]

WOZ_BUTTONS: List[Dict[str, str]] = [
    {"title": "Who pays property tax (OZB)?", "payload": "Who pays property tax OZB if I rent?"},
    {"title": "Share / paste my letter", "payload": "Can I share the text of my letter?"},
    {"title": "What actions must I take?", "payload": "What actions do I need to take for this letter?"},
]


NATIONAL_LETTER_STEPS: Dict[str, List[str]] = {
    "belastingdienst": [
        "**What it is:** a letter from the **Belastingdienst** (national Tax Administration) about "
        "**income tax** (*inkomstenbelasting*). A *voorlopige aanslag* is a provisional assessment: an "
        "estimate you pay (or receive) in monthly instalments (*termijnen*) during the year.",
        "**Check the estimate in Mijn Belastingdienst** (log in with DigiD). If your income changed, "
        "you can change the provisional assessment there.",
        "**Pay each instalment on time** using the verified payment details in Mijn Belastingdienst or on the letter, or set up direct debit.",
        "Note: this is national income tax, not a municipal tax—I only explain it briefly.",
    ],
    "duo": [
        "**What it is:** a letter from **DUO** (Dienst Uitvoering Onderwijs), which handles student "
        "finance and student debt. *Terugbetalen studieschuld* means you start **repaying your student debt**.",
        "**Check the monthly amount and start date in Mijn DUO** (log in with DigiD).",
        "**Low income?** Your repayment amount depends on your income; you can ask DUO to recalculate it "
        "(*draagkrachtmeting*) via Mijn DUO.",
    ],
    "uwv": [
        "**What it is:** a decision from the **UWV**, which pays unemployment benefit (*WW-uitkering*) "
        "and other employee insurance benefits.",
        "**Check the start date, amount, and duration in Mijn UWV** (log in with DigiD).",
        "**Keep to your obligations:** report income and changes on time (via Mijn UWV / werk.nl), or the "
        "benefit can be cut.",
    ],
    "cak": [
        "**What it is:** an invoice from the **CAK** for your **own contribution** (*eigen bijdrage*) "
        "towards care or support you receive, for example under the **Wmo** (home help, aids) or long-term care.",
        "**Check the period and amount**: the contribution depends on your income and assets; questions "
        "go to the CAK (hetcak.nl).",
        "**Pay before the deadline** using the payment details verified via hetcak.nl, or ask the CAK about a payment plan.",
    ],
    "svb": [
        "**What it is:** a letter from the **SVB** (Sociale Verzekeringsbank), which handles child "
        "benefit (*kinderbijslag*) and the state pension (AOW).",
        "**Check the details in Mijn SVB** (log in with DigiD).",
    ],
}

_SENDER_LABELS: Dict[str, str] = {
    "municipality": "Your municipality (gemeente)",
    "belastingdienst": "Belastingdienst / Dienst Toeslagen",
    "waterschap": "Regional water authority (waterschap)",
    "ind": "IND (Immigration and Naturalisation Service)",
    "duo": "DUO (Dienst Uitvoering Onderwijs)",
    "uwv": "UWV",
    "svb": "SVB (Sociale Verzekeringsbank)",
    "cak": "CAK",
}

_PAYABLE_TAX_BILL_RE = re.compile(
    r"\b(afvalstoffenheffing|afvalheffing|rioolheffing|waterschapsbelasting|zuiveringsheffing|"
    r"onroerendezaakbelasting|ozb|te\s+betalen|betalen\s+voor|vervaldatum|betalingskenmerk|"
    r"iban|totaal\s+te\s+betalen|aanslag\s+gemeentelijke\s+belastingen|automatische\s+incasso|"
    r"aanmaning|dwangbevel)\b",
    re.I,
)
_WOZ_VALUATION_LINE_RE = re.compile(r"\b(woz[\s-]*waarde|woz[\s-]*beschikking|grondslag|taxatiewaarde|waardepeildatum)\b", re.I)


def _classify_letter(letter: str, terms: set, norm: str, sender: Optional[str]) -> Dict[str, Any]:
    """Shared letter classifier distinguishing WOZ valuations, allowances, bills, and other letters."""
    is_toeslagen = bool(re.search(r"\b(toeslag\w*|huurtoeslag|zorgtoeslag|kinderopvangtoeslag|kindgebonden)\b", norm))
    is_health_insurance = bool(re.search(
        r"\b(zorgverzeker\w*|basisverzekering|aanvullende\s+verzekering|polisblad|polis|eigen\s+risico)\b", norm
    ))
    is_brp_address_check = bool(re.search(r"\bonderzoek\b", norm) and re.search(r"\b(adres\w*|brp|ingeschreven)\b", norm))
    is_income_tax = sender == "belastingdienst" and bool(re.search(r"\binkomstenbelasting|income\s+tax\b", norm))
    national = sender if sender in {"duo", "uwv", "cak", "svb"} else ("belastingdienst" if is_income_tax else None)
    mentions_woz = bool(
        "woz-waarde" in terms or re.search(r"\bwoz(?:\s*waarde|\s*beschikking)?\b", norm)
    )
    has_payable_tax_cue = bool(_PAYABLE_TAX_BILL_RE.search(letter or "")) or bool(
        terms & {"afvalstoffenheffing", "rioolheffing", "onroerendezaakbelasting", "waterschapsbelasting",
                 "zuiveringsheffing", "vervaldatum", "aanmaning", "dwangbevel", "aanslag gemeentelijke belastingen"}
    )
    is_woz_only = mentions_woz and not has_payable_tax_cue and not (
        is_toeslagen or is_health_insurance or is_brp_address_check or national
    )
    is_urgent = bool("dwangbevel" in terms or "dwangbevel" in norm or "aanmaning" in terms or "aanmaning" in norm)
    return {
        "is_toeslagen": is_toeslagen,
        "is_health_insurance": is_health_insurance,
        "is_brp_address_check": is_brp_address_check,
        "national": national,
        "mentions_woz": mentions_woz,
        "is_woz_only": is_woz_only,
        "is_urgent": is_urgent,
        "has_payable_tax_cue": has_payable_tax_cue,
    }


def _payable_amounts(letter: str, amounts: List[str], mentions_woz: bool) -> List[str]:
    """Filter out WOZ property valuation figures so we never tell users to pay a property value."""
    if not amounts or not mentions_woz:
        return amounts
    woz_amounts: set = set()
    for line in (letter or "").splitlines():
        if _WOZ_VALUATION_LINE_RE.search(line):
            for amt in AMOUNT_RE.findall(line):
                woz_amounts.add(amt)
    filtered = []
    for amt in amounts:
        if amt in woz_amounts:
            continue
        digits_only = re.sub(r"[^\d]", "", amt.split(",")[0])
        if digits_only.isdigit() and int(digits_only) >= 50000:
            continue
        filtered.append(amt)
    return filtered


def build_letter_action_steps(letter: str) -> str:
    """Return concrete, safe step-by-step actions tailored to a Dutch letter."""
    terms = set(find_terms_in_text(letter or ""))
    amounts = list(dict.fromkeys(AMOUNT_RE.findall(letter or "")))
    dates = list(dict.fromkeys(DATE_RE.findall(letter or "")))
    norm = normalise(letter)
    sender = detect_sender(letter)
    kind = _classify_letter(letter or "", terms, norm, sender)

    numbered_steps: List[str] = []
    extra_bullets: List[str] = []

    if kind["is_urgent"]:
        numbered_steps.append(
            "**Act quickly (urgent notice):** An *aanmaning* (formal reminder) or *dwangbevel* "
            "(enforcement order) means a deadline has passed and extra fees can be added. Contact the "
            "sender right away via their official website or phone number if you need a payment plan."
        )

    payable_amts = _payable_amounts(letter or "", amounts, kind["mentions_woz"])
    is_tax_bill = (kind["has_payable_tax_cue"] or (bool(terms & TAX_LETTER_TERMS) and not kind["is_woz_only"]) or bool(payable_amts)) and not (
        kind["is_toeslagen"] or kind["is_health_insurance"] or kind["is_brp_address_check"] or kind["national"] or kind["is_woz_only"]
    )

    if kind["national"] and not kind["is_toeslagen"]:
        numbered_steps.extend(NATIONAL_LETTER_STEPS[kind["national"]])
        if amounts:
            extra_bullets.append(f"• **Amount(s) mentioned:** {', '.join(amounts)}.")
        extra_bullets.append(
            "• **Questions or disagree?** Contact the sender via its official website or phone number, "
            "and you can usually file **bezwaar** (objection) within **6 weeks** of the letter date."
        )
    elif kind["is_woz_only"]:
        val_note = f" ({', '.join(amounts)})" if amounts else ""
        numbered_steps.extend([
            f"**Do NOT pay this amount{val_note}:** A **WOZ-beschikking / WOZ-waarde** is the municipality's "
            "estimated market value of the property—it is **not** a bill or payment request.",
            "**Check how it affects you:** Homeowners use the WOZ value as the basis for property tax (OZB) "
            "and part of water board tax; residential tenants do **not** pay homeowner OZB (though it can "
            "affect maximum rent points under the housing points system).",
            "**Inspect the valuation report (*taxatieverslag*):** Log in to your municipality's portal with "
            "DigiD or check **wozwaardeloket.nl** to compare similar homes.",
            "**Disagree with the valuation?** You can file a free official objection (**bezwaar**) directly "
            "with your municipality within **6 weeks** of the letter date (*dagtekening*).",
        ])
    elif kind["is_toeslagen"]:
        t_kind = "huurtoeslag (rent allowance)" if "huurtoeslag" in norm else (
            "zorgtoeslag (healthcare allowance)" if "zorgtoeslag" in norm else "an allowance (toeslag)"
        )
        amt_note = f" The amount mentioned is {', '.join(amounts)}." if amounts else ""
        numbered_steps.extend([
            f"**What it is:** a letter from **Dienst Toeslagen** (part of the Belastingdienst) about "
            f"{t_kind}.{amt_note} A *voorlopige toekenning* is a provisional decision paid monthly; the final "
            "amount is settled later based on your actual income.",
            "**Check the details in Mijn toeslagen** (log in with DigiD at **toeslagen.nl**): your income, "
            "rent, household members, and bank account.",
            "**Report changes quickly** (new income, moving, someone moving in or out). If your income "
            "turns out higher than estimated, you may have to **pay money back** later.",
            "**Disagree?** You can file **bezwaar** (objection) within **6 weeks** of the letter date.",
        ])
    elif kind["is_health_insurance"]:
        numbered_steps.extend([
            "**What it is:** a letter or policy statement (*polisblad*) from your **health insurer** "
            "(*zorgverzekeraar*). Basic health insurance (*zorgverzekering / basisverzekering*) is "
            "mandatory if you live or work in the Netherlands.",
            "**Check the monthly premium and your eigen risico** (compulsory deductible, currently "
            "€385 per year) — you pay that part of most care costs yourself before insurance pays.",
            "**Pay the premium on time**, e.g. by direct debit (*automatische incasso*); unpaid "
            "premiums lead to reminders and extra costs.",
            "**Low income?** Check whether you can get **zorgtoeslag** (healthcare allowance) via "
            "**toeslagen.nl**.",
        ])
    elif kind["is_brp_address_check"]:
        numbered_steps.extend([
            "**What it is:** the municipality is investigating whether you still live at the address "
            "where you are registered in the **BRP** (*adresonderzoek*).",
            "**Respond before the deadline** in the letter: confirm where you live, or report your "
            "move if you moved. If you don't respond, they can deregister you, which can affect your "
            "BSN-linked services, allowances, and residence status.",
            "Contact the municipality using the official phone number or website for your gemeente.",
        ])
    elif is_tax_bill:
        amt_note = f" ({', '.join(payable_amts)})" if payable_amts else ""
        date_note = f" — check the date(s) printed on your letter ({', '.join(dates)})" if dates else ""
        numbered_steps.extend([
            "**Check the details on the bill:** Verify your name, address, and the number "
            "of people registered at your address (household size directly affects waste tax and "
            "water board tax).",
            f"**Check the deadline (`vervaldatum`) and verify payment details:** Pay the amount"
            f"{amt_note} before the due date{date_note} using the **IBAN** and **payment "
            "reference (`betalingskenmerk`)**—always verify the IBAN against the sender's official "
            "website or MijnOverheid before transferring money.",
            "**Choose how to pay (or request help):** You can pay in one transfer, set up "
            "monthly direct debit (*automatische incasso*), or request a payment plan "
            "(*betalingsregeling*) on the sender's website.",
            "**Low income? Apply for tax remission (`kwijtschelding`):** If you have a low "
            "income and limited savings, apply for *kwijtschelding* via your municipality or water "
            "board (usually with DigiD) before the deadline.",
            "**Think something is wrong?** You normally have **6 weeks** from the letter "
            "date (*dagtekening*) to submit an official objection (*bezwaar*) with the sender.",
        ])
    elif "digid" in terms or "digid" in norm:
        numbered_steps.extend([
            "**Check if it contains an activation code:** Follow the instructions at **digid.nl** before the code expires (usually 20 days).",
            "**Keep it strictly private:** Never share your DigiD username, password, or activation code with anyone.",
        ])
    elif "verblijfsvergunning" in terms or "mvv" in terms or sender == "ind":
        numbered_steps.extend([
            "**Check any requested documents or deadlines:** IND letters often list a strict response date or biometrics/collection appointment.",
            "**Log in to Mijn IND (`ind.nl`):** Check your application status or upload requested documents directly through the official IND portal.",
        ])
    else:
        numbered_steps.extend([
            "**Identify the sender and any deadline** at the top or bottom of the letter.",
            "**Check whether action is required** (payment, appointment, or sending documents) or if it is informational only.",
            "**Use only the official website or phone number** of the organisation (or `rijksoverheid.nl` / `1400`) if anything is unclear.",
        ])

    formatted_lines = [f"{idx}. {step}" for idx, step in enumerate(numbered_steps, 1)] + extra_bullets
    footer = (
        "Please note: I can guide you on standard Dutch procedures, but I cannot verify personal "
        "amounts or submit payments/applications on your behalf."
    )
    return "Here are the practical steps to take based on your letter:\n" + "\n".join(formatted_lines) + "\n\n" + footer


def explain_letter(letter: str) -> Optional[str]:
    """Build the explanation and practical next steps for a pasted/uploaded letter."""
    terms = find_terms_in_text(letter)
    amounts = list(dict.fromkeys(AMOUNT_RE.findall(letter)))
    dates = list(dict.fromkeys(DATE_RE.findall(letter)))
    norm = normalise(letter)
    sender = detect_sender(letter)
    if not terms and not amounts:
        return None

    term_set = set(terms)
    kind = _classify_letter(letter, term_set, norm, sender)

    lines = ["Here is what I found in your letter:"]
    if sender:
        lines.append(f"• **Likely sender:** {_SENDER_LABELS.get(sender, sender)}")
    for key in terms:
        lines.append(f"• {GLOSSARY[key]['explanation']}")
    if amounts:
        label = "Valuation / amount(s) mentioned" if kind["is_woz_only"] else "Amount(s) mentioned"
        lines.append(f"• **{label}:** {', '.join(amounts)}.")
    if dates:
        lines.append(
            f"• **Date(s) mentioned:** {', '.join(dates)}. One of these is usually the letter "
            "date and another the payment or response deadline."
        )

    if kind["is_woz_only"]:
        lines.append(
            "\n**Suggested next steps:**\n"
            "1. **Do not pay the WOZ-waarde**—it is the municipality's estimated market value of the home, not a bill.\n"
            "2. Check your valuation report (*taxatieverslag*) via your municipality's website or **wozwaardeloket.nl**.\n"
            "3. If you disagree with the valuation, you can file a free objection (**bezwaar**) with your municipality within **6 weeks**."
        )
    elif kind["is_toeslagen"]:
        lines.append(
            "\n**Suggested next steps:**\n"
            "1. Log in to **Mijn toeslagen** at **toeslagen.nl** (with DigiD) to check your income, rent, and household details.\n"
            "2. Report any changes in income, rent, or address quickly so you do not have to pay money back later."
        )
    elif kind["has_payable_tax_cue"] or (term_set & TAX_LETTER_TERMS) or _payable_amounts(letter, amounts, kind["mentions_woz"]):
        lines.append(
            "\n**Suggested next steps:**\n"
            "1. Check your name, address, and household size on the bill.\n"
            "2. Verify the IBAN on the sender's official website or MijnOverheid, then pay before the **vervaldatum** using the payment reference (*betalingskenmerk*)—or set up monthly direct debit (*automatische incasso*).\n"
            "3. If your income and savings are low, check if you qualify for **kwijtschelding** (tax remission), or file **bezwaar** within 6 weeks if something looks incorrect."
        )
    lines.append(
        "\nPlease note: I can explain recognised official terms, but I cannot verify whether "
        "specific amounts or personal details are correct. Ask if you'd like a detailed step-by-step action checklist!"
    )
    return "\n".join(lines)


_COMBINED_MUNICIPAL_BILL_TEXT = (
    "Waste tax (afvalstoffenheffing) and sewage tax (rioolheffing)—and property "
    "tax (OZB) if you own a home—are normally combined into that single annual "
    "'aanslag gemeentelijke belastingen' from your municipality, so you do not pay "
    "them separately on top of it. The main local tax that arrives on a separate bill "
    "is the regional water board tax (waterschapsbelasting), which is sent by your "
    "water authority (waterschap) instead of the municipality."
)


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
            return _COMBINED_MUNICIPAL_BILL_TEXT + city_note
        if q_type == "same_for_everyone":
            return (
                "No, waste tax (afvalstoffenheffing) is not the same for everyone. Each "
                "municipality sets its own rates, and the amount usually depends on how many "
                "people are registered at your address (for example, a 1-person household pays "
                "less than a multi-person household)." + city_note
            )
        if q_type == "amount_or_factors":
            return (
                "Waste tax (afvalstoffenheffing) is not the same across the Netherlands: each "
                "municipality sets its own annual rate, and the amount usually depends on how many "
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
        if q_type == "payment_frequency":
            return (
                "Sewage tax (rioolheffing) is billed **once per year** on your annual municipal "
                "tax assessment (usually in February or March). You can pay the yearly amount at "
                "once or spread it into monthly instalments via direct debit (automatische incasso)."
                + city_note
            )
        if q_type == "whats_included":
            return _COMBINED_MUNICIPAL_BILL_TEXT + city_note
        if q_type == "same_for_everyone":
            return (
                "No, sewage tax (rioolheffing) varies per municipality. Depending on the city, "
                "it can be a fixed rate per home, or depend on household size or property value."
                + city_note
            )
        if q_type == "amount_or_factors":
            return (
                "Sewage tax (rioolheffing) varies per municipality—depending on the city, it can be "
                "a fixed rate per home or depend on household size, water usage, or property value."
                + city_note
            )
        if q_type == "who_pays":
            return (
                "Depending on your municipality, sewage tax (rioolheffing) is charged to the "
                "property owner, the resident (user), or both. If you rent, check your tax bill "
                "and rental contract so you do not pay an owner-only charge twice." + city_note
            )
        if q_type == "how_to_pay_or_reduce":
            return (
                "You can pay sewage tax (rioolheffing) in one transfer or in monthly instalments via "
                "direct debit (automatische incasso) on your municipal tax bill. If you have a low "
                "income and limited savings, check whether your municipality offers tax remission "
                "(kwijtschelding) or a payment plan (betalingsregeling)." + city_note
            )
        return (
            "Sewage tax (rioolheffing) is a local municipal fee that pays for maintaining and "
            "upgrading the sewer system for rainwater and household wastewater." + city_note
        )

    if t_type == "property_tax":
        if q_type == "payment_frequency":
            return (
                "Property tax (OZB) is billed **once per year** to property owners on the combined "
                "annual municipal tax assessment (usually in February or March), and can be paid at "
                "once or via monthly direct debit (automatische incasso). Residential tenants do not "
                "pay homeowner OZB." + city_note
            )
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
        if q_type == "amount_or_factors":
            return (
                "Property tax (OZB) is paid only by property owners (not residential tenants) and is "
                "calculated as a municipal percentage of the home's official WOZ value (WOZ-waarde)."
                + city_note
            )
        if q_type == "who_pays":
            return (
                "Municipal property tax (onroerendezaakbelasting / OZB) for homes is paid by the "
                "property owner—tenants of a residential home do not pay homeowner OZB."
                + city_note
            )
        if q_type == "how_to_pay_or_reduce":
            return (
                "Property owners pay OZB on the annual municipal tax assessment—either in one "
                "payment or in monthly instalments via direct debit (automatische incasso). If you "
                "think the WOZ value is too high, you can file a free objection (bezwaar) within 6 "
                "weeks, or ask your municipality about a payment plan (betalingsregeling)." + city_note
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
        if q_type == "amount_or_factors":
            return (
                "Water board tax (waterschapsbelasting) depends on your regional water authority "
                "and household size: the wastewater purification charge (zuiveringsheffing) is "
                "usually 1 pollution unit for a 1-person household and 3 units for 2 or more people, "
                "and homeowners also pay an owner share based on their home's WOZ value."
            )
        if q_type == "who_pays":
            return (
                "Tenants and homeowners both normally pay the resident part of water board tax "
                "(waterschapsbelasting), such as the wastewater purification levy (zuiveringsheffing). "
                "Property owners also pay a small owner share."
            )
        if q_type == "how_to_pay_or_reduce":
            return (
                "Water board tax (waterschapsbelasting) is charged yearly by your regional water "
                "authority (waterschap). You can pay it in one transfer or spread it into monthly "
                "instalments via direct debit (automatische incasso). If you have a low income and "
                "limited savings, you can apply directly to your waterschap for tax remission "
                "(kwijtschelding) or a payment plan (betalingsregeling)."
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
        return _COMBINED_MUNICIPAL_BILL_TEXT + city_note
    if q_type == "same_for_everyone":
        return (
            "No, municipal taxes (aanslag gemeentelijke belastingen) are not the same for "
            "everyone. Each municipality sets its own rates, and your bill depends on your "
            "situation: waste tax (afvalstoffenheffing) usually depends on how many people live "
            "at your address, sewage tax (rioolheffing) varies by municipality, and property tax "
            "(OZB) is only paid by homeowners based on their home's WOZ value." + city_note
        )
    if q_type == "amount_or_factors":
        return (
            "Municipal taxes (aanslag gemeentelijke belastingen) vary by municipality and "
            "household: waste tax (afvalstoffenheffing) usually depends on how many people live "
            "at your address, sewage tax (rioolheffing) varies per city, and property tax (OZB) "
            "is only paid by homeowners based on their home's WOZ value." + city_note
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
    "letters and screenshots, local taxes and allowances (toeslagen), permits and municipal registration, "
    "DigiD and reporting a move, and housing issues. What can I help you with today?"
)


CAPABILITIES_TEXT = (
    "Here is what I can help you with:\n"
    + "\n".join(f"{idx}. **{title}**: {desc}." for idx, (title, desc) in enumerate(SCOPE_ITEMS, 1))
    + "\n\nWhich of these would you like help with?"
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
    "and meet income and savings rules (plus EU/EEA citizenship or a qualifying residence permit). "
    "From **2026**, there is no hard maximum rent cutoff to qualify, though the allowance is still "
    "calculated only up to a statutory rent cap.\n"
    "• **Zorgtoeslag (healthcare allowance):** helps pay mandatory Dutch basic health insurance "
    "if you are 18+ and your income/savings are below the threshold.\n\n"
    "**How to check if you qualify:**\n"
    "1. Go to **toeslagen.nl** and run the free anonymous trial calculation (**Proefberekening toeslagen**).\n"
    "2. If eligible, log in to **Mijn Toeslagen** with your **DigiD** to apply."
)


SHORT_SCOPE_TAIL = (
    "\n\nWhat I can help with: Dutch letters/screenshots and terms, local taxes and toeslagen, "
    "residence permits and BRP/RNI registration, DigiD and reporting a move, and housing issues."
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


# ---------------------------------------------------------------------------
# Short conversational replies
# ---------------------------------------------------------------------------

REPHRASE_TEXT = "Sorry, I didn't quite catch that—could you rephrase it?"

REPHRASE_REFERRAL_TEXT = (
    "I'm sorry, I'm still having trouble understanding. For personal help, you can contact your local "
    "municipality (for example Nijmegen on 14 024 or nijmegen.nl) or call 1400 for general government "
    "information. You can also try asking me in a different way."
)


def rephrase_referral_text(city: Optional[str], phone: Optional[str], website: Optional[str]) -> str:
    if city and phone and website:
        return (
            f"I'm sorry, I'm still having trouble understanding. You can contact the Municipality of {city} "
            f"({phone} or {website}), or try asking your question in another way."
        )
    return REPHRASE_REFERRAL_TEXT


NOT_RECOGNISED_TEXT = "Sorry, I didn't recognise that answer."
NO_YES_NO_TEXT = "Sorry, I didn't catch a yes or no answer."
NEW_QUESTION_TEXT = "Sure! What would you like to ask?"

GRATITUDE_TEXT = (
    "You're welcome! I'm here whenever you have a question about official Dutch letters or terms, "
    "local taxes, permits and registration, DigiD/moving, or housing issues."
)

IDENTITY_TEXT = (
    "I'm SettleNL, an assistant that helps newcomers in the Netherlands with official Dutch letters and "
    "terms, local taxes, permits and registration, DigiD/moving, and housing issues."
)

FLOW_CANCELLED_TEXT = (
    "No problem—I've stopped that for now. If you have another question about a letter, local taxes, "
    "registration, DigiD, or housing, just ask!"
)

DEPOSIT_RULES_TEXT = (
    "A deposit (**borg** or *waarborgsom*) is normal in the Netherlands, but for rental contracts signed since "
    "1 July 2023 it may be **at most 2 months' basic rent** (*kale huur*). Three months is more than the legal "
    "maximum. When you move out, the landlord must return it within **14 days** (or 30 days if they deduct "
    "for damage). If they refuse, you can get free advice from **Het Juridisch Loket** (0800-8020) or report "
    "it to your municipality's *Meldpunt Goed Verhuurderschap*."
)

REFUSE_CREDENTIALS_TEXT = (
    "I can't log in or submit forms on your behalf, and **please never share your DigiD username, password, "
    "SMS codes, or personal banking credentials with anyone—including me**. I can, however, walk you through "
    "the steps so you can complete it safely yourself."
)

DECLINE_GUIDE_TEXT = "No problem! You can check the website whenever you're ready."

HANDOFF_TEXT = (
    "I can't connect you to a person, but here is who can help: your **municipality** (phone **14 + area "
    "code**) for registration and local taxes, Het Juridisch Loket (**0800-8020**, free) for legal questions, "
    "and **113** (0800-0113) if you are struggling emotionally. In an emergency call **112**."
)

WHY_EU_TEXT = (
    "I ask because EU/EEA and Swiss citizens do not need a Dutch residence permit, whereas non-EU citizens "
    "staying longer than 90 days usually do."
)
WHY_STAY_TEXT = (
    "I ask because stays longer than 4 months require resident registration in the BRP (while 4 months or "
    "less uses RNI if you need a BSN), and for non-EU citizens stays longer than 90 days usually require a "
    "residence permit from the IND."
)
WHY_CITY_TEXT = (
    "I ask because local taxes, registration links, and landlord reporting desks depend on your specific "
    "Dutch municipality."
)
WHY_GENERIC_TEXT = (
    "I only ask for basic details needed to give you the right Dutch rules and local municipality "
    "links—please never share personal details like your name, BSN, or DigiD login."
)

EU_COUNTRIES_TEXT = (
    "No problem! The EU/EEA includes the 27 EU countries (such as France, Germany, Italy, Spain, Poland, "
    "Belgium, etc.) plus Norway, Iceland, Liechtenstein, and Switzerland. You don't need to know—just tell "
    "me which country your passport is from and I'll check for you!"
)

STAY_UNSURE_TEXT = (
    "No problem—just go by your current plan. The key threshold is **4 months**: longer than 4 months "
    "means BRP registration; 4 months or less means RNI if you need a BSN."
)

STAY_AMBIGUOUS_TEXT = (
    "Got it—in the Netherlands the key threshold is **4 months** (more than 4 months requires BRP "
    "registration; 4 months or less uses RNI)."
)

FOUR_MONTH_RULE_TEXT = (
    "The **4-month rule** (for registration): if you will live in the Netherlands for **longer than 4 months**, "
    "you register as a resident in the **BRP** at your municipality (within 5 days of arrival) and get a BSN. "
    "For **4 months or less**, you don't register as a resident; if you need a BSN (for example for work), you "
    "register once in the **RNI** (non-residents register). Note that for **immigration**, non-EU/EEA citizens "
    "staying **longer than 90 days** usually need a residence permit from the **IND** (ind.nl)."
)

PERMIT_AUTHORITY_TEXT = (
    "Residence permits (*verblijfsvergunning*) are issued by the **IND** (Immigration and Naturalisation "
    "Service, **ind.nl**). Usually your sponsor (employer, university, or partner) starts the application, "
    "and you collect the permit card at an IND desk after approval. EU/EEA and Swiss citizens don't need one."
)


def country_note(country: str, is_eu: bool, correction: bool = False) -> str:
    """'Got it—Poland is an EU/EEA country.' (or the correction / Swiss variant)."""
    if country == "Switzerland":
        return "Got it—Switzerland is covered by the same EU/EEA free-movement rules."
    label = "an EU/EEA country" if is_eu else "a non-EU/EEA country"
    if correction:
        return f"Thanks for correcting that—{country} is {label}."
    return f"Got it—{country} is {label}."


def bare_country_text(country: str, is_eu: bool) -> str:
    """Permit rules for a country named outside the permit flow."""
    if is_eu:
        return (
            f"Got it—{country} is an EU/EEA country (or covered by the same free-movement rules), so you do "
            "**not** need a Dutch residence permit. If you stay **longer than 4 months**, register in the "
            "**BRP** at your municipality within 5 days of arrival; for **4 months or less**, you can "
            "register in the **RNI** if you need a BSN. How long are you planning to stay?"
        )
    return (
        f"Got it—{country} is a non-EU/EEA country. If you stay **longer than 90 days**, you will likely "
        "need a **residence permit** (and possibly an MVV entry visa) through the **IND** (ind.nl); if you "
        "stay **longer than 4 months**, you must also register as a resident in the **BRP**. For **4 months "
        "or less**, you do not register in the BRP (use the **RNI** if you need a BSN). How long are you planning to stay?"
    )


# ---------------------------------------------------------------------------
# Permit, move and housing results, and the step-by-step guides offered after them
# ---------------------------------------------------------------------------


def permit_result_text(nationality: Optional[str], eu_citizen: bool, stay: str, stay_days: Optional[int] = None) -> str:
    """Residence permit and BRP/RNI rules for an EU status and length of stay."""
    if eu_citizen and stay == "more_than_4_months":
        core = (
            "since you are an EU/EEA/Swiss citizen staying longer than 4 months, you do not need a residence "
            "permit. However, you must register in the municipal personal records database (BRP) within 5 "
            "days of arrival to get your BSN."
        )
    elif eu_citizen:
        core = (
            "since you are an EU/EEA/Swiss citizen staying 4 months or less, you do not need a residence "
            "permit and you do not have to register as a resident in the BRP. If you need a BSN (for example "
            "for work), you can register in the RNI (non-residents register) at an RNI municipality."
        )
    elif stay == "more_than_4_months":
        core = (
            "since you are a non-EU/EEA citizen staying longer than 4 months, you will likely need a residence "
            "permit (verblijfsvergunning, and possibly an MVV entry visa) through the IND (ind.nl). After "
            "arriving, you must also register in the BRP at your municipality."
        )
    elif stay_days is not None and 90 < stay_days <= 122:
        core = (
            "because your stay is **longer than 90 days**, you will likely need a **residence permit** "
            "(verblijfsvergunning) through the **IND** (ind.nl)—even though for a stay of 4 months or less "
            "you do not register as a resident in the BRP. If you are allowed to work and need a BSN, you "
            "can register in the **RNI** (check eligible RNI desks for non-EU nationals at "
            "https://www.netherlandsworldwide.nl/non-residents-records-database/register)."
        )
    else:
        core = (
            "for a stay of 4 months or less as a non-EU/EEA citizen, you do not register as a resident in the "
            "BRP. Note that stays **longer than 90 days** still normally require a **residence permit** from "
            "the **IND** (ind.nl), while stays of 90 days or less may require a short-stay visa or work permit "
            "depending on your nationality and purpose. If you are allowed to work and need a BSN, you can "
            "register in the **RNI** (check eligible RNI desks for non-EU nationals at "
            "https://www.netherlandsworldwide.nl/non-residents-records-database/register)."
        )
    if nationality:
        return f"As a citizen of {nationality}, {core}"
    return core[0].upper() + core[1:]


def city_registration_note(display: str, info: Dict[str, Any]) -> str:
    return (
        f"For {display}, you can check registration steps and book an appointment at "
        f"{info['registration_url']} (or call {info['phone']})."
    )


def stay_upgrade_text(eu_citizen: bool) -> str:
    """The user first said <= 4 months and now says longer."""
    if eu_citizen:
        return (
            "Good catch! If you stay **longer than 4 months** as an EU/EEA/Swiss citizen, you still don't need "
            "a residence permit, **but you must register in the BRP** at your municipality within 5 days of "
            "arrival to get your BSN."
        )
    return (
        "Good catch! If you stay **longer than 4 months** as a non-EU/EEA citizen, you will likely need a "
        "residence permit through the **IND** (`ind.nl`) and must register in the **BRP** at your municipality "
        "after arriving."
    )


def registration_steps_text(display: str, info: Dict[str, Any]) -> str:
    return (
        f"To register in {display}:\n"
        f"1. Book a registration appointment via {info['registration_url']} (or call {info['phone']}).\n"
        "2. Bring a valid passport or ID card, proof of address (rental contract, purchase contract, or signed "
        "permission from the main resident), and—if applicable—your residence permit and legalised "
        "birth/marriage certificate.\n"
        "3. After the appointment, you will receive your BSN and proof of registration (bewijs van inschrijving)."
    )


def move_guide_text(from_abroad: bool, display: Optional[str], info: Optional[Dict[str, Any]]) -> str:
    if from_abroad:
        where = (
            f"at {display}'s city hall via {info['registration_url']} (or call {info['phone']})"
            if display and info else "at your new municipality's city hall"
        )
        return (
            "Here is how to register after arriving from abroad and then get DigiD:\n"
            f"1. **Register in person first**: book a BRP registration appointment {where} within 5 days of "
            "arrival, bringing your passport/ID, proof of address, and—if applicable—your residence permit and "
            "legalised birth/marriage certificate.\n"
            "2. **Receive your BSN**: once your registration is processed, the municipality gives you your "
            "Burgerservicenummer (BSN).\n"
            "3. **Apply for DigiD**: go to digid.nl, apply using your BSN and Dutch address, and activate your "
            "account with the code mailed to your home (never share your DigiD login or codes with anyone)."
        )
    if display and info:
        online = f"log in on your new municipality's website ({info['registration_url']})"
        in_person = f"book an in-person appointment at your municipality's city hall via {info['registration_url']} (or call {info['phone']})"
    else:
        online = "go to your new municipality's website and log in with DigiD"
        in_person = "book an in-person appointment at the city hall of your new municipality"
    return (
        "Here is how to report your move:\n"
        f"1. **If you already have DigiD**: {online} up to 4 weeks before or within 5 days after moving, enter "
        "your new address, and upload your rental contract or main resident's permission.\n"
        f"2. **If you don't have DigiD yet**: {in_person} and bring your ID and proof of address.\n"
        "3. Once processed, the municipality updates the BRP automatically—you don't need to deregister at "
        "your old Dutch municipality."
    )


def housing_guide_text(display: Optional[str], info: Optional[Dict[str, Any]]) -> str:
    place = f" in {display}" if display else ""
    desk = (
        f"report via {info['housing_url']} or call {info['phone']}" if info
        else "contact your municipality"
    )
    return (
        f"Here is what to prepare for your report{place}:\n"
        "1. **Gather evidence**: your rental or employment contract, payslips showing deductions, photos of "
        "living conditions, and messages with your landlord or agency.\n"
        f"2. **Submit to the municipality**: {desk} and ask for the *Meldpunt Goed Verhuurderschap*.\n"
        "3. **If employer wage deductions or exploitation are involved**: also report to the Netherlands Labour "
        "Authority (nlarbeidsinspectie.nl) or contact Het Juridisch Loket (0800-8020) for free legal help."
    )


def digid_move_text(display: str, info: Dict[str, Any], origin: Optional[str], reason: Optional[str],
                    from_abroad: bool, stay: str) -> str:
    """Whether DigiD is needed to report a move, and where to start."""
    is_literal_abroad = bool(origin and normalise(origin) == "abroad")
    place = f" from {origin} to {display}" if (origin and not is_literal_abroad) else f" to {display}"
    why = f" for {reason}" if reason else ""
    if from_abroad and stay == "less_than_4_months":
        msg = (
            f"Since you are arriving{place}{why} from abroad for 4 months or less, you do not need DigiD "
            "beforehand and do not register as a resident in the BRP. If you need a BSN, you register once in "
            "person at an RNI municipality; afterwards you can apply for DigiD if needed."
        )
    elif from_abroad:
        msg = (
            f"No—since you are moving{place}{why} from abroad, you cannot use DigiD yet for your first "
            "registration. Instead, you first need to book an in-person appointment at "
            f"{display}'s city hall to register in the BRP (within 5 days of arrival) and receive your BSN. "
            "Once you have your BSN and Dutch address, you can apply for DigiD at digid.nl to handle Dutch "
            "government services online."
        )
    elif stay == "less_than_4_months":
        msg = (
            f"If you are staying{place}{why} for 4 months or less, you normally do not register a residential "
            "move in the BRP. If you need a BSN, you register once in person at an RNI municipality (no DigiD "
            "needed beforehand)."
        )
    else:
        msg = (
            f"Yes—if you are moving{place}{why} within the Netherlands and already have a BSN, the easiest way "
            "to report your move is online with DigiD on your new municipality's website (from 4 weeks before "
            "until 5 days after moving). If you are arriving from abroad or do not have a DigiD yet, you will "
            "need to book an in-person appointment at the city hall instead."
        )
    return msg + f" You can start on {display}'s page: {info['registration_url']}."
