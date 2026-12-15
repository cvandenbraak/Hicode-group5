"""Glossary, country and municipality data, plus the parsers built on them
(countries, municipalities, stay duration, tax type, terms in a letter)."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
import json
import re
from typing import Any, Dict, List, Optional, Tuple

from .nlp import (
    COUNTRY_STOPLIST,
    INVALID_MUNICIPALITY_WORDS,
    OFF_TOPIC_KEYWORDS,
    compact,
    damerau_levenshtein,
    fuzzy_score,
    is_gibberish,
    normalise,
)


DATA_DIR = Path(__file__).resolve().parent.parent / "data"


GLOSSARY_PATH = DATA_DIR / "glossary.json"


COUNTRIES_PATH = DATA_DIR / "countries.json"


MUNICIPALITIES_PATH = DATA_DIR / "municipalities.json"


UNRECOGNISED_LOG_PATH = Path(__file__).resolve().parent.parent / "evaluations" / "unrecognised_terms.jsonl"


MONTHS = (
    "januari|februari|maart|april|mei|juni|juli|augustus|september|oktober|november|december"
)


AMOUNT_RE = re.compile(
    r"(?:€|EUR|euro)\s?\d{1,3}(?:\.\d{3})*(?:,\d{2})?|\b\d{1,3}(?:\.\d{3})*,\d{2}\s?(?:euro|EUR)\b",
    re.I,
)


DATE_RE = re.compile(
    rf"\b\d{{1,2}}[-/]\d{{1,2}}[-/]\d{{2,4}}\b|\b\d{{1,2}}\s(?:{MONTHS})\s\d{{4}}\b",
    re.I,
)


def load_glossary(path: Path = GLOSSARY_PATH) -> Dict[str, Dict[str, Any]]:
    """Load the Dutch-English glossary from JSON."""
    with path.open("r", encoding="utf-8") as fh:
        return json.load(fh)


def load_countries(path: Path = COUNTRIES_PATH) -> Dict[str, Dict[str, Any]]:
    """Load world countries with EU/EEA status and aliases from JSON."""
    with path.open("r", encoding="utf-8") as fh:
        return json.load(fh)


def load_municipalities(path: Path = MUNICIPALITIES_PATH) -> Dict[str, Any]:
    """Load Dutch municipalities, aliases, and detailed contact info from JSON."""
    with path.open("r", encoding="utf-8") as fh:
        return json.load(fh)


GLOSSARY: Dict[str, Dict[str, Any]] = load_glossary()


COUNTRIES: Dict[str, Dict[str, Any]] = load_countries()


MUNI_DATA: Dict[str, Any] = load_municipalities()


MUNICIPALITIES: Dict[str, Dict[str, Any]] = dict(MUNI_DATA.get("detailed", {}))


MUNICIPALITY_ALIASES: Dict[str, str] = {
    normalise(k): normalise(v) for k, v in MUNI_DATA.get("aliases", {}).items() if v
}


ALL_DUTCH_MUNICIPALITIES: Dict[str, str] = {}


for _m_name in MUNI_DATA.get("municipalities", []):
    _m_norm = normalise(_m_name)
    if _m_norm:
        ALL_DUTCH_MUNICIPALITIES[_m_norm] = _m_name


for _det_key, _det_val in MUNICIPALITIES.items():
    _det_norm = normalise(_det_key)
    ALL_DUTCH_MUNICIPALITIES.setdefault(_det_norm, _det_val["display"])


def build_country_index() -> Tuple[Dict[str, Tuple[str, bool, str]], List[Tuple[str, str, bool]]]:
    """Build exact lookup map and candidate list for country matching."""
    exact_map: Dict[str, Tuple[str, bool, str]] = {}
    candidates: List[Tuple[str, str, bool]] = []
    seen = set()
    for canonical, info in COUNTRIES.items():
        is_eu = bool(info.get("eu_eea", False))
        norm_canon = normalise(canonical)
        if norm_canon:
            exact_map[norm_canon] = (canonical, is_eu, "exact")
            if (norm_canon, canonical) not in seen:
                seen.add((norm_canon, canonical))
                candidates.append((norm_canon, canonical, is_eu))
        for alias in info.get("aliases", []):
            norm_alias = normalise(alias)
            if norm_alias and norm_alias not in exact_map:
                exact_map[norm_alias] = (canonical, is_eu, "alias")
            if norm_alias and (norm_alias, canonical) not in seen:
                seen.add((norm_alias, canonical))
                candidates.append((norm_alias, canonical, is_eu))
    return exact_map, candidates


COUNTRY_EXACT_MAP, COUNTRY_CANDIDATES = build_country_index()


def build_name_index() -> List[Tuple[str, str]]:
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


NAME_INDEX: List[Tuple[str, str]] = build_name_index()


CARRIER_PREFIX_RE = re.compile(
    r"^(?:"
    r"yes|yess|yeah|yep|yup|no|noo|nope|nah|"
    r"actually|well|im|i am|i m|am|from|i come from|i am from|im from|i m from|"
    r"come from|originally from|born in|live in|living in|moving from|"
    r"citizen of|a citizen of|an|a|the|my country is|country is|nationality is|"
    r"my nationality is|passport from|i have a|i hold a|holding"
    r")\b[\s,:-]*",
    re.I,
)


CARRIER_SUFFIX_RE = re.compile(
    r"[\s,:-]*(?:citizen|citizenship|nationality|national|passport|country)$",
    re.I,
)


def strip_country_carriers(norm: str) -> str:
    cleaned = norm.strip()
    for _ in range(5):
        updated = CARRIER_PREFIX_RE.sub("", cleaned).strip()
        updated = CARRIER_SUFFIX_RE.sub("", updated).strip()
        if updated == cleaned:
            break
        cleaned = updated
    return cleaned


def fuzzy_match_country_token(cand: str) -> Tuple[Optional[str], Optional[bool], str]:
    """Fuzzy-match a single normalized country/nationality candidate string."""
    if not cand or cand in COUNTRY_STOPLIST:
        return None, None, "none"
    if cand in COUNTRY_EXACT_MAP:
        return COUNTRY_EXACT_MAP[cand]

    # Do not fuzzy-match very short inputs (< 4 chars) to avoid collisions
    if len(cand) < 4:
        return None, None, "none"

    best_canon: Optional[str] = None
    best_eu: Optional[bool] = None
    best_score = 0.0
    best_dl = 99
    best_target_len = 0

    for target, canonical, is_eu in COUNTRY_CANDIDATES:
        # 3-4 char countries (Oman, Iran, Mali, Cuba, Peru, Chad, Fiji, UK, USA) require exact match
        if len(target) < 5:
            continue
        if abs(len(cand) - len(target)) > 3:
            continue
        dl = damerau_levenshtein(cand, target)
        score = fuzzy_score(cand, target)
        if score > best_score or (score == best_score and dl < best_dl):
            best_score = score
            best_dl = dl
            best_canon = canonical
            best_eu = is_eu
            best_target_len = len(target)

    if best_canon is None:
        return None, None, "none"

    if best_score >= 0.80:
        return best_canon, best_eu, "fuzzy"
    if best_dl <= 1 and len(cand) >= 5 and best_target_len >= 5:
        return best_canon, best_eu, "fuzzy"
    if best_dl <= 2 and len(cand) >= 7 and best_score >= 0.78:
        return best_canon, best_eu, "fuzzy"
    return None, None, "none"


def resolve_country(raw: Optional[str]) -> Tuple[Optional[str], Optional[bool], str]:
    """Resolve a country or nationality string (including typos & demonyms).

    Returns (canonical_name, is_eu_eea, match_type) where match_type is
    'exact', 'alias', 'fuzzy', or 'none'.
    """
    norm = normalise(raw)
    if not norm or is_gibberish(raw):
        return None, None, "none"

    raw_tokens = set(norm.split())
    # Reject sentences with clear off-topic food/shopping/chat keywords (e.g. "order a chili", "I am hungry")
    if len(raw_tokens) >= 2 and (raw_tokens & OFF_TOPIC_KEYWORDS):
        return None, None, "none"

    # Reject standalone "hungry" inside a sentence, while allowing standalone typo check only if not "hungry"
    if norm in COUNTRY_STOPLIST or norm == "hungry":
        return None, None, "none"

    # Direct exact match before stripping carriers (handles "the netherlands", "the bahamas", etc.)
    if norm in COUNTRY_EXACT_MAP:
        return COUNTRY_EXACT_MAP[norm]

    cleaned = strip_country_carriers(norm)
    if cleaned and cleaned not in COUNTRY_STOPLIST and cleaned != "hungry":
        if cleaned in COUNTRY_EXACT_MAP:
            return COUNTRY_EXACT_MAP[cleaned]

        # If cleaned is short (<= 3 words), try fuzzy match on whole cleaned phrase
        cleaned_tokens = cleaned.split()
        if len(cleaned_tokens) <= 3:
            canon, is_eu, mtype = fuzzy_match_country_token(cleaned)
            if canon:
                return canon, is_eu, mtype

    # Sliding 1-3 word n-gram scan for exact matches in slightly longer sentences
    # (e.g. "actually I come from Poland in Europe")
    tokens = norm.split()
    if len(tokens) <= 10:
        for win in range(min(3, len(tokens)), 0, -1):
            for start in range(0, len(tokens) - win + 1):
                chunk = " ".join(tokens[start : start + win])
                if chunk in COUNTRY_STOPLIST or chunk == "hungry":
                    continue
                if chunk in COUNTRY_EXACT_MAP:
                    return COUNTRY_EXACT_MAP[chunk]

        # Fuzzy n-gram scan only when there are <= 6 tokens and no sentence noise
        if len(tokens) <= 6:
            for win in range(min(3, len(tokens)), 0, -1):
                for start in range(0, len(tokens) - win + 1):
                    chunk = " ".join(tokens[start : start + win])
                    if chunk in COUNTRY_STOPLIST or chunk == "hungry" or len(chunk) < 5:
                        continue
                    canon, is_eu, mtype = fuzzy_match_country_token(chunk)
                    if canon:
                        return canon, is_eu, mtype

    return None, None, "none"


YES_EXACT = {
    "yes",
    "yess",
    "ye",
    "yea",
    "yeah",
    "yep",
    "yup",
    "ya",
    "ja",
    "si",
    "oui",
    "true",
    "eu",
    "eea",
    "eu citizen",
    "european union",
    "i am",
    "im",
    "yes i am",
    "yeah i am",
    "yes im",
    "i am eu",
    "yes eu",
    "from eu",
    "from the eu",
    "yes from eu",
    "yes from the eu",
    "yes an eu country",
    "eu country",
    "correct",
    "indeed",
    "affirmative",
}


NO_EXACT = {
    "no",
    "noo",
    "nope",
    "nop",
    "nah",
    "nee",
    "non",
    "false",
    "not eu",
    "non eu",
    "non-eu",
    "no im not",
    "no i am not",
    "i am not",
    "im not",
    "not an eu citizen",
    "not eu citizen",
    "outside eu",
    "outside the eu",
    "not from eu",
    "not from the eu",
    "no not eu",
    "no non eu",
    "no thanks",
}


def parse_citizenship_input(raw: Optional[str]) -> Tuple[str, Optional[bool], Optional[str], str]:
    """Parse user answer to 'Are you a citizen of an EU/EEA country or Switzerland?'.

    Returns (kind, is_eu, canonical_country, match_type):
    - ("country", is_eu, canonical_country, match_type) if a country was named
    - ("bool", True|False, None, "exact") if yes/no was given without a country
    - ("invalid", None, None, "none") otherwise
    """
    norm = normalise(raw)
    if not norm or is_gibberish(raw):
        return "invalid", None, None, "none"

    # Always resolve country first so e.g. "No, Polan" or "Yes, Poland" gets the true EU status
    canon, is_eu, mtype = resolve_country(norm)
    if canon is not None and is_eu is not None:
        return "country", is_eu, canon, mtype

    if norm in YES_EXACT:
        return "bool", True, None, "exact"
    if norm in NO_EXACT:
        return "bool", False, None, "exact"

    # Handle phrasing like "yes I am an EU citizen" or "Yes, I am an EU/EEA citizen"
    if re.search(r"^(?:yes|yeah|yep|yup)\b", norm) and not (set(norm.split()) & OFF_TOPIC_KEYWORDS):
        if len(norm.split()) <= 9:
            return "bool", True, None, "exact"
    if re.search(r"^(?:no|nope|nah|not|non)\b", norm) and not (set(norm.split()) & OFF_TOPIC_KEYWORDS):
        if len(norm.split()) <= 9:
            return "bool", False, None, "exact"

    return "invalid", None, None, "none"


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
    for name, key in NAME_INDEX:
        c_name = compact(name)
        if norm == name or (len(norm_compact) >= 3 and norm_compact == c_name):
            return key, 1.0, "exact"

    # Guard short everyday English phrases (e.g. "dig it") from fuzzy-matching short keys like "digid"
    _short_english_stoplist = {"dig it", "big it", "did it"}

    # Whole-string fuzzy match (both spaced and compound-collapsed, with Damerau-Levenshtein)
    best_key: Optional[str] = None
    best_score = 0.0
    best_dl = 99
    best_name_len = 0
    if norm not in _short_english_stoplist:
        for name, key in NAME_INDEX:
            if len(name) < 4:
                continue
            c_name = compact(name)
            score = max(fuzzy_score(norm, name), fuzzy_score(norm_compact, c_name))
            dl = min(damerau_levenshtein(norm, name), damerau_levenshtein(norm_compact, c_name))
            if score > best_score or (score == best_score and dl < best_dl):
                best_score = score
                best_dl = dl
                best_key = key
                best_name_len = len(c_name)

    if best_key and (
        best_score >= 0.84
        or (best_dl <= 1 and len(norm_compact) >= 5 and best_name_len >= 5 and norm not in COUNTRY_STOPLIST)
    ):
        return best_key, max(best_score, 0.84), "fuzzy"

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
            if len(chunk) < 4 or chunk in _short_english_stoplist:
                continue
            chunk_compact = compact(chunk)
            for name, key in NAME_INDEX:
                if len(name) < 4:
                    continue
                score = max(fuzzy_score(chunk, name), fuzzy_score(chunk_compact, compact(name)))
                if score >= 0.82:
                    confident_matches.append((len(name), 0, score, key, "ngram_fuzzy"))
                if score > ngram_best_score:
                    ngram_best_score = score
                    ngram_best_key = key

    if confident_matches:
        confident_matches.sort(key=lambda item: (item[0], item[1], item[2]), reverse=True)
        _, _, best_conf, matched_key, matched_type = confident_matches[0]
        return matched_key, best_conf, matched_type

    # Choose the stronger candidate between full-string (>= 0.68) and n-gram (>= 0.75) for suggestion
    if best_key and best_score >= 0.68:
        return best_key, best_score, "suggestion"
    if ngram_best_key and ngram_best_score >= 0.75:
        return ngram_best_key, ngram_best_score, "suggestion"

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

    # Also scan unmatched spans for high-confidence fuzzy terms (>= 0.86, >= 6 chars)
    # so mixed queries like "BRP and rioolhefing" extract both exact and misspelled terms.
    if norm:
        masked = list(norm)
        for s, e in taken:
            for idx in range(s, e):
                masked[idx] = " "
        remainder = "".join(masked)
        rem_tokens = [(m.group(0), m.start()) for m in re.finditer(r"[a-z0-9]+", remainder)]
        max_w = min(4, len(rem_tokens))
        for win in range(max_w, 0, -1):
            for start in range(0, len(rem_tokens) - win + 1):
                chunk = " ".join(tok for tok, _ in rem_tokens[start : start + win])
                if len(chunk) < 6:
                    continue
                chunk_compact = compact(chunk)
                pos = rem_tokens[start][1]
                for name, key in NAME_INDEX:
                    if len(name) < 6 or key in first_seen:
                        continue
                    score = max(fuzzy_score(chunk, name), fuzzy_score(chunk_compact, compact(name)))
                    if score >= 0.86:
                        first_seen[key] = pos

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
    if re.search(r"\bcak\b", norm):
        return "cak"
    if re.search(r"municipal|gemeente|city hall|town hall|nijmegen|delft|arnhem|lingewaard|huissen", norm):
        return "municipality"
    return None


def build_municipality_info(key: str) -> Tuple[str, Dict[str, Any]]:
    """Build display name and info dict for a known Dutch municipality key."""
    if key in MUNICIPALITIES:
        info = MUNICIPALITIES[key]
        return info["display"], info
    display = ALL_DUTCH_MUNICIPALITIES[key]
    directory_url = "https://www.rijksoverheid.nl/onderwerpen/gemeenten"
    info = {
        "display": display,
        "website": directory_url,
        "registration_url": directory_url,
        "housing_url": directory_url,
        "phone": "your municipality's general phone number (often 14 + area code, or call 1400 for general government info)",
    }
    return display, info


MUNI_PREFIX_RE = re.compile(
    r"^(?:municipality of|gemeente|city of|town of|moving to|move to|i live in|living in|live in|in|to|from)\s+",
    re.I,
)


def match_single_municipality(cand: str) -> Tuple[Optional[str], Optional[Dict[str, Any]], bool]:
    if not cand or cand in INVALID_MUNICIPALITY_WORDS or len(cand) < 3 or cand.isdigit():
        return None, None, False
    if cand in OFF_TOPIC_KEYWORDS or cand in COUNTRY_STOPLIST:
        return None, None, False

    canonical = MUNICIPALITY_ALIASES.get(cand, cand)
    if canonical in MUNICIPALITIES or canonical in ALL_DUTCH_MUNICIPALITIES:
        display, info = build_municipality_info(canonical)
        return display, info, True

    # Fuzzy match against all known Dutch municipalities and aliases
    if len(cand) < 4:
        return None, None, False

    all_keys = list(ALL_DUTCH_MUNICIPALITIES.keys()) + list(MUNICIPALITY_ALIASES.keys())
    best_match: Optional[str] = None
    best_score = 0.0
    best_dl = 99
    for target in all_keys:
        if len(target) < 4:
            continue
        if abs(len(cand) - len(target)) > 3:
            continue
        dl = damerau_levenshtein(cand, target)
        score = fuzzy_score(cand, target)
        if score > best_score or (score == best_score and dl < best_dl):
            best_score = score
            best_dl = dl
            best_match = target

    if best_match and (best_score >= 0.80 or (best_dl <= 1 and len(cand) >= 5)):
        resolved = MUNICIPALITY_ALIASES.get(best_match, best_match)
        if resolved in MUNICIPALITIES or resolved in ALL_DUTCH_MUNICIPALITIES:
            display, info = build_municipality_info(resolved)
            return display, info, True

    return None, None, False


def normalize_municipality(raw_city: Optional[str]) -> Tuple[Optional[str], Optional[Dict[str, Any]], bool]:
    """Normalize and strictly validate a Dutch municipality/city name.

    Returns (display_name, info_dict_or_none, is_valid).
    """
    norm = normalise(raw_city)
    if not norm or is_gibberish(raw_city):
        return None, None, False

    raw_tokens = set(norm.split())
    if len(raw_tokens) >= 2 and (raw_tokens & OFF_TOPIC_KEYWORDS):
        return None, None, False

    cleaned = norm
    for _ in range(3):
        updated = MUNI_PREFIX_RE.sub("", cleaned).strip()
        if updated == cleaned:
            break
        cleaned = updated

    if not cleaned or cleaned in INVALID_MUNICIPALITY_WORDS or len(cleaned) < 2 or cleaned.isdigit():
        return None, None, False

    display, info, valid = match_single_municipality(cleaned)
    if valid:
        return display, info, True

    # Scan 1-3 word n-grams inside short phrases (e.g. "I live in Nijmeegn", "I would like to move to Nijmegen")
    tokens = cleaned.split()
    if 2 <= len(tokens) <= 10:
        for win in range(min(3, len(tokens)), 0, -1):
            for start in range(0, len(tokens) - win + 1):
                chunk = " ".join(tokens[start : start + win])
                display, info, valid = match_single_municipality(chunk)
                if valid:
                    return display, info, True

    return None, None, False


AMBIGUOUS_SHORT_LOWER_BOUND_RE = re.compile(
    r"\b(?:longer|more|over|at\s+least)\s+(?:than\s+)?([1-3](?:[.,]\d+)?)\s*(?:months?|mnths?|moths?|monts?|mths?|mos?)\b",
    re.I,
)


STAY_YES_RE = re.compile(
    r"^(?:yes|yeah|yep|yup|sure|definitely|absolutely|of course|hell yeah|i am|yes i am|yes please)$",
    re.I,
)


STAY_NO_RE = re.compile(
    r"^(?:no|nope|nah|not really|no less|no shorter)$",
    re.I,
)


CORRECTION_SPLIT_RE = re.compile(
    r"\b(?:actually|but|instead|rather|meant|i\s+mean|correction|no\s+wait|wait|mistake)\b", re.I
)
_DURATION_UNIT_RE = re.compile(r"\b(years?|yrs?|months?|mnths?|weeks?|wks?|days?)\b", re.I)


def _normalise_duration_text(text: Optional[str]) -> str:
    """Lowercase text for duration parsing while preserving decimal numbers like 3.5 or 3,5."""
    if not text:
        return ""
    s = str(text).lower().strip()
    # Replace decimal comma between digits with dot, then keep dots between digits.
    s = re.sub(r"(?<=\d),(?=\d)", ".", s)
    s = re.sub(r"(?<!\d)\.(?!\d)", " ", s)
    s = re.sub(r"[^\w.\s-]", " ", s)
    s = re.sub(r"[\s-]+", " ", s).strip()
    for word, digit in NUMBER_WORDS.items():
        s = re.sub(rf"\b{word}\b", digit, s)
    s = re.sub(r"\bhalf\s+a\s+year\b", "6 months", s)
    s = re.sub(r"\ban?\s+(year|yr|yer|month|mnth|week|wk|day)\b", r"1 \1", s)
    return s


def extract_stay_days(text: Optional[str]) -> Optional[int]:
    """Return approximate stay length in days when an explicit numeric duration is stated."""
    norm = _normalise_duration_text(text)
    if not norm:
        return None
    parts = CORRECTION_SPLIT_RE.split(norm)
    target = parts[-1].strip() if len(parts) > 1 and parts[-1].strip() else norm
    m_day = re.search(r"\b(\d+)\s*(?:days?|dys?)\b", target)
    if m_day:
        return int(m_day.group(1))
    m_wk = re.search(r"\b(\d+(?:\.\d+)?)\s*(?:weeks?|weks?|wks?)\b", target)
    if m_wk:
        return int(round(float(m_wk.group(1)) * 7))
    m_mo = re.search(r"\b(\d+(?:\.\d+)?)\s*(?:months?|mnths?|moths?|monts?|mths?|mos?)\b", target)
    if m_mo:
        val = float(m_mo.group(1))
        if re.search(r"\band\s+a\s+half\b", target):
            val += 0.5
        return int(round(val * 30.5))
    return None


def parse_stay_duration(text: Optional[str]) -> Optional[str]:
    """Parse a stay duration, preferring the corrected part of "I said 3 months but actually 6"."""
    norm = _normalise_duration_text(text)
    parts = CORRECTION_SPLIT_RE.split(norm)
    if len(parts) > 1 and parts[-1].strip():
        tail = parts[-1]
        number = re.search(r"\b(\d+(?:\.\d+)?)\b", tail)
        unit = _DURATION_UNIT_RE.search(tail) or _DURATION_UNIT_RE.search(norm)
        if number and not _DURATION_UNIT_RE.search(tail) and unit:
            tail = f"{tail} {unit.group(1)}"
        corrected = _parse_stay_once(tail)
        if corrected:
            return corrected
    return _parse_stay_once(text)


def _parse_stay_once(text: Optional[str]) -> Optional[str]:
    if not text or is_gibberish(text):
        return None
    norm = _normalise_duration_text(text)
    if not norm:
        return None

    # Negated upper bounds first ("no more than 4 months", "not longer than 4 months")
    if re.search(
        r"\b(?:no\s+more|not\s+more|not\s+longer|not\s+over|not\s+above|not\s+exceed\w*|"
        r"less|under|below|up\s+to|at\s+most|shorter|max|maximum)\b[^0-9]*\b4\b(?:\s*(?:months?|mnths?|moths?|monts?|mths?|mos?)\b|(?!\s*(?:years?|yrs?|weeks?|wks?|days?)\b))",
        norm,
    ) or re.search(r"\b(4\s*m\w*\s*or\s*less|short\s*stay|short\s*term|short\s*sty)\b", norm):
        return "less_than_4_months"

    # Ambiguous bounds ("more than 4 weeks", "less than 4 years", "more than 2 months"): ask to clarify.
    if re.search(r"\b(?:longer|more|over|above|at\s+least)\b[^0-9]*\b\d+(?:\.\d+)?\s*(?:weeks?|wks?|days?)\b", norm):
        return None
    if re.search(r"\b(?:less|under|below|shorter|at\s+most|up\s+to|max|maximum)\b[^0-9]*\b\d+(?:\.\d+)?\s*(?:years?|yrs?)\b", norm):
        return None
    if AMBIGUOUS_SHORT_LOWER_BOUND_RE.search(norm):
        return None

    # Explicit comparisons with 4 months (requiring months or no conflicting unit)
    if re.search(
        r"\b(longer|more|over|above|exceed\w*)\b[^0-9]*\b4\b(?:\s*(?:months?|mnths?|moths?|monts?|mths?|mos?)\b|(?!\s*(?:years?|yrs?|weeks?|wks?|days?)\b))",
        norm,
    ) or re.search(
        r"\b(permanen\w*|permannt\w*|forever|indefinit\w*|long\s*term|longterm|settle|relocat\w*)\b", norm
    ):
        return "more_than_4_months"

    # Numeric durations with units (typo-tolerant unit spellings, preserving decimals)
    m_yr = re.search(r"\b(\d+(?:\.\d+)?)\s*(?:years?|yers?|yaers?|yrs?)\b", norm)
    if m_yr:
        val = float(m_yr.group(1))
        return "more_than_4_months" if val * 12.0 > 4.0 else "less_than_4_months"

    m_mo = re.search(r"\b(\d+(?:\.\d+)?)\s*(?:months?|mnths?|moths?|monts?|mths?|mos?)\b", norm)
    if m_mo:
        val = float(m_mo.group(1))
        if re.search(r"\band\s+a\s+half\b", norm):
            val += 0.5
        return "more_than_4_months" if val > 4.0 else "less_than_4_months"

    m_wk = re.search(r"\b(\d+(?:\.\d+)?)\s*(?:weeks?|weks?|wks?)\b", norm)
    if m_wk:
        val = float(m_wk.group(1))
        return "more_than_4_months" if val > 17.5 else "less_than_4_months"

    m_day = re.search(r"\b(\d+)\s*(?:days?|dys?)\b", norm)
    if m_day:
        val = int(m_day.group(1))
        return "more_than_4_months" if val > 122 else "less_than_4_months"

    # Degree / semester heuristics
    if re.search(r"\b(master|bachelor|phd|degree|full\s*time|job)\b", norm):
        return "more_than_4_months"

    # Direct yes/no replies to "Are you planning to stay longer than 4 months?"
    if STAY_YES_RE.match(norm):
        return "more_than_4_months"
    if STAY_NO_RE.match(norm):
        return "less_than_4_months"

    return None


def infer_tax_type(message: Optional[str]) -> Optional[str]:
    """Infer local tax type with typo tolerance for Dutch & English tax terms."""
    norm = normalise(message)
    if not norm:
        return None
    if re.search(r"\b(waste|wste|garbage|trash|afval\w*|m(?:u|ue)llsteuer|abfall\w*)\b", norm):
        return "waste_tax"
    if re.search(r"\b(sewage|sewge|sewer\w*|riool\w*)\b", norm):
        return "sewage_tax"
    if re.search(r"\b(property|proprty|ozb|woz|onroerende\w*)\b", norm):
        return "property_tax"
    if re.search(r"\b(water\s*board|water\s*tax|watr\s*tax|waterschap\w*|zuiverings\w*)\b", norm):
        return "water_tax"
    if re.search(r"\b(remission|remision|waiver|kwijtscheld\w*|payment\s*plan|betalings\w*|incasso|instalments?|installments?|termijn\w*|pay\w*\s+in\s+parts)\b", norm):
        return "remission_payment"
    if re.search(r"\b(rental|renting|tenants?|renters?)\b", norm) and re.search(r"\b(tax\w*|belasting\w*|charge\w*|fee\w*)\b", norm):
        return "rental_taxes"
    if re.search(r"\b(which|what)\s+(?:of\s+the\s+)?(?:local\s+|municipal\s+)?taxes\b", norm):
        return "rental_taxes"
    if re.search(r"\b(municipal\s*tax\w*|gemeent\w*\s*belasting\w*|aanslag\w*|local\s*tax\w*)\b", norm):
        return "municipal_taxes"

    # Fuzzy check against key Dutch/English tax words
    tax_lexicon = [
        ("afvalstoffenheffing", "waste_tax"),
        ("waste tax", "waste_tax"),
        ("rioolheffing", "sewage_tax"),
        ("sewage tax", "sewage_tax"),
        ("onroerendezaakbelasting", "property_tax"),
        ("property tax", "property_tax"),
        ("waterschapsbelasting", "water_tax"),
        ("water board tax", "water_tax"),
        ("kwijtschelding", "remission_payment"),
        ("tax remission", "remission_payment"),
        ("gemeentelijke belastingen", "municipal_taxes"),
    ]
    tokens = norm.split()
    for win in range(min(3, len(tokens)), 0, -1):
        for start in range(0, len(tokens) - win + 1):
            chunk = " ".join(tokens[start : start + win])
            if len(chunk) < 5:
                continue
            for target, ttype in tax_lexicon:
                if fuzzy_score(chunk, target) >= 0.80:
                    return ttype
    return None


TAX_LETTER_TERMS = {
    "aanslag",
    "aanslag gemeentelijke belastingen",
    "afvalstoffenheffing",
    "rioolheffing",
    "onroerendezaakbelasting",
    "ozb",
    "woz-waarde",
    "waterschapsbelasting",
    "zuiveringsheffing",
    "vervaldatum",
    "kwijtschelding",
    "betalingsregeling",
    "automatische incasso",
    "bezwaar",
}


def _redact_pii(text: Optional[str]) -> str:
    """Redact potential BSNs, IBANs, and emails before logging unrecognised terms."""
    if not text:
        return ""
    redacted = re.sub(r"\b[A-Z]{2}\d{2}\s?[A-Z]{4}\s?\d{4}\s?\d{4}\s?\d{2,}\b", "[IBAN]", text, flags=re.I)
    redacted = re.sub(r"\b[\w.+-]+@[\w-]+\.[\w.-]+\b", "[EMAIL]", redacted)
    redacted = re.sub(r"\b\d{9}\b", "[BSN]", redacted)
    return redacted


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
            "term_slot": _redact_pii(term_value),
            "raw_message": _redact_pii(raw_message),
        }
        with log_path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
    except OSError:
        pass


NON_NATIONALITY_COUNTRIES = {"Netherlands"}


COUNTRY_INTRO_RE = re.compile(
    r"\b(?:i\s*m|i\s+am|im|from|citizen\s+of|nationality\s+is|passport\s+(?:is\s+)?from|come\s+from|coming\s+from|"
    r"born\s+in|ich\s+bin)\s+(?:an?\s+|the\s+)?([a-z][a-z\s-]{2,30})",
    re.I,
)


DURATION_PHRASE_RE = re.compile(
    r"\b(?:(?:\d+(?:[.,]\d+)?|a|an|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|half\s+a)[\s-]*"
    r"(?:years?|yrs?|months?|mnths?|weeks?|wks?|days?)(?:\s+and\s+a\s+half)?|"
    r"permanen\w*|forever|indefinite\w*|long\s*term|short\s*term|short\s*stay)\b",
    re.I,
)


NUMBER_WORDS = {
    "one": "1", "two": "2", "three": "3", "four": "4", "five": "5", "six": "6", "seven": "7",
    "eight": "8", "nine": "9", "ten": "10", "eleven": "11", "twelve": "12",
}


def extract_country_from_text(text: Optional[str]) -> Tuple[Optional[str], Optional[bool]]:
    """Find the user's own country/nationality inside a longer sentence (never the Netherlands)."""
    norm = normalise(text)
    if not norm or is_gibberish(text):
        return None, None
    tokens = norm.split()

    # 1. Exact country/demonym n-grams anywhere in the message (e.g. "I'm Indian", "a US citizen").
    for win in (3, 2, 1):
        for start in range(0, max(0, len(tokens) - win + 1)):
            chunk = " ".join(tokens[start : start + win])
            if chunk in COUNTRY_STOPLIST or len(chunk) < 2:
                continue
            hit = COUNTRY_EXACT_MAP.get(chunk)
            if hit and hit[0] not in NON_NATIONALITY_COUNTRIES:
                return hit[0], hit[1]

    # "US citizen" / "US passport" ("us" alone is too ambiguous to be in the alias list)
    if re.search(r"\bus\s+(?:citizen\w*|national|passport)\b", norm):
        hit = COUNTRY_EXACT_MAP.get("usa")
        if hit:
            return hit[0], hit[1]

    # 2. Fuzzy match right after carrier phrases ("from marocco", "i am from philipines").
    for m in COUNTRY_INTRO_RE.finditer(norm):
        words = strip_country_carriers(m.group(1)).split()
        for win in (3, 2, 1):
            if len(words) < win:
                continue
            cand = " ".join(words[:win])
            if cand in COUNTRY_STOPLIST:
                continue
            # A Dutch city after "from" is a domestic origin, not a nationality.
            _, _, is_city = match_single_municipality(cand)
            if is_city:
                break
            canon, is_eu, _ = fuzzy_match_country_token(cand)
            if canon and canon not in NON_NATIONALITY_COUNTRIES:
                return canon, is_eu

    return None, None


