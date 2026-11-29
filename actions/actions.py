"""Custom actions for SettleNL.

Knowledge data (such as the official Dutch-English glossary) is stored in
external data files (data/glossary.json) so it can be expanded without editing
Python code. Session state is stored in structured Rasa slots rather than
searching raw chat logs.
"""

from __future__ import annotations

import difflib
import json
import re
import unicodedata
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from rasa_sdk import Action, Tracker
from rasa_sdk.events import SlotSet
from rasa_sdk.executor import CollectingDispatcher

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
GLOSSARY_PATH = DATA_DIR / "glossary.json"
UNRECOGNISED_LOG_PATH = Path(__file__).resolve().parent.parent / "evaluations" / "unrecognised_terms.jsonl"


def load_glossary(path: Path = GLOSSARY_PATH) -> Dict[str, Dict[str, Any]]:
    """Load the Dutch-English glossary from JSON."""
    with path.open("r", encoding="utf-8") as fh:
        return json.load(fh)


GLOSSARY: Dict[str, Dict[str, Any]] = load_glossary()

MUNICIPALITIES: Dict[str, Dict[str, Any]] = {
    "nijmegen": {
        "display": "Nijmegen",
        "website": "https://www.nijmegen.nl",
        "registration_url": "https://www.nijmegen.nl/diensten/verhuizen-en-inschrijven/",
        "housing_url": "https://www.nijmegen.nl/diensten/wonen-en-bouwen/meldpunt-goed-verhuurderschap/",
        "phone": "14 024",
    },
    "delft": {
        "display": "Delft",
        "website": "https://www.delft.nl",
        "registration_url": "https://www.delft.nl/verhuizen",
        "housing_url": "https://www.delft.nl/wonen/meldpunt-goed-verhuurderschap",
        "phone": "14 015",
    },
    "arnhem": {
        "display": "Arnhem",
        "website": "https://www.arnhem.nl",
        "registration_url": "https://www.arnhem.nl/Inwoners/verhuizen",
        "housing_url": "https://www.arnhem.nl/Inwoners/wonen_en_bouwen/Meldpunt_goed_verhuurderschap",
        "phone": "14 026",
    },
    "huissen": {
        "display": "Huissen (Municipality of Lingewaard)",
        "website": "https://www.lingewaard.nl",
        "registration_url": "https://www.lingewaard.nl/verhuizen-en-inschrijven",
        "housing_url": "https://www.lingewaard.nl/meldpunt-goed-verhuurderschap",
        "phone": "(026) 326 01 11",
    },
    "lingewaard": {
        "display": "Lingewaard (including Huissen)",
        "website": "https://www.lingewaard.nl",
        "registration_url": "https://www.lingewaard.nl/verhuizen-en-inschrijven",
        "housing_url": "https://www.lingewaard.nl/meldpunt-goed-verhuurderschap",
        "phone": "(026) 326 01 11",
    },
    "amsterdam": {
        "display": "Amsterdam",
        "website": "https://www.amsterdam.nl",
        "registration_url": "https://www.amsterdam.nl/en/civil-affairs/moving-amsterdam/",
        "housing_url": "https://www.amsterdam.nl/en/housing/reporting-unwanted-rental-practices/",
        "phone": "14 020",
    },
    "rotterdam": {
        "display": "Rotterdam",
        "website": "https://www.rotterdam.nl",
        "registration_url": "https://www.rotterdam.nl/verhuizing-doorgeven",
        "housing_url": "https://www.rotterdam.nl/meldpunt-goed-verhuurderschap",
        "phone": "14 010",
    },
    "utrecht": {
        "display": "Utrecht",
        "website": "https://www.utrecht.nl",
        "registration_url": "https://www.utrecht.nl/wonen-en-leven/verhuizen/",
        "housing_url": "https://www.utrecht.nl/wonen-en-leven/wonen/meldpunt-goed-verhuurderschap/",
        "phone": "14 030",
    },
    "eindhoven": {
        "display": "Eindhoven",
        "website": "https://www.eindhoven.nl",
        "registration_url": "https://www.eindhoven.nl/stad-en-wonen/wonen/verhuizen",
        "housing_url": "https://www.eindhoven.nl/stad-en-wonen/wonen/meldpunt-goed-verhuurderschap",
        "phone": "14 040",
    },
    "den haag": {
        "display": "The Hague (Den Haag)",
        "website": "https://www.denhaag.nl",
        "registration_url": "https://www.denhaag.nl/en/moving-and-immigration/",
        "housing_url": "https://www.denhaag.nl/en/housing/reporting-unwanted-landlord-behaviour/",
        "phone": "14 070",
    },
}

MUNICIPALITY_ALIASES: Dict[str, str] = {
    "the hague": "den haag",
    "s gravenhage": "den haag",
    "s-gravenhage": "den haag",
    "bemmel": "lingewaard",
    "gendt": "lingewaard",
}

INVALID_MUNICIPALITY_WORDS = {
    "yes",
    "no",
    "none",
    "unknown",
    "idk",
    "dont know",
    "don't know",
    "not sure",
    "netherlands",
    "nl",
    "holland",
    "city",
    "municipality",
    "blabla",
    "asdf",
}

MONTHS = (
    "januari|februari|maart|april|mei|juni|juli|augustus|september|oktober|november|december"
)
AMOUNT_RE = re.compile(
    r"€\s?\d{1,3}(?:\.\d{3})*(?:,\d{2})?|\b\d+,\d{2}\s?(?:euro|EUR)\b", re.I
)
DATE_RE = re.compile(
    rf"\b\d{{1,2}}[-/]\d{{1,2}}[-/]\d{{2,4}}\b|\b\d{{1,2}}\s(?:{MONTHS})\s\d{{4}}\b",
    re.I,
)


def normalise(text: Optional[str]) -> str:
    """Lowercase, fold diacritics (e.g. 'ë' -> 'e'), and strip punctuation."""
    raw = unicodedata.normalize("NFKD", text or "")
    ascii_folded = "".join(ch for ch in raw if not unicodedata.combining(ch))
    lowered = ascii_folded.lower()
    lowered = re.sub(r"[\"'‘’“”`]", "", lowered)
    lowered = re.sub(r"[^\w\s-]", " ", lowered)
    return re.sub(r"\s+", " ", lowered).strip()


def compact(text: Optional[str]) -> str:
    """Remove spaces and hyphens so compound words match regardless of spacing."""
    return re.sub(r"[\s-]+", "", normalise(text))


def _build_name_index() -> List[Tuple[str, str]]:
    """Return (normalised_name, glossary_key) pairs sorted longest-first."""
    pairs: List[Tuple[str, str]] = []
    seen = set()
    for key, entry in GLOSSARY.items():
        candidates = [key] + list(entry.get("aliases", []))
        for candidate in candidates:
            norm = normalise(candidate)
            if norm and (norm, key) not in seen:
                seen.add((norm, key))
                pairs.append((norm, key))
    return sorted(pairs, key=lambda pair: len(pair[0]), reverse=True)


NAME_INDEX: List[Tuple[str, str]] = _build_name_index()


def _similarity(a: str, b: str) -> float:
    return difflib.SequenceMatcher(None, a, b).ratio()