def extract_duration_from_text(text: Optional[str]) -> Optional[str]:
    """Only use explicit durations from an opening message (not yes/no or job heuristics)."""
    norm = normalise(text)
    if not norm:
        return None
    m = DURATION_PHRASE_RE.search(norm)
    if not m:
        return None
    phrase = m.group(0)
    for word, digit in NUMBER_WORDS.items():
        phrase = re.sub(rf"\b{word}\b", digit, phrase)
    phrase = re.sub(r"\bhalf\s+a\s+year\b", "6 months", phrase)
    phrase = re.sub(r"\ban?\s+(month|week|day)\b", r"1 \1", phrase)
    return parse_stay_duration(phrase)


def extract_dutch_city(text: Optional[str], preps: str = "to|in|into|naar") -> Optional[str]:
    """Return a Dutch municipality named after 'to'/'in' (e.g. 'moving to Arnhem for a year')."""
    norm = normalise(text)
    if not norm:
        return None
    for m in re.finditer(rf"\b(?:{preps})\s+(?=([a-z][a-z\s'-]{{1,30}}))", norm):
        words = m.group(1).split()
        while words and words[0] in {"gemeente", "municipality", "city", "of", "the"}:
            words = words[1:]
        for win in (3, 2, 1):
            if len(words) < win:
                continue
            cand = " ".join(words[:win])
            display, info, valid = match_single_municipality(cand)
            if valid and display and info:
                return display
    return None