def lookup_term_match(term: Optional[str]) -> Tuple[Optional[str], float, str]:
    """Match a user-supplied term against the glossary with alias & typo tolerance.

    Returns (glossary_key, confidence, match_type), where match_type is one of:
    - "exact": exact or compound-normalised match on term or alias
    - "phrase": exact term/alias found inside a longer phrase
    - "fuzzy": high-confidence typo match (>= 0.84)
    - "ngram_fuzzy": high-confidence fuzzy match inside a longer phrase (>= 0.82)
    - "suggestion": medium-confidence match (0.68..0.82) worth confirming
    - "none": no reliable match found
    """
    norm = normalise(term)
    if not norm:
        return None, 0.0, "none"

    norm_compact = compact(norm)
    compact_to_key: Dict[str, str] = {}
    for name, key in NAME_INDEX:
        c_name = compact(name)
        compact_to_key.setdefault(c_name, key)
        if norm == name or (len(norm_compact) >= 3 and norm_compact == c_name):
            return key, 1.0, "exact"

    # Whole-string fuzzy match (both spaced and compound-collapsed)
    best_key: Optional[str] = None
    best_score = 0.0
    for name, key in NAME_INDEX:
        score = max(_similarity(norm, name), _similarity(norm_compact, compact(name)))
        if score > best_score:
            best_score = score
            best_key = key

    if best_key and best_score >= 0.84:
        return best_key, best_score, "fuzzy"

    # Collect both exact substring matches and sliding token n-gram fuzzy matches,
    # preferring longer/more-specific matches so "aanslag gemeentlike belastingen"
    # is not shadowed by the shorter substring "aanslag".
    confident_matches: List[Tuple[int, int, float, str, str]] = []

    for name, key in NAME_INDEX:
        if len(name) >= 3 and re.search(rf"\b{re.escape(name)}\b", norm):
            confident_matches.append((len(name), 1, 0.95, key, "phrase"))

    tokens = norm.split()
    max_window = min(len(tokens), 5)
    ngram_best_key: Optional[str] = None
    ngram_best_score = 0.0
    for win in range(max_window, 0, -1):
        for start in range(0, len(tokens) - win + 1):
            chunk = " ".join(tokens[start : start + win])
            if len(chunk) < 4:
                continue
            chunk_compact = compact(chunk)
            for name, key in NAME_INDEX:
                if len(name) < 4:
                    continue
                score = max(_similarity(chunk, name), _similarity(chunk_compact, compact(name)))
                if score >= 0.82:
                    confident_matches.append((len(name), 0, score, key, "ngram_fuzzy"))
                if score > ngram_best_score:
                    ngram_best_score = score
                    ngram_best_key = key

    if confident_matches:
        confident_matches.sort(key=lambda item: (item[0], item[1], item[2]), reverse=True)
        _, _, best_conf, matched_key, matched_type = confident_matches[0]
        return matched_key, best_conf, matched_type

    # Choose the stronger candidate between full-string and n-gram for suggestion
    cand_key, cand_score = (best_key, best_score)
    if ngram_best_score > cand_score:
        cand_key, cand_score = ngram_best_key, ngram_best_score

    if cand_key and cand_score >= 0.68:
        return cand_key, cand_score, "suggestion"

    # Keyword fallback for conceptual descriptions (e.g. "underground container card")
    for key, entry in GLOSSARY.items():
        for kw in entry.get("keywords", []):
            kw_norm = normalise(kw)
            if kw_norm and re.search(rf"\b{re.escape(kw_norm)}\b", norm):
                return key, 0.72, "suggestion"

    return None, 0.0, "none"


def lookup_term(term: Optional[str]) -> Optional[str]:
    """Backwards-compatible helper returning the key for confident matches."""
    key, _, match_type = lookup_term_match(term)
    if match_type in {"exact", "phrase", "fuzzy", "ngram_fuzzy"}:
        return key
    return None


def find_terms_in_text(text: str) -> List[str]:
    """All glossary keys mentioned in a longer text, without overlapping matches."""
    norm = normalise(text)
    first_seen: Dict[str, int] = {}
    taken: List[Tuple[int, int]] = []
    for name, key in NAME_INDEX:
        if len(name) < 3:
            continue
        for match in re.finditer(rf"\b{re.escape(name)}\b", norm):
            span = match.span()
            if any(s <= span[0] and span[1] <= e for s, e in taken):
                continue
            taken.append(span)
            first_seen[key] = min(first_seen.get(key, span[0]), span[0])
    # Specific phrase already covers generic 'aanslag'
    if "aanslag gemeentelijke belastingen" in first_seen:
        first_seen.pop("aanslag", None)
    return sorted(first_seen, key=first_seen.get)


def detect_sender(text: Optional[str]) -> Optional[str]:
    """Identify the likely organisation sending a letter or mentioned in a query."""
    norm = normalise(text)
    if not norm:
        return None
    if re.search(r"waterschap|rivierenland|water board|water authority", norm):
        return "waterschap"
    if re.search(r"belastingdienst|tax office|tax authority|tax authorities|toeslagen", norm):
        return "belastingdienst"
    if re.search(r"\bind\b|immigratie|naturalisatiedienst|immigration service", norm):
        return "ind"
    if re.search(r"\buwv\b", norm):
        return "uwv"
    if re.search(r"\bsvb\b|sociale verzekeringsbank", norm):
        return "svb"
    if re.search(r"\bduo\b|dienst uitvoering onderwijs", norm):
        return "duo"
    if re.search(r"municipal|gemeente|city hall|town hall|nijmegen|delft|arnhem|lingewaard|huissen", norm):
        return "municipality"
    return None


def normalize_municipality(raw_city: Optional[str]) -> Tuple[Optional[str], Optional[Dict[str, Any]], bool]:
    """Normalize and validate a Dutch municipality/city name.

    Returns (display_name, info_dict_or_none, is_valid).
    """
    norm = normalise(raw_city)
    if not norm:
        return None, None, False

    # Strip common prefixes like "municipality of ..." or "gemeente ..."
    cleaned = re.sub(r"^(?:municipality of|gemeente|city of|in)\s+", "", norm).strip()
    if not cleaned or cleaned in INVALID_MUNICIPALITY_WORDS or len(cleaned) < 2:
        return None, None, False
    if cleaned.isdigit():
        return None, None, False

    canonical = MUNICIPALITY_ALIASES.get(cleaned, cleaned)
    if canonical in MUNICIPALITIES:
        info = MUNICIPALITIES[canonical]
        return info["display"], info, True

    # Fuzzy match known municipalities & aliases (e.g. "Nijmeegn" -> "Nijmegen")
    known_names = list(MUNICIPALITIES.keys()) + list(MUNICIPALITY_ALIASES.keys())
    close = difflib.get_close_matches(cleaned, known_names, n=1, cutoff=0.78)
    if close:
        resolved = MUNICIPALITY_ALIASES.get(close[0], close[0])
        info = MUNICIPALITIES[resolved]
        return info["display"], info, True

    # Accept reasonable multi-letter city names not in our static dictionary
    if re.fullmatch(r"[a-z][a-z\s-]{1,40}", cleaned):
        display = " ".join(part.capitalize() for part in cleaned.split())
        slug = cleaned.replace(" ", "")
        generic_info = {
            "display": display,
            "website": f"https://www.{slug}.nl",
            "registration_url": f"https://www.{slug}.nl",
            "housing_url": f"https://www.{slug}.nl",
            "phone": "your municipality's general phone number (often 14 + area code)",
        }
        return display, generic_info, True

    return None, None, False


def explain_letter(letter: str) -> Optional[str]:
    """Build the explanation for a pasted letter, or None if nothing is recognised."""
    terms = find_terms_in_text(letter)
    amounts = list(dict.fromkeys(AMOUNT_RE.findall(letter)))
    dates = list(dict.fromkeys(DATE_RE.findall(letter)))
    if not terms and not amounts:
        return None

    lines = ["Here is what I found in your letter:"]
    for key in terms:
        lines.append(f"• {GLOSSARY[key]['explanation']}")
    if amounts:
        lines.append(f"• Amount(s) mentioned: {', '.join(amounts)}.")
    if dates:
        lines.append(
            f"• Date(s) mentioned: {', '.join(dates)}. One of these is usually the letter "
            "date and another the payment or response deadline."
        )
    lines.append(
        "Please note: I can explain recognised official terms, but I cannot verify whether "
        "specific amounts or personal details are correct."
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

    if t_type == "waste_tax":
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


def log_unrecognised_term(
    term_value: Optional[str],
    raw_message: str,
    log_path: Path = UNRECOGNISED_LOG_PATH,
) -> None:
    """Append unrecognised term queries to a local JSONL file for glossary expansion."""
    try:
        log_path.parent.mkdir(parents=True, exist_ok=True)
        entry = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "term_slot": term_value,
            "raw_message": raw_message,
        }
        with log_path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
    except OSError:
        pass