def is_domestic_move(text: Optional[str]) -> bool:
    """True for 'moving from <Dutch city> to <Dutch city>' style messages."""
    norm = normalise(text)
    m = re.search(r"\bfrom\s+([a-z][a-z\s'-]{1,30}?)\s+to\s+([a-z][a-z\s'-]{1,30})", norm)
    if not m:
        return False
    origin_words = m.group(1).split()
    for win in (3, 2, 1):
        if len(origin_words) >= win:
            _, _, valid = match_single_municipality(" ".join(origin_words[:win]))
            if valid:
                return True
    return False


def city_mentioned_in(text: Optional[str], display: Optional[str]) -> bool:
    """True if `display` (a validated municipality) is actually named in `text`, allowing typos."""
    if not text or not display:
        return False
    tokens = normalise(text).split()
    for win in (3, 2, 1):
        for start in range(0, max(0, len(tokens) - win + 1)):
            chunk = " ".join(tokens[start : start + win])
            if len(chunk) < 3:
                continue
            found, _, valid = match_single_municipality(chunk)
            if valid and found == display:
                return True
    return False


def infer_tax_question_type(message: str) -> str:
    """Infer what the user is asking about a tax when the LLM omits tax_question_type."""
    norm = normalise(message)
    if re.search(
        r"\b(how\s+often|how\s+many\s+month\w*|how\s+many\s+times|every\s+month|every\s+year|"
        r"once\s+a\s+year|per\s+year|yearly|annually|monthly|frequency|how\s+frequent\w*|when\s+do\s+i\s+pay)\b",
        norm,
    ):
        return "payment_frequency"
    if re.search(
        r"\b(separate|separately|on top of|part of|combined|already in|extra bill|additional|together|all in one)\b",
        norm,
    ) or (
        re.search(r"\b(included|include|includes|including|cover|covered|covers)\b", norm)
        and re.search(r"\b(aanslag|bill|bills|sewage|riool|water|ozb|property|municipal|gemeentelijke|same bill|one bill)\b", norm)
    ):
        return "whats_included"
    if re.search(r"\b(same|smame|everyone|evryone|everybody|equal|fair)\b", norm):
        return "same_for_everyone"
    if re.search(r"\b(differ|depend|depends|how much|calculate|rate|rates|cost|costs|family size|household size)\b", norm):
        return "amount_or_factors"
    if re.search(r"\b(who pays|tenant|tennt|landlord|landlrd|owner|renter|homeowner)\b", norm):
        return "who_pays"
    if re.search(
        r"\b(how to pay|how do i pay|how can i pay|pay in (?:parts|instal\w*|terms|one go|full)|pay monthly|pay at once|"
        r"remission|remision|waiver|kwijtscheld\w*|instalment\w*|installment\w*|"
        r"incasso|direct debit|payment plan|betalings\w*|reduce|afford|cannot pay|cant pay|struggle to pay|"
        r"waive\w*|no income|low income|not pay|"
        r"in parts|termijn\w*)\b",
        norm,
    ):
        return "how_to_pay_or_reduce"
    return "what_is_it"


ORIGIN_ABROAD_PHRASES = {
    "abroad",
    "outside the netherlands",
    "outside netherlands",
    "outside nl",
    "another country",
    "foreign country",
    "overseas",
}