class ActionLookupTerm(Action):
    """Look up Dutch official term(s) using alias, compound, and fuzzy matching."""

    def name(self) -> str:
        return "action_lookup_term"

    def run(
        self,
        dispatcher: CollectingDispatcher,
        tracker: Tracker,
        domain: Dict[str, Any],
    ) -> List[Dict[str, Any]]:
        events: List[Dict[str, Any]] = []
        message = tracker.latest_message.get("text") or ""

        if not tracker.get_slot("sender"):
            detected_sender = detect_sender(message)
            if detected_sender:
                events.append(SlotSet("sender", detected_sender))

        term_value = tracker.get_slot("term")
        key, _, match_type = lookup_term_match(term_value)

        # Support explaining 2-3 distinct terms when a user asks about multiple at once
        terms_in_slot = find_terms_in_text(term_value or "")
        terms_in_msg = find_terms_in_text(message)
        multi_keys: List[str] = []
        if len(terms_in_slot) >= 2:
            multi_keys = terms_in_slot[:3]
        elif len(terms_in_msg) >= 2 and key in terms_in_msg:
            multi_keys = terms_in_msg[:3]

        if len(multi_keys) >= 2:
            bullets = "\n".join(f"• {GLOSSARY[k]['explanation']}" for k in multi_keys)
            combined = f"Here is what those terms mean:\n{bullets}"
            first_entry = GLOSSARY[multi_keys[0]]
            if not tracker.get_slot("sender") and first_entry.get("sender_hint"):
                events.append(SlotSet("sender", first_entry["sender_hint"]))
            return events + [
                SlotSet("term", ", ".join(multi_keys)),
                SlotSet("last_term", multi_keys[0]),
                SlotSet("term_known", True),
                SlotSet("term_explanation", combined),
                SlotSet("suggested_term", None),
                SlotSet("confirm_suggestion", None),
                SlotSet("term_retry", False),
            ]

        if key and match_type in {"exact", "phrase", "fuzzy", "ngram_fuzzy"}:
            entry = GLOSSARY[key]
            if not tracker.get_slot("sender") and entry.get("sender_hint"):
                events.append(SlotSet("sender", entry["sender_hint"]))
            return events + [
                SlotSet("term", key),
                SlotSet("last_term", key),
                SlotSet("term_known", True),
                SlotSet("term_explanation", entry["explanation"]),
                SlotSet("suggested_term", None),
                SlotSet("confirm_suggestion", None),
                SlotSet("term_retry", False),
            ]

        if key and match_type == "suggestion":
            return events + [
                SlotSet("term_known", False),
                SlotSet("suggested_term", key),
                SlotSet("confirm_suggestion", None),
            ]

        log_unrecognised_term(term_value, message)
        attempts = (tracker.get_slot("term_attempts") or 0) + 1
        return events + [
            SlotSet("term_known", False),
            SlotSet("suggested_term", None),
            SlotSet("confirm_suggestion", None),
            SlotSet("term_attempts", attempts),
            SlotSet("term_retry", True),
            SlotSet("term", None),
        ]


class ActionConfirmSuggestedTerm(Action):
    """Handle user confirmation or rejection of a fuzzy term suggestion."""

    def name(self) -> str:
        return "action_confirm_suggested_term"

    def run(
        self,
        dispatcher: CollectingDispatcher,
        tracker: Tracker,
        domain: Dict[str, Any],
    ) -> List[Dict[str, Any]]:
        confirmed = bool(tracker.get_slot("confirm_suggestion"))
        suggested = tracker.get_slot("suggested_term")

        if confirmed and suggested and suggested in GLOSSARY:
            entry = GLOSSARY[suggested]
            events = [
                SlotSet("term", suggested),
                SlotSet("last_term", suggested),
                SlotSet("term_known", True),
                SlotSet("term_explanation", entry["explanation"]),
                SlotSet("suggested_term", None),
                SlotSet("confirm_suggestion", None),
                SlotSet("term_retry", False),
            ]
            if not tracker.get_slot("sender") and entry.get("sender_hint"):
                events.append(SlotSet("sender", entry["sender_hint"]))
            return events

        attempts = (tracker.get_slot("term_attempts") or 0) + 1
        return [
            SlotSet("term_known", False),
            SlotSet("suggested_term", None),
            SlotSet("confirm_suggestion", None),
            SlotSet("term_attempts", attempts),
            SlotSet("term_retry", True),
            SlotSet("term", None),
        ]


class ActionCheckLetterInMessage(Action):
    """Capture verbatim letter text if the user already pasted it in their message."""

    def name(self) -> str:
        return "action_check_letter_in_message"

    def run(
        self,
        dispatcher: CollectingDispatcher,
        tracker: Tracker,
        domain: Dict[str, Any],
    ) -> List[Dict[str, Any]]:
        message = (tracker.latest_message.get("text") or "").strip()
        looks_like_letter = len(message) >= 150 or (
            len(message) >= 60 and bool(AMOUNT_RE.search(message) or find_terms_in_text(message))
        )
        events: List[Dict[str, Any]] = []
        if looks_like_letter:
            events.append(SlotSet("letter_content", message))
            detected_sender = detect_sender(message)
            if detected_sender:
                events.append(SlotSet("sender", detected_sender))
        return events


class ActionExplainLetter(Action):
    """Explain recognised terms, amounts, and dates from the stored letter."""

    def name(self) -> str:
        return "action_explain_letter"

    def run(
        self,
        dispatcher: CollectingDispatcher,
        tracker: Tracker,
        domain: Dict[str, Any],
    ) -> List[Dict[str, Any]]:
        slot_letter = (tracker.get_slot("letter_content") or "").strip()
        latest = (tracker.latest_message.get("text") or "").strip()
        # Preserve the full raw user message if the LLM shortened it while filling the slot
        letter = latest if len(latest) > len(slot_letter) else slot_letter

        events: List[Dict[str, Any]] = []
        if letter and letter != slot_letter:
            events.append(SlotSet("letter_content", letter))

        detected_sender = detect_sender(letter)
        if detected_sender and not tracker.get_slot("sender"):
            events.append(SlotSet("sender", detected_sender))

        explanation = explain_letter(letter)
        if explanation is None:
            dispatcher.utter_message(
                text=(
                    "I'm sorry, I could not recognise any official terms in that text, so I "
                    "cannot explain it reliably. You can contact the organisation that sent "
                    "the letter—their phone number is normally printed at the top or bottom."
                )
            )
        else:
            dispatcher.utter_message(text=explanation)
        return events


def infer_tax_question_type(message: str) -> str:
    """Infer what the user is asking about a tax when the LLM omits tax_question_type."""
    norm = normalise(message)
    if re.search(r"\b(same|everyone|everybody|equal|fair|differ|depend|how much|calculate|rate)\b", norm):
        return "same_for_everyone"
    if re.search(r"\b(who pays|tenant|landlord|owner|renter|homeowner)\b", norm):
        return "who_pays"
    if re.search(r"\b(how to pay|pay|remission|waiver|kwijtschelding|instalment|installment|incasso|plan|reduce|afford)\b", norm):
        return "how_to_pay_or_reduce"
    return "what_is_it"


class ActionAnswerTaxQuestion(Action):
    """Answer questions about local Dutch taxes naturally based on tax type & question."""

    def name(self) -> str:
        return "action_answer_tax_question"

    def run(
        self,
        dispatcher: CollectingDispatcher,
        tracker: Tracker,
        domain: Dict[str, Any],
    ) -> List[Dict[str, Any]]:
        tax_type = tracker.get_slot("tax_type")
        latest_msg = tracker.latest_message.get("text") or ""
        inferred = infer_tax_question_type(latest_msg)
        # Prefer the current message's intent unless it is generic and a slot was set
        slot_q = tracker.get_slot("tax_question_type")
        question_type = inferred if (inferred != "what_is_it" or not slot_q or latest_msg) else slot_q
        municipality = tracker.get_slot("municipality") or tracker.get_slot("last_municipality")

        answer = build_tax_answer(tax_type, question_type, municipality=municipality)
        return [
            SlotSet("tax_question_type", None),
            SlotSet("tax_answer_text", answer),
            SlotSet("tax_details_given", False),
        ]


class ActionGiveTaxDetails(Action):
    """Provide deeper details for the currently discussed tax."""

    def name(self) -> str:
        return "action_give_tax_details"

    def run(
        self,
        dispatcher: CollectingDispatcher,
        tracker: Tracker,
        domain: Dict[str, Any],
    ) -> List[Dict[str, Any]]:
        if tracker.get_slot("tax_details_given"):
            municipality = tracker.get_slot("municipality") or tracker.get_slot("last_municipality")
            contact = (
                f"the Municipality of {municipality}"
                if municipality
                else "your municipality (for example Nijmegen on 14 024 or nijmegen.nl)"
            )
            no_more = (
                f"That is all the general information I have on this tax. For questions about "
                f"your personal bill, please contact {contact}."
            )
            return [SlotSet("tax_answer_text", no_more)]

        details = build_tax_details(tracker.get_slot("tax_type"))
        return [
            SlotSet("tax_answer_text", details),
            SlotSet("tax_details_given", True),
        ]


EU_EEA_COUNTRIES = {
    "austria", "belgium", "bulgaria", "croatia", "cyprus", "czechia", "czech republic",
    "denmark", "estonia", "finland", "france", "germany", "greece", "hungary",
    "iceland", "ireland", "italy", "latvia", "liechtenstein", "lithuania",
    "luxembourg", "malta", "netherlands", "norway", "poland", "portugal",
    "romania", "slovakia", "slovenia", "spain", "sweden", "switzerland",
}


class ActionEvaluatePermitRegistration(Action):
    """Determine residence permit and BRP/RNI registration rules from EU status & duration."""

    def name(self) -> str:
        return "action_evaluate_permit_registration"

    def run(
        self,
        dispatcher: CollectingDispatcher,
        tracker: Tracker,
        domain: Dict[str, Any],
    ) -> List[Dict[str, Any]]:
        eu_citizen = bool(tracker.get_slot("eu_citizen"))
        stay_duration = tracker.get_slot("stay_duration") or "more_than_4_months"
        nationality = tracker.get_slot("nationality")
        events: List[Dict[str, Any]] = []
        if nationality and normalise(nationality) in EU_EEA_COUNTRIES and not eu_citizen:
            eu_citizen = True
            events.append(SlotSet("eu_citizen", True))
        nat_prefix = f"As a citizen of {nationality}, " if nationality else ""

        if eu_citizen and stay_duration == "more_than_4_months":
            core = (
                "since you are an EU/EEA/Swiss citizen staying longer than 4 months, "
                "you do not need a residence permit. However, you must register in the municipal "
                "personal records database (BRP) within 5 days of arrival to get your BSN."
            )
        elif eu_citizen:
            core = (
                "since you are an EU/EEA/Swiss citizen staying 4 months or less, "
                "you do not need a residence permit and you do not have to register as a resident "
                "in the BRP. If you need a BSN (for example for work), you can register in the "
                "RNI (non-residents register) at an RNI municipality."
            )
        elif stay_duration == "more_than_4_months":
            core = (
                "since you are a non-EU/EEA citizen staying longer than 4 months, "
                "you will likely need a residence permit (verblijfsvergunning, and possibly an "
                "MVV entry visa) through the IND. After arriving, you must also register in the "
                "BRP at your municipality."
            )
        else:
            core = (
                "for a stay of 4 months or less as a non-EU/EEA citizen, you do not "
                "register as a resident in the BRP (though you may need a short-stay visa or "
                "work permit depending on your nationality and purpose). If you are allowed to "
                "work and need a BSN, you can register in the RNI."
            )
        msg = f"{nat_prefix}{core}" if nat_prefix else (core[0].upper() + core[1:])

        municipality = tracker.get_slot("municipality")
        if municipality:
            display, info, valid = normalize_municipality(municipality)
            if valid and display and info:
                msg += (
                    f"\n\nFor {display}, you can check registration steps and book an "
                    f"appointment at {info['registration_url']} (or call {info['phone']})."
                )
                events.extend([
                    SlotSet("municipality", display),
                    SlotSet("last_municipality", display),
                    SlotSet("municipality_valid", True),
                    SlotSet("municipality_website", info["registration_url"]),
                    SlotSet("municipality_housing_url", info["housing_url"]),
                    SlotSet("municipality_phone", info["phone"]),
                    SlotSet("municipality_attempts", 0),
                ])
        else:
            msg += (
                "\n\nIf you tell me which Dutch city or municipality you are moving to, I can "
                "share their registration website and contact details."
            )

        dispatcher.utter_message(text=msg)
        return events


class ActionLookupMunicipalityInfo(Action):
    """Validate/normalise municipality and store it cleanly in a session slot."""

    def name(self) -> str:
        return "action_lookup_municipality_info"

    def run(
        self,
        dispatcher: CollectingDispatcher,
        tracker: Tracker,
        domain: Dict[str, Any],
    ) -> List[Dict[str, Any]]:
        raw = tracker.get_slot("municipality")
        display, info, valid = normalize_municipality(raw)

        if not valid or not display or not info:
            attempts = (tracker.get_slot("municipality_attempts") or 0) + 1
            return [
                SlotSet("municipality", None),
                SlotSet("municipality_valid", False),
                SlotSet("municipality_attempts", attempts),
            ]

        return [
            SlotSet("municipality", display),
            SlotSet("last_municipality", display),
            SlotSet("municipality_valid", True),
            SlotSet("municipality_website", info["registration_url"]),
            SlotSet("municipality_housing_url", info["housing_url"]),
            SlotSet("municipality_phone", info["phone"]),
            SlotSet("municipality_attempts", 0),
        ]


class ActionEvaluateDigidMove(Action):
    """Explain when DigiD is required to report a move and how to proceed."""

    def name(self) -> str:
        return "action_evaluate_digid_move"

    def run(
        self,
        dispatcher: CollectingDispatcher,
        tracker: Tracker,
        domain: Dict[str, Any],
    ) -> List[Dict[str, Any]]:
        destination = tracker.get_slot("destination_city") or tracker.get_slot("municipality")
        stay_duration = tracker.get_slot("stay_duration") or "more_than_4_months"
        origin = tracker.get_slot("origin_city")
        reason = tracker.get_slot("move_reason")

        display, info, valid = normalize_municipality(destination)
        if not valid or not display or not info:
            attempts = (tracker.get_slot("municipality_attempts") or 0) + 1
            return [
                SlotSet("destination_city", None),
                SlotSet("municipality_valid", False),
                SlotSet("municipality_attempts", attempts),
            ]

        place_text = f" to {display}"
        if origin:
            place_text = f" from {origin} to {display}"
        reason_text = f" for {reason}" if reason else ""

        if stay_duration == "less_than_4_months":
            msg = (
                f"If you are staying{place_text}{reason_text} for 4 months or less, you normally "
                "do not register a residential move in the BRP. If you need a BSN, you register "
                "once in person at an RNI municipality (no DigiD needed beforehand)."
            )
        else:
            msg = (
                f"Yes—if you are moving{place_text}{reason_text} within the Netherlands and "
                "already have a BSN, the easiest way to report your move is online with DigiD on "
                "your new municipality's website (from 4 weeks before until 5 days after moving). "
                "If you are arriving from abroad or do not have a DigiD yet, you will need to "
                "book an in-person appointment at the city hall instead."
            )

        msg += f" You can start on {display}'s page: {info['registration_url']}."
        dispatcher.utter_message(text=msg)
        return [
            SlotSet("municipality", display),
            SlotSet("last_municipality", display),
            SlotSet("destination_city", display),
            SlotSet("municipality_valid", True),
            SlotSet("municipality_website", info["registration_url"]),
            SlotSet("municipality_housing_url", info["housing_url"]),
            SlotSet("municipality_phone", info["phone"]),
            SlotSet("municipality_attempts", 0),
        ]


class ActionHandleHousingIssue(Action):
    """Guide users with landlord or employer-housing issues to the right municipal desk."""

    def name(self) -> str:
        return "action_handle_housing_issue"

    def run(
        self,
        dispatcher: CollectingDispatcher,
        tracker: Tracker,
        domain: Dict[str, Any],
    ) -> List[Dict[str, Any]]:
        raw_city = tracker.get_slot("housing_municipality") or tracker.get_slot("municipality")
        display, info, valid = normalize_municipality(raw_city)
        housing_type = tracker.get_slot("housing_type")
        issue = tracker.get_slot("housing_issue_type") or "this landlord or employer housing issue"
        deduction = tracker.get_slot("housing_deduction")

        if not valid or not display or not info:
            attempts = (tracker.get_slot("municipality_attempts") or 0) + 1
            return [
                SlotSet("housing_municipality", None),
                SlotSet("municipality_valid", False),
                SlotSet("municipality_attempts", attempts),
            ]

        context_bits = issue
        if housing_type and housing_type.lower() not in context_bits.lower():
            context_bits = f"{housing_type} ({context_bits})"
        if deduction and deduction.lower() not in context_bits.lower():
            context_bits = f"{context_bits}, with {deduction} deducted"

        msg = (
            f"I'm sorry to hear that! For {context_bits} in {display}, you normally do not go "
            "to the police (unless there is immediate physical danger or threats, in which case "
            "call 112).\n\n"
            f"Instead, it is best to start with {display}'s Good Landlordship desk (Meldpunt Goed "
            f"Verhuurderschap) at {info['housing_url']} or by calling {info['phone']}.\n"
            "• If your employer deducts housing costs from your wages or the room is unsafe/"
            "overcrowded, you can also report this to the Netherlands Labour Authority "
            "(Nederlandse Arbeidsinspectie) or get free legal advice from Het Juridisch Loket.\n"
            "• For disputes about rent price or service costs, the Huurcommissie can help."
        )
        dispatcher.utter_message(text=msg)
        return [
            SlotSet("housing_municipality", display),
            SlotSet("last_municipality", display),
            SlotSet("municipality_valid", True),
            SlotSet("municipality_website", info["website"]),
            SlotSet("municipality_housing_url", info["housing_url"]),
            SlotSet("municipality_phone", info["phone"]),
            SlotSet("municipality_attempts", 0),
        ]


class ActionCountFailedAttempt(Action):
    """Counts 'could you rephrase?' turns so the bot can refer after 2 fails."""

    def name(self) -> str:
        return "action_count_failed_attempt"

    def run(
        self,
        dispatcher: CollectingDispatcher,
        tracker: Tracker,
        domain: Dict[str, Any],
    ) -> List[Dict[str, Any]]:
        count = (tracker.get_slot("rephrase_count") or 0) + 1
        return [SlotSet("rephrase_count", count)]
