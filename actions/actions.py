"""Custom actions for SettleNL.

Knowledge data (such as the official Dutch-English glossary, world countries,
and Dutch municipalities) is stored in external data files under data/ so it
can be expanded without editing Python code. Session state is stored in
structured Rasa slots rather than searching raw chat logs.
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
COUNTRIES_PATH = DATA_DIR / "countries.json"
MUNICIPALITIES_PATH = DATA_DIR / "municipalities.json"
UNRECOGNISED_LOG_PATH = Path(__file__).resolve().parent.parent / "evaluations" / "unrecognised_terms.jsonl"

SETTLENL_SCOPE_TEXT = (
    "Sorry, I can't help with that specific request. Right now I can help you with:\n"
    "• Explaining terms from official Dutch letters and summarising pasted letters\n"
    "• Questions about local taxes (waste, sewage, property, water board, remission)\n"
    "• Residence permit and BRP/RNI registration requirements when moving to the Netherlands\n"
    "• DigiD requirements and steps for reporting a move\n"
    "• Where to report landlord or employer-housing issues"
)

INVALID_MUNICIPALITY_WORDS = {
    "yes",
    "no",
    "none",
    "null",
    "unset",
    "na",
    "n/a",
    "unspecified",
    "not specified",
    "not mentioned",
    "empty",
    "unknown",
    "idk",
    "dont know",
    "don't know",
    "not sure",
    "netherlands",
    "the netherlands",
    "nederland",
    "nl",
    "holland",
    "noord-holland",
    "noord holland",
    "zuid-holland",
    "zuid holland",
    "gelderland",
    "limburg",
    "brabant",
    "noord-brabant",
    "zeeland",
    "drenthe",
    "friesland",
    "flevoland",
    "overijssel",
    "city",
    "municipality",
    "gemeente",
    "blabla",
    "asdf",
    "pizza",
    "banana",
    "bicycle",
    "order",
    "weather",
}

COUNTRY_STOPLIST = {
    "yes",
    "no",
    "yeah",
    "yep",
    "nope",
    "nah",
    "none",
    "nothing",
    "unknown",
    "idk",
    "maybe",
    "pain",
    "plan",
    "gain",
    "rain",
    "main",
    "train",
    "brain",
    "chain",
    "plain",
    "stain",
    "child",
    "chill",
    "chat",
    "mail",
    "many",
    "some",
    "more",
    "less",
    "stay",
    "work",
    "move",
    "help",
    "good",
    "fine",
    "sure",
    "okay",
    "what",
    "when",
    "where",
    "pizza",
    "pasta",
    "burger",
    "food",
    "beer",
    "coffee",
    "water",
    "house",
    "home",
    "rent",
    "bank",
    "card",
    "city",
    "town",
    "year",
    "month",
    "week",
    "days",
    "order",
    "bike",
    "bicycle",
    "weather",
    "joke",
    "music",
    "song",
    "movie",
    "game",
    "blabla",
    "asdf",
    "eu",
    "eea",
    "non eu",
    "europe",
    "european",
    "abroad",
}

OFF_TOPIC_KEYWORDS = {
    "pizza",
    "burger",
    "pasta",
    "sushi",
    "sandwich",
    "fries",
    "taco",
    "kebab",
    "coffee",
    "beer",
    "wine",
    "order",
    "ordering",
    "deliver",
    "delivery",
    "bicycle",
    "bike",
    "weather",
    "forecast",
    "temperature",
    "joke",
    "riddle",
    "song",
    "music",
    "playlist",
    "poem",
    "movie",
    "recipe",
    "cook",
    "cooking",
    "flight",
    "hotel",
    "restaurant",
    "vacation",
    "football",
    "soccer",
    "homework",
    "bitcoin",
    "crypto",
    "hungry",
    "thirsty",
}

ORIGIN_CITY_REJECT_VERBS = {
    "would",
    "like",
    "want",
    "order",
    "buy",
    "buying",
    "please",
    "could",
    "should",
    "tell",
    "sing",
    "play",
    "book",
    "hello",
    "thanks",
}

GIBBERISH_TOKENS = {
    "asdf",
    "asdfg",
    "asdfgh",
    "qwer",
    "qwert",
    "qwerty",
    "qwertyuiop",
    "zxcv",
    "zxcvb",
    "zxcvbn",
    "zxcvbnm",
    "mnbvcxz",
    "qzxwvut",
    "qqqwww",
    "blabla",
    "blah",
    "blahblah",
    "blablabla",
    "zzz",
    "zzzz",
    "hm",
    "hmm",
    "hmmm",
    "uh",
    "uhh",
    "um",
    "umm",
    "idk",
    "wtf",
    "lol",
    "lmao",
    "xyz",
    "abc",
    "abcd",
    "asdfghjkl",
}

QWERTY_RUNS = (
    "qwer",
    "wert",
    "erty",
    "rtyu",
    "tyui",
    "yuio",
    "uiop",
    "asdf",
    "sdfg",
    "dfgh",
    "fghj",
    "ghjk",
    "hjkl",
    "zxcv",
    "xcvb",
    "cvbn",
    "vbnm",
    "mnbv",
    "nbvc",
    "bvcx",
    "vcxz",
    "poiu",
    "oiuy",
    "lkjh",
    "kjhg",
)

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


def damerau_levenshtein(a: str, b: str) -> int:
    """Optimal string alignment distance (treats adjacent transpositions as cost 1)."""
    la, lb = len(a), len(b)
    if la == 0:
        return lb
    if lb == 0:
        return la
    d = [[0] * (lb + 1) for _ in range(la + 1)]
    for i in range(la + 1):
        d[i][0] = i
    for j in range(lb + 1):
        d[0][j] = j
    for i in range(1, la + 1):
        for j in range(1, lb + 1):
            cost = 0 if a[i - 1] == b[j - 1] else 1
            best = min(
                d[i - 1][j] + 1,      # deletion
                d[i][j - 1] + 1,      # insertion
                d[i - 1][j - 1] + cost,  # substitution
            )
            if i > 1 and j > 1 and a[i - 1] == b[j - 2] and a[i - 2] == b[j - 1]:
                best = min(best, d[i - 2][j - 2] + 1)  # transposition
            d[i][j] = best
    return d[la][lb]


def _similarity(a: str, b: str) -> float:
    return difflib.SequenceMatcher(None, a, b).ratio()


def _fuzzy_score(a: str, b: str) -> float:
    """Combined similarity using SequenceMatcher and normalized Damerau-Levenshtein."""
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    seq = _similarity(a, b)
    max_len = max(len(a), len(b))
    dl_sim = 1.0 - (damerau_levenshtein(a, b) / max_len)
    return max(seq, dl_sim)


# ---------------------------------------------------------------------------
# External Knowledge Loaders (glossary, countries, Dutch municipalities)
# ---------------------------------------------------------------------------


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
_MUNI_DATA: Dict[str, Any] = load_municipalities()

MUNICIPALITIES: Dict[str, Dict[str, Any]] = dict(_MUNI_DATA.get("detailed", {}))
MUNICIPALITY_ALIASES: Dict[str, str] = {
    normalise(k): normalise(v) for k, v in _MUNI_DATA.get("aliases", {}).items() if v
}
ALL_DUTCH_MUNICIPALITIES: Dict[str, str] = {}
for _m_name in _MUNI_DATA.get("municipalities", []):
    _m_norm = normalise(_m_name)
    if _m_norm:
        ALL_DUTCH_MUNICIPALITIES[_m_norm] = _m_name
for _det_key, _det_val in MUNICIPALITIES.items():
    _det_norm = normalise(_det_key)
    ALL_DUTCH_MUNICIPALITIES.setdefault(_det_norm, _det_val["display"])

EU_EEA_COUNTRIES = {
    normalise(name)
    for name, info in COUNTRIES.items()
    if info.get("eu_eea")
}
# Also include Czech Republic alias for backwards-compatible membership checks
EU_EEA_COUNTRIES.add("czech republic")


def _build_country_index() -> Tuple[Dict[str, Tuple[str, bool, str]], List[Tuple[str, str, bool]]]:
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


COUNTRY_EXACT_MAP, COUNTRY_CANDIDATES = _build_country_index()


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


# ---------------------------------------------------------------------------
# Gibberish, Off-Topic, and Conversational Signal Classifiers
# ---------------------------------------------------------------------------


ALLOWED_ABBREVIATIONS = {
    "mnth",
    "mnths",
    "mth",
    "mths",
    "wk",
    "wks",
    "yr",
    "yrs",
    "nl",
    "bsn",
    "brp",
    "rni",
    "ozb",
    "woz",
    "ind",
    "uwv",
    "svb",
    "duo",
    "mvv",
    "thx",
    "thnx",
    "pls",
    "plz",
    "btw",
    "msg",
    "st",
    "dr",
    "mr",
    "ms",
    "eu",
    "uk",
    "usa",
}


def is_gibberish(text: Optional[str]) -> bool:
    """Detect non-alphabetic, keyboard-mash, vowelless, or repeated-character gibberish."""
    raw = (text or "").strip()
    if not raw:
        return True
    norm = normalise(raw)
    if not norm:
        return True
    alpha_only = re.sub(r"[^a-z]", "", norm)
    if not alpha_only:
        return True

    tokens = [t for t in norm.split() if t]
    if not tokens:
        return True

    gib_count = 0
    for tok in tokens:
        letters = re.sub(r"[^a-z]", "", tok)
        if not letters:
            # Pure numbers inside a multi-token phrase like "5 mnths" are not gibberish
            if len(tokens) == 1:
                gib_count += 1
            continue
        if letters in ALLOWED_ABBREVIATIONS:
            continue
        if letters in GIBBERISH_TOKENS:
            gib_count += 1
            continue
        if re.search(r"(.)\1\1", letters):
            gib_count += 1
            continue
        if any(run in letters for run in QWERTY_RUNS):
            gib_count += 1
            continue
        if len(letters) >= 4 and not re.search(r"[aeiouy]", letters):
            gib_count += 1
            continue
        if len(letters) >= 6 and re.fullmatch(r"(.{2})\1{2,}", letters):
            gib_count += 1
            continue

    # Single gibberish token, or majority of tokens are gibberish
    if len(tokens) == 1 and gib_count == 1:
        return True
    if gib_count >= max(1, (len(tokens) + 1) // 2) and gib_count == len(tokens):
        return True
    return False


_DOMAIN_SIGNAL_RE = re.compile(
    r"\b("
    r"tax|taxes|belasting\w*|aanslag\w*|heffing\w*|afval\w*|riool\w*|woz\w*|ozb|"
    r"kwijtscheld\w*|remission|waiver|incasso|betalings\w*|vervaldatum|herinnering|"
    r"aanmaning|dwangbevel|bezwaar\w*|waterschap\w*|zuiverings\w*|reinigings\w*|"
    r"pay|paying|paid|payment|amount|money|cost|costs|fee|fees|bill|bills|rate|rates|"
    r"same|everyone|everybody|equal|fair|reduce|afford|instalment\w*|installment\w*|"
    r"letter|letters|brief|envelope|document|term|terms|word|words|phrase|mean|means|meaning|explain|"
    r"permit|permits|verblijfs\w*|visa|mvv|ind|immigration|naturalis\w*|"
    r"brp|rni|bsn|burgerservice\w*|register\w*|inschrijv\w*|uittreksel|briefadres|"
    r"digid|digi-d|mijnoverheid|berichtenbox|login|password|credentials|"
    r"move|moving|moved|relocat\w*|verhui\w*|adres\w*|address|"
    r"municipality|municipal|gemeente|city hall|town hall|"
    r"landlord|tenant|renter|rent|rental|huur\w*|koop\w*|deposit|borg|waarborg\w*|"
    r"housing|overcrowd\w*|employer|wage|deduct\w*|intimidation|mould|mold|police|"
    r"meldpunt|verhuurderschap|arbeidsinspectie|juridisch|huurcommissie|servicekosten|"
    r"toeslag\w*|zorgverzekering|eigen risico|huisarts|inburgering|uwv|svb|duo|"
    r"geboorteakte|huwelijksakte|echtscheidingsakte|legalisatie|apostille|vertaler|"
    r"dutch|netherlands|nederland|nl|citizen|citizenship|eu|eea|european|nationality|passport|"
    r"settle\w*|help|capabilities|topics"
    r")\b",
    re.I,
)

_REPLY_SIGNAL_RE = re.compile(
    r"\b("
    r"yes|yess|ye|yea|yeah|yep|yup|ya|ja|si|oui|sure|ok|okay|alright|please|pls|"
    r"got it|clear|understand|understood|thanks|thank|thx|thnx|ty|bedankt|"
    r"no|noo|nope|nop|nah|nee|not|never|dont|don't|nothing|none|neither|"
    r"done|all|thats all|that's all|thats it|that's it|fine|good|great|cool|set|"
    r"bye|goodbye|later|skip|cancel|stop|nevermind|never mind|"
    r"more|another|other|next|again|details|detail|info|information|guide|steps|step|"
    r"checklist|link|website|myself|own|check|share|paste|"
    r"what do you mean|how|why|correct|right|wrong|that one|this one|"
    r"month|months|mnth|mnths|moth|moths|week|weeks|wk|wks|year|years|yr|yrs|day|days|"
    r"longer|shorter|less|under|over|permanent\w*|permannt\w*|forever|indefinite\w*|"
    r"short|long|temporary|temp|semester|exchange|degree|master\w*|bachelor\w*|phd|"
    r"job|work|working|study|studying|university|uni|family|partner|spouse|personal|"
    r"internship|research|abroad|overseas|outside"
    r")\b",
    re.I,
)


def has_domain_signal(text: Optional[str]) -> bool:
    """Return True if text contains any SettleNL topic cue (excluding bare city names)."""
    norm = normalise(text)
    if not norm:
        return False
    if _DOMAIN_SIGNAL_RE.search(norm):
        return True
    # Also recognize fuzzy Dutch glossary terms in domain check (excluding suggestions)
    key, score, match_type = lookup_term_match(norm)
    if key and match_type in {"exact", "phrase", "fuzzy", "ngram_fuzzy"} and score >= 0.84:
        return True
    return False


def has_conversational_reply_signal(text: Optional[str]) -> bool:
    """Return True if text looks like a plausible answer to a SettleNL prompt."""
    norm = normalise(text)
    if not norm:
        return False
    if _REPLY_SIGNAL_RE.search(norm):
        return True
    if _DOMAIN_SIGNAL_RE.search(norm):
        return True
    # Pure numeric duration reply like "3" or "6"
    if re.fullmatch(r"\d{1,3}", norm):
        return True
    country, _, _ = resolve_country(norm)
    if country:
        return True
    _, _, muni_valid = normalize_municipality(norm)
    if muni_valid:
        return True
    return False


def _has_real_words(norm: str, min_words: int = 2) -> bool:
    words = [re.sub(r"[^a-z]", "", tok) for tok in norm.split()]
    valid_words = [w for w in words if len(w) >= 1 and (len(w) <= 2 or re.search(r"[aeiouy]", w))]
    return len(valid_words) >= min_words


def has_off_topic_override(text: Optional[str]) -> bool:
    """Return True when text contains clear off-topic request cues without domain signal."""
    norm = normalise(text)
    if not norm:
        return False
    tokens = set(norm.split())
    # "order a pizza to my BRP address": a strong off-topic word wins over an in-scope word.
    if tokens & _STRONG_OFF_TOPIC:
        return True
    if has_domain_signal(norm):
        return False
    if tokens & OFF_TOPIC_KEYWORDS:
        return True
    if re.search(r"\b(buy|purchase)\s+(a|an|some|used)\b", norm):
        return True
    return False


def is_clearly_off_topic(text: Optional[str]) -> bool:
    """Return True for coherent non-gibberish sentences clearly outside SettleNL's scope."""
    if not text or not text.strip():
        return False
    if is_gibberish(text):
        return False
    if has_off_topic_override(text):
        return True
    norm = normalise(text)
    if not _has_real_words(norm, min_words=2):
        return False
    if has_conversational_reply_signal(norm):
        return False
    return True


def is_top_level_off_topic(text: Optional[str]) -> bool:
    """Classify top-level unhandled messages as out-of-scope vs gibberish/unclear."""
    if not text or not text.strip():
        return False
    if is_gibberish(text):
        return False
    if has_off_topic_override(text):
        return True
    norm = normalise(text)
    if not _has_real_words(norm, min_words=2):
        return False
    if has_domain_signal(norm):
        return False
    return True


# ---------------------------------------------------------------------------
# Country / EU-EEA Citizenship Resolution
# ---------------------------------------------------------------------------


_CARRIER_PREFIX_RE = re.compile(
    r"^(?:"
    r"yes|yess|yeah|yep|yup|no|noo|nope|nah|"
    r"actually|well|im|i am|i m|am|from|i come from|i am from|im from|i m from|"
    r"come from|originally from|born in|live in|living in|moving from|"
    r"citizen of|a citizen of|an|a|the|my country is|country is|nationality is|"
    r"my nationality is|passport from|i have a|i hold a|holding"
    r")\b[\s,:-]*",
    re.I,
)
_CARRIER_SUFFIX_RE = re.compile(
    r"[\s,:-]*(?:citizen|citizenship|nationality|national|passport|country)$",
    re.I,
)


def _strip_country_carriers(norm: str) -> str:
    cleaned = norm.strip()
    for _ in range(5):
        updated = _CARRIER_PREFIX_RE.sub("", cleaned).strip()
        updated = _CARRIER_SUFFIX_RE.sub("", updated).strip()
        if updated == cleaned:
            break
        cleaned = updated
    return cleaned


def _fuzzy_match_country_token(cand: str) -> Tuple[Optional[str], Optional[bool], str]:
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
        score = _fuzzy_score(cand, target)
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

    cleaned = _strip_country_carriers(norm)
    if cleaned and cleaned not in COUNTRY_STOPLIST and cleaned != "hungry":
        if cleaned in COUNTRY_EXACT_MAP:
            return COUNTRY_EXACT_MAP[cleaned]

        # If cleaned is short (<= 3 words), try fuzzy match on whole cleaned phrase
        cleaned_tokens = cleaned.split()
        if len(cleaned_tokens) <= 3:
            canon, is_eu, mtype = _fuzzy_match_country_token(cleaned)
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
                    canon, is_eu, mtype = _fuzzy_match_country_token(chunk)
                    if canon:
                        return canon, is_eu, mtype

    return None, None, "none"


_YES_EXACT = {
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

_NO_EXACT = {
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

    if norm in _YES_EXACT:
        return "bool", True, None, "exact"
    if norm in _NO_EXACT:
        return "bool", False, None, "exact"

    # Handle phrasing like "yes I am an EU citizen" or "no I am not from the EU"
    if re.search(r"^(?:yes|yeah|yep|yup)\b", norm) and not (set(norm.split()) & OFF_TOPIC_KEYWORDS):
        if len(norm.split()) <= 6:
            return "bool", True, None, "exact"
    if re.search(r"^(?:no|nope|nah|not|non)\b", norm) and not (set(norm.split()) & OFF_TOPIC_KEYWORDS):
        if len(norm.split()) <= 6:
            return "bool", False, None, "exact"

    return "invalid", None, None, "none"


# ---------------------------------------------------------------------------
# Glossary Matching & Letter Explanation
# ---------------------------------------------------------------------------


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

    # Whole-string fuzzy match (both spaced and compound-collapsed, with Damerau-Levenshtein)
    best_key: Optional[str] = None
    best_score = 0.0
    best_dl = 99
    best_name_len = 0
    for name, key in NAME_INDEX:
        if len(name) < 4:
            continue
        c_name = compact(name)
        score = max(_fuzzy_score(norm, name), _fuzzy_score(norm_compact, c_name))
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
            if len(chunk) < 4:
                continue
            chunk_compact = compact(chunk)
            for name, key in NAME_INDEX:
                if len(name) < 4:
                    continue
                score = max(_fuzzy_score(chunk, name), _fuzzy_score(chunk_compact, compact(name)))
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

    # Fallback: if no exact terms found in a manually typed letter with typos,
    # scan 1-4 word n-grams >= 6 chars for high-confidence fuzzy matches (>= 0.86).
    if not first_seen and norm:
        tokens = norm.split()
        max_w = min(4, len(tokens))
        for win in range(max_w, 0, -1):
            for start in range(0, len(tokens) - win + 1):
                chunk = " ".join(tokens[start : start + win])
                if len(chunk) < 6:
                    continue
                chunk_compact = compact(chunk)
                for name, key in NAME_INDEX:
                    if len(name) < 6:
                        continue
                    score = max(_fuzzy_score(chunk, name), _fuzzy_score(chunk_compact, compact(name)))
                    if score >= 0.86 and key not in first_seen:
                        first_seen[key] = start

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


# ---------------------------------------------------------------------------
# Dutch Municipality Normalization & Strict Validation
# ---------------------------------------------------------------------------


def _build_municipality_info(key: str) -> Tuple[str, Dict[str, Any]]:
    """Build display name and info dict for a known Dutch municipality key."""
    if key in MUNICIPALITIES:
        info = MUNICIPALITIES[key]
        return info["display"], info
    display = ALL_DUTCH_MUNICIPALITIES[key]
    slug = re.sub(r"[^a-z0-9]", "", compact(display))
    info = {
        "display": display,
        "website": f"https://www.{slug}.nl",
        "registration_url": f"https://www.{slug}.nl",
        "housing_url": f"https://www.{slug}.nl",
        "phone": "your municipality's general phone number (often 14 + area code)",
    }
    return display, info


_MUNI_PREFIX_RE = re.compile(
    r"^(?:municipality of|gemeente|city of|town of|moving to|move to|i live in|living in|live in|in|to|from)\s+",
    re.I,
)


def _match_single_municipality(cand: str) -> Tuple[Optional[str], Optional[Dict[str, Any]], bool]:
    if not cand or cand in INVALID_MUNICIPALITY_WORDS or len(cand) < 3 or cand.isdigit():
        return None, None, False
    if cand in OFF_TOPIC_KEYWORDS or cand in COUNTRY_STOPLIST:
        return None, None, False

    canonical = MUNICIPALITY_ALIASES.get(cand, cand)
    if canonical in MUNICIPALITIES or canonical in ALL_DUTCH_MUNICIPALITIES:
        display, info = _build_municipality_info(canonical)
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
        score = _fuzzy_score(cand, target)
        if score > best_score or (score == best_score and dl < best_dl):
            best_score = score
            best_dl = dl
            best_match = target

    if best_match and (best_score >= 0.80 or (best_dl <= 1 and len(cand) >= 5)):
        resolved = MUNICIPALITY_ALIASES.get(best_match, best_match)
        if resolved in MUNICIPALITIES or resolved in ALL_DUTCH_MUNICIPALITIES:
            display, info = _build_municipality_info(resolved)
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
        updated = _MUNI_PREFIX_RE.sub("", cleaned).strip()
        if updated == cleaned:
            break
        cleaned = updated

    if not cleaned or cleaned in INVALID_MUNICIPALITY_WORDS or len(cleaned) < 2 or cleaned.isdigit():
        return None, None, False

    display, info, valid = _match_single_municipality(cleaned)
    if valid:
        return display, info, True

    # Scan 1-3 word n-grams inside short phrases (e.g. "I live in Nijmeegn", "I would like to move to Nijmegen")
    tokens = cleaned.split()
    if 2 <= len(tokens) <= 10:
        for win in range(min(3, len(tokens)), 0, -1):
            for start in range(0, len(tokens) - win + 1):
                chunk = " ".join(tokens[start : start + win])
                display, info, valid = _match_single_municipality(chunk)
                if valid:
                    return display, info, True

    return None, None, False


# ---------------------------------------------------------------------------
# Duration, Tax Type, and Letter Parsers
# ---------------------------------------------------------------------------


_AMBIGUOUS_SHORT_LOWER_BOUND_RE = re.compile(
    r"\b(?:longer|more|over|at\s+least)\s+(?:than\s+)?([1-3](?:[.,]\d+)?)\s*(?:months?|mnths?|moths?|monts?|mths?|mos?)\b",
    re.I,
)
_STAY_YES_RE = re.compile(
    r"^(?:yes|yeah|yep|yup|sure|definitely|absolutely|of course|hell yeah|i am|yes i am|yes please)$",
    re.I,
)
_STAY_NO_RE = re.compile(
    r"^(?:no|nope|nah|not really|no less|no shorter)$",
    re.I,
)


def parse_stay_duration(text: Optional[str]) -> Optional[str]:
    """Deterministically parse stay duration from natural or misspelled input."""
    norm = normalise(text)
    if not norm or is_gibberish(text):
        return None

    # Explicit comparisons with 4 months
    if re.search(r"\b(longer|more|over|above|exceed\w*)\b.*\b4\b", norm) or re.search(
        r"\b(permanen\w*|permannt\w*|forever|indefinit\w*|long\s*term|longterm|settle|relocat\w*)\b", norm
    ):
        return "more_than_4_months"
    if re.search(r"\b(less|under|below|up to|at most|shorter|max|maximum)\b.*\b4\b", norm) or re.search(
        r"\b(4\s*m\w*\s*or\s*less|short\s*stay|short\s*term|short\s*sty)\b", norm
    ):
        return "less_than_4_months"

    # Ambiguous lower bounds like "longer than 2 months" or "more than 3 months"
    # could be either <= 4 months or > 4 months — ask to clarify instead of guessing.
    if _AMBIGUOUS_SHORT_LOWER_BOUND_RE.search(norm):
        return None

    # Numeric durations with units (typo-tolerant unit spellings)
    m_yr = re.search(r"\b(\d+(?:[.,]\d+)?)\s*(?:years?|yers?|yaers?|yrs?)\b", norm)
    if m_yr:
        val = float(m_yr.group(1).replace(",", "."))
        return "more_than_4_months" if val * 12.0 > 4.0 else "less_than_4_months"
    if re.search(r"\b(?:a|one)\s+(?:year|yr|yer)\b", norm):
        return "more_than_4_months"

    m_mo = re.search(r"\b(\d+(?:[.,]\d+)?)\s*(?:months?|mnths?|moths?|monts?|mths?|mos?)\b", norm)
    if m_mo:
        val = float(m_mo.group(1).replace(",", "."))
        return "more_than_4_months" if val > 4.0 else "less_than_4_months"

    m_wk = re.search(r"\b(\d+(?:[.,]\d+)?)\s*(?:weeks?|weks?|wks?)\b", norm)
    if m_wk:
        val = float(m_wk.group(1).replace(",", "."))
        return "more_than_4_months" if val > 17.5 else "less_than_4_months"

    m_day = re.search(r"\b(\d+)\s*(?:days?|dys?)\b", norm)
    if m_day:
        val = int(m_day.group(1))
        return "more_than_4_months" if val > 122 else "less_than_4_months"

    # Degree / semester heuristics
    if re.search(r"\b(master|bachelor|phd|degree|full\s*time|job)\b", norm):
        return "more_than_4_months"

    # Direct yes/no replies to "Are you planning to stay longer than 4 months?"
    if _STAY_YES_RE.match(norm):
        return "more_than_4_months"
    if _STAY_NO_RE.match(norm):
        return "less_than_4_months"

    return None


def infer_tax_type(message: Optional[str]) -> Optional[str]:
    """Infer local tax type with typo tolerance for Dutch & English tax terms."""
    norm = normalise(message)
    if not norm:
        return None
    if re.search(r"\b(waste|wste|garbage|trash|afval\w*)\b", norm):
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
                if _fuzzy_score(chunk, target) >= 0.80:
                    return ttype
    return None


_TAX_LETTER_TERMS = {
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


_NATIONAL_LETTER_STEPS: Dict[str, List[str]] = {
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
    is_tax_bill = (bool(terms & _TAX_LETTER_TERMS) or bool(amounts)) and not (
        is_toeslagen or is_health_insurance or is_brp_address_check or national
    )
    if national and not is_toeslagen:
        steps.extend(_NATIONAL_LETTER_STEPS[national])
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
    if term_set & _TAX_LETTER_TERMS or amounts:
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


# ---------------------------------------------------------------------------
# Custom Actions — Pattern Handlers (Chitchat & CannotHandle)
# ---------------------------------------------------------------------------


_GRATITUDE_RE = re.compile(
    r"\b(thanks|thank you|thank|thx|thnx|ty|bedankt|dank je|dankjewel|appreciate|helpful|awesome|great|nice|cheers)\b",
    re.I,
)
_SMALL_TALK_RE = re.compile(
    r"\b(how are you|how s it going|whats up|what s up|who are you|what are you|your name|"
    r"are you a bot|are you human|are you ai|funny bot|good bot|nice bot|smart bot|good job|well done)\b",
    re.I,
)


class ActionHandleChitchat(Action):
    """Distinguish genuine small talk / gratitude / mid-flow 'why' questions from off-topic & gibberish."""

    def name(self) -> str:
        return "action_handle_chitchat"

    def run(
        self,
        dispatcher: CollectingDispatcher,
        tracker: Tracker,
        domain: Dict[str, Any],
    ) -> List[Dict[str, Any]]:
        message = (tracker.latest_message.get("text") or "").strip()
        norm = normalise(message)
        tokens = set(norm.split())

        # 1a. "not sure" while we're asking about the length of stay (nationality already known)
        if (
            tracker.get_slot("nationality_valid")
            and not tracker.get_slot("stay_duration_valid")
            and _EU_UNCERTAINTY_RE.search(norm)
            and not (tokens & {"eu", "eea", "country", "countries"})
        ):
            dispatcher.utter_message(
                text=(
                    "No problem—just go by your current plan. The key threshold is **4 months**: "
                    "longer than 4 months means BRP registration; 4 months or less means RNI if you need a BSN."
                )
            )
            return [SlotSet("rephrase_count", 0)]

        # 1b. Mid-flow EU/EEA country list clarification ("idk what's in the eu?")
        if _EU_UNCERTAINTY_RE.search(norm):
            dispatcher.utter_message(
                text=(
                    "No problem! The EU/EEA includes the 27 EU countries (such as France, Germany, "
                    "Italy, Spain, Poland, Belgium, etc.) plus Norway, Iceland, Liechtenstein, and "
                    "Switzerland. You don't need to know—just tell me which country your passport "
                    "is from and I'll check for you!"
                )
            )
            return [SlotSet("rephrase_count", 0)]

        # 1. Mid-flow clarification questions ("Why do you need to know if I'm an EU citizen?")
        if re.search(r"\bwhy\b", norm) and (
            tokens
            & {
                "need",
                "ask",
                "asking",
                "want",
                "know",
                "eu",
                "eea",
                "citizen",
                "country",
                "nationality",
                "stay",
                "month",
                "months",
                "city",
                "municipality",
                "location",
                "reason",
            }
        ):
            if tokens & {"eu", "eea", "citizen", "country", "nationality"}:
                dispatcher.utter_message(
                    text=(
                        "I ask because EU/EEA and Swiss citizens do not need a Dutch residence "
                        "permit, whereas non-EU citizens staying longer than 4 months usually do."
                    )
                )
            elif tokens & {"stay", "month", "months", "long", "duration"}:
                dispatcher.utter_message(
                    text=(
                        "I ask because stays longer than 4 months require resident registration "
                        "in the BRP, while stays of 4 months or less use the non-residents "
                        "register (RNI) if you need a BSN."
                    )
                )
            elif tokens & {"city", "municipality", "location"}:
                dispatcher.utter_message(
                    text=(
                        "I ask because local taxes, registration links, and landlord reporting "
                        "desks depend on your specific Dutch municipality."
                    )
                )
            else:
                dispatcher.utter_message(
                    text=(
                        "I only ask for basic details needed to give you the right Dutch rules "
                        "and local municipality links—please never share personal details like "
                        "your name, BSN, or DigiD login."
                    )
                )
            return [SlotSet("rephrase_count", 0)]

        # 2. Gibberish mistakenly routed to chitchat -> run rephrase/referral loop
        if is_gibberish(message):
            count = (tracker.get_slot("rephrase_count") or 0) + 1
            if count > 2:
                last_muni = tracker.get_slot("last_municipality")
                phone = tracker.get_slot("municipality_phone")
                website = tracker.get_slot("municipality_website")
                if last_muni and phone and website:
                    dispatcher.utter_message(
                        text=(
                            f"I'm sorry, I'm still having trouble understanding. You can contact "
                            f"the Municipality of {last_muni} ({phone} or {website}), or try "
                            "asking your question in another way."
                        )
                    )
                else:
                    dispatcher.utter_message(
                        text=(
                            "I'm sorry, I'm still having trouble understanding. For personal "
                            "help, you can contact your local municipality (for example Nijmegen "
                            "on 14 024 or nijmegen.nl) or call 1400 for general government "
                            "information. You can also try asking me in a different way."
                        )
                    )
                return [SlotSet("rephrase_count", 0)]
            dispatcher.utter_message(text="Sorry, I didn't quite catch that—could you rephrase it?")
            return [SlotSet("rephrase_count", count)]

        # 3. Genuine gratitude (without off-topic request words)
        if _GRATITUDE_RE.search(norm) and not (tokens & OFF_TOPIC_KEYWORDS):
            dispatcher.utter_message(
                text=(
                    "You're welcome! I'm here whenever you have a question about official Dutch "
                    "letters or terms, local taxes, permits and registration, DigiD/moving, "
                    "or housing issues."
                )
            )
            return [SlotSet("rephrase_count", 0)]

        # 4. Genuine social small talk / bot identity (no trailing '?' to avoid double-questions)
        if _SMALL_TALK_RE.search(norm) and not (tokens & OFF_TOPIC_KEYWORDS):
            dispatcher.utter_message(
                text=(
                    "I'm SettleNL, an assistant that helps newcomers in the Netherlands with "
                    "official Dutch letters and terms, local taxes, permits and registration, "
                    "DigiD/moving, and housing issues."
                )
            )
            return [SlotSet("rephrase_count", 0)]

        # 5. In-scope recoveries (goodbye, referrals, scams, terms, taxes...) before the scope text
        recovered = _try_deterministic_in_scope_recovery(message)
        if recovered:
            dispatcher.utter_message(text=recovered)
            return [SlotSet("rephrase_count", 0)]

        # 6. Everything else (e.g. "I would like to order a pizza", "Where can I buy a used bicycle?")
        dispatcher.utter_message(text=SETTLENL_SCOPE_TEXT)
        return [SlotSet("rephrase_count", 0)]


_GREET_RE = re.compile(
    r"^(?:hi|hiya|heya|hey|hello|hallo|hoi|yo|howdy|greetings|good\s+(?:morning|afternoon|evening)|"
    r"hi\s+there|hello\s+there|hey\s+there)\b",
    re.I,
)

_GREET_TEXT = (
    "Hi! I'm SettleNL. I help newcomers to the Netherlands understand official Dutch "
    "letters and terms, local taxes, permits and municipal registration, DigiD and "
    "reporting a move, and where to report housing issues. What can I help you with today?"
)

_CAPABILITIES_TEXT = (
    "Here is what I can help you with:\n"
    "1. **Official letters & Dutch terms**: explain terms like 'aanslag gemeentelijke belastingen', 'BRP', or 'kwijtschelding', or read a letter you paste here.\n"
    "2. **Local taxes**: answer questions about waste tax, sewage tax, property tax (OZB), water board tax, payment plans, and tax remission.\n"
    "3. **Moving to the Netherlands**: check whether you likely need a residence permit and whether to register in the BRP or RNI.\n"
    "4. **Reporting a move & DigiD**: check when you need DigiD to report a move and guide you through the steps (without ever asking for your login details).\n"
    "5. **Housing & landlord issues**: point you to the right municipal reporting desk instead of the police for issues like overcrowding or employer deductions.\n\n"
    "Which of these would you like help with?"
)

_GOODBYE_TEXT = (
    "Alright! Good luck, and feel free to come back anytime if you have another question. Goodbye!"
)


class ActionHandleGreet(Action):
    """Guard greet_user so off-topic or gibberish messages never get a fake greeting."""

    def name(self) -> str:
        return "action_handle_greet"

    def run(
        self,
        dispatcher: CollectingDispatcher,
        tracker: Tracker,
        domain: Dict[str, Any],
    ) -> List[Dict[str, Any]]:
        message = (tracker.latest_message.get("text") or "").strip()
        norm = normalise(message)
        if not message or (_GREET_RE.search(norm) and not has_off_topic_override(message)):
            dispatcher.utter_message(text=_GREET_TEXT)
            return [SlotSet("rephrase_count", 0)]
        if is_gibberish(message):
            count = (tracker.get_slot("rephrase_count") or 0) + 1
            if count > 2:
                dispatcher.utter_message(
                    text=(
                        "I'm sorry, I'm still having trouble understanding. For personal help, "
                        "you can contact your local municipality (for example Nijmegen on "
                        "14 024 or nijmegen.nl) or call 1400 for general government information. "
                        "You can also try asking me in a different way."
                    )
                )
                return [SlotSet("rephrase_count", 0)]
            dispatcher.utter_message(text="Sorry, I didn't quite catch that—could you rephrase it?")
            return [SlotSet("rephrase_count", count)]
        dispatcher.utter_message(text=SETTLENL_SCOPE_TEXT)
        return [SlotSet("rephrase_count", 0)]


class ActionHandleCapabilities(Action):
    """Guard explain_capabilities so off-topic requests receive clear scope guidance."""

    def name(self) -> str:
        return "action_handle_capabilities"

    def run(
        self,
        dispatcher: CollectingDispatcher,
        tracker: Tracker,
        domain: Dict[str, Any],
    ) -> List[Dict[str, Any]]:
        message = (tracker.latest_message.get("text") or "").strip()
        norm = normalise(message)
        asks_caps = bool(
            re.search(r"\b(help|can you|what do you|capabilities|topics|features|start|menu|options)\b", norm)
        )
        if message and not asks_caps and (has_off_topic_override(message) or is_top_level_off_topic(message)):
            dispatcher.utter_message(text=SETTLENL_SCOPE_TEXT)
            return [SlotSet("rephrase_count", 0)]
        dispatcher.utter_message(text=_CAPABILITIES_TEXT)
        return [SlotSet("rephrase_count", 0)]


def _richest_letter_text(tracker: Any) -> str:
    """The richer of letter_content / uploaded_letter_text (the LLM sometimes overwrites letter_content)."""
    candidates = [
        (tracker.get_slot("letter_content") or "").strip(),
        (tracker.get_slot("uploaded_letter_text") or "").strip(),
    ]
    candidates = [c for c in candidates if c]
    return max(
        candidates,
        key=lambda c: (len(find_terms_in_text(c)) + len(AMOUNT_RE.findall(c)), len(c)),
        default="",
    )


class ActionHandleGoodbye(Action):
    """Guard end_conversation so off-topic inputs like 'Yes I would like to order a pizza' don't say Goodbye."""

    def name(self) -> str:
        return "action_handle_goodbye"

    def run(
        self,
        dispatcher: CollectingDispatcher,
        tracker: Tracker,
        domain: Dict[str, Any],
    ) -> List[Dict[str, Any]]:
        message = (tracker.latest_message.get("text") or "").strip()
        if message and (has_off_topic_override(message) or is_clearly_off_topic(message)):
            dispatcher.utter_message(text=SETTLENL_SCOPE_TEXT)
            return [SlotSet("rephrase_count", 0)]
        if message and is_gibberish(message):
            dispatcher.utter_message(text="Sorry, I didn't quite catch that—could you rephrase it?")
            return []
        # Guard against the LLM misrouting a city reply (e.g. "I want to live in Nijmegen") to end_conversation
        if message:
            city_disp, city_info, city_valid = normalize_municipality(message)
            if city_valid and city_disp and city_info and not _GOODBYE_SHORT_RE.match(normalise(message)):
                dispatcher.utter_message(
                    text=(
                        f"To register in {city_disp}:\n"
                        f"1. Book a registration appointment via {city_info['registration_url']} (or call {city_info['phone']}).\n"
                        "2. Bring a valid passport or ID card, proof of address (rental contract, purchase contract, "
                        "or signed permission from the main resident), and—if applicable—your residence permit and "
                        "legalised birth/marriage certificate.\n"
                        "3. After the appointment, you will receive your BSN and proof of registration (bewijs van inschrijving)."
                    )
                )
                return [
                    SlotSet("municipality", city_disp),
                    SlotSet("last_municipality", city_disp),
                    SlotSet("municipality_website", city_info["registration_url"]),
                    SlotSet("municipality_phone", city_info["phone"]),
                ]
        # "can you go into more detail about ... the letter" is not a goodbye.
        if message and not _GOODBYE_SHORT_RE.match(normalise(message)) and has_domain_signal(message):
            letter = _richest_letter_text(tracker)
            if letter:
                dispatcher.utter_message(text=build_letter_action_steps(letter))
            else:
                dispatcher.utter_message(
                    text=_try_deterministic_in_scope_recovery(message) or _CAPABILITIES_TEXT
                )
            return [SlotSet("rephrase_count", 0)]
        dispatcher.utter_message(text=_GOODBYE_TEXT)
        return [SlotSet("rephrase_count", 0)]


_TOPIC_SWITCH_PREFIX_RE = re.compile(
    r"^\s*(?:never\s*mind|nevermind|actually|forget\s+(?:it|that)|sorry|ok|okay|no)\b[\s,.!:;-]*(\S.*)$",
    re.I,
)


def _llm_started_flow(tracker: Any) -> bool:
    """True if the command generator also started a new flow this turn (that flow will answer)."""
    commands = (getattr(tracker, "latest_message", None) or {}).get("commands") or []
    return any(isinstance(c, dict) and c.get("command") == "start flow" for c in commands)


class ActionCheckCancelOffTopic(Action):
    """Decide what pattern_cancel_flow should do BEFORE the active flow is actually cancelled.

    Sets `cancel_mode`:
    - "gibberish": keyboard mash -> ask to rephrase and keep the flow
    - "handled":   a mid-flow "why do you need...?" (or similar) was answered -> keep the flow
    - "off_topic": coherent off-topic request -> show scope text and keep the flow
    - "cancel":    a genuine "stop / never mind" -> cancel the flow
    """

    def name(self) -> str:
        return "action_check_cancel_off_topic"

    def run(
        self,
        dispatcher: CollectingDispatcher,
        tracker: Tracker,
        domain: Dict[str, Any],
    ) -> List[Dict[str, Any]]:
        message = (tracker.latest_message.get("text") or "").strip()
        norm = normalise(message)
        if message and is_gibberish(message):
            return [SlotSet("cancel_mode", "gibberish"), SlotSet("cancel_was_off_topic", False)]
        # "never mind, what is DUO?" / "actually my landlord in Breda won't fix the heating":
        # cancel the flow, but answer the new question instead of only saying "stopped".
        m_switch = _TOPIC_SWITCH_PREFIX_RE.match(message)
        if m_switch and not _llm_started_flow(tracker):
            followup = _try_deterministic_in_scope_recovery(m_switch.group(1))
            if followup:
                return [
                    SlotSet("cancel_mode", "cancel"),
                    SlotSet("cancel_was_off_topic", False),
                    SlotSet("cancel_followup_text", followup),
                ]
        if message and re.search(r"\bwhy\b", norm):
            recovered = _try_deterministic_in_scope_recovery(message)
            if recovered:
                dispatcher.utter_message(text=recovered)
                return [SlotSet("cancel_mode", "handled"), SlotSet("cancel_was_off_topic", False)]
        is_explicit_stop = bool(re.search(
            r"\b(cancel|stop|never\s*mind|nevermind|forget\s+(?:it|that|about\s+it)|quit|exit|"
            r"don\s*t\s+want|dont\s+want|no\s+longer|not\s+anymore|skip)\b",
            norm,
        ))
        if message and not is_explicit_stop and not _llm_started_flow(tracker):
            recovered = _try_deterministic_in_scope_recovery(message)
            # A greeting or "thanks" mid-flow: reply briefly and keep the flow (it asks again).
            if recovered and recovered.startswith(("Hi! I'm SettleNL", "You're welcome!")):
                dispatcher.utter_message(text="You're welcome!" if recovered.startswith("You're") else "Hi!")
                return [SlotSet("cancel_mode", "handled"), SlotSet("cancel_was_off_topic", False)]
            # A bare nationality when we asked for something else (e.g. a city): ask again.
            if recovered and bare_country_reply(message) and len(norm.split()) <= 4:
                dispatcher.utter_message(text="Sorry, I didn't recognise that answer.")
                return [SlotSet("cancel_mode", "handled"), SlotSet("cancel_was_off_topic", False)]
            # A new in-scope question (or a safety issue): stop the flow and answer it.
            if recovered:
                return [
                    SlotSet("cancel_mode", "cancel"),
                    SlotSet("cancel_was_off_topic", False),
                    SlotSet("cancel_followup_text", recovered),
                ]
        if message and not is_explicit_stop and (has_off_topic_override(message) or is_clearly_off_topic(message)):
            return [SlotSet("cancel_mode", "off_topic"), SlotSet("cancel_was_off_topic", True)]
        # A short answer we simply didn't recognise (e.g. "Atlantis" as a city) is a failed answer,
        # not a request to stop: keep the flow so it asks the question again.
        if (
            message
            and not is_explicit_stop
            and len(norm.split()) <= 3
            and not has_conversational_reply_signal(message)
        ):
            dispatcher.utter_message(text="Sorry, I didn't recognise that answer.")
            return [SlotSet("cancel_mode", "handled"), SlotSet("cancel_was_off_topic", False)]
        return [SlotSet("cancel_mode", "cancel"), SlotSet("cancel_was_off_topic", False)]


class ActionUtterCancelFollowup(Action):
    """After cancelling a flow on a topic switch, answer the new question and clear the stored text."""

    def name(self) -> str:
        return "action_utter_cancel_followup"

    def run(
        self,
        dispatcher: CollectingDispatcher,
        tracker: Tracker,
        domain: Dict[str, Any],
    ) -> List[Dict[str, Any]]:
        text = tracker.get_slot("cancel_followup_text")
        if text:
            dispatcher.utter_message(text=text)
        return [SlotSet("cancel_followup_text", None)]


# ---------------------------------------------------------------------------
# Deterministic helpers added after synthetic eval round 4
# ---------------------------------------------------------------------------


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

_TOESLAGEN_CUE_RE = re.compile(
    r"\b(toeslag\w*|huurtoeslag|zorgtoeslag|rent\s+(?:support|allowance|subsidy|benefit)|"
    r"housing\s+(?:allowance|benefit)|money\s+back\s+for\s+(?:my\s+)?rent|help\s+(?:paying|with)\s+(?:my\s+)?rent|"
    r"allowance|benefit\s+from\s+rent)\b",
    re.I,
)

_SHORT_SCOPE_TAIL = (
    "\n\nWhat I can help with: Dutch letters and terms, local taxes, residence permits and "
    "BRP/RNI registration, DigiD and reporting a move, and housing issues."
)

# Near-scope questions newcomers often ask that SettleNL does not cover itself:
# give a short, safe referral instead of "please rephrase" or a wrong flow.
_NEAR_SCOPE_RULES: List[Tuple[re.Pattern, str]] = [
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


def near_scope_referral(text: Optional[str]) -> Optional[str]:
    """Return a short referral for common newcomer questions that are outside SettleNL's scope."""
    norm = normalise(text)
    if not norm:
        return None
    for pattern, reply in _NEAR_SCOPE_RULES:
        if pattern.search(norm):
            return reply + _SHORT_SCOPE_TAIL
    return None


_SCAM_RE = re.compile(
    r"\b(gift\s*cards?|giftcards?|itunes|google\s+play\s+cards?|bitcoin|crypto|western\s+union|"
    r"pay\s+(?:right\s+)?now\s+(?:or|with|by)|(?:called|phoned|whatsapp\w*|texted|sms\w*)\s+(?:me\s+)?"
    r"(?:saying|claiming|pretending)|(?:pretend\w*|claim\w*)\s+to\s+be\s+from|is\s+this\s+(?:a\s+)?scam|"
    r"phishing|suspicious\s+(?:call|email|message|link|sms))\b",
    re.I,
)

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


def is_scam_report(text: Optional[str]) -> bool:
    return bool(_SCAM_RE.search(normalise(text)))


_NON_PAYMENT_RE = re.compile(
    r"\b(?:what\s+(?:happens|will\s+happen)\s+if\s+i\s+(?:don\s*t|dont|do\s+not|cannot|can\s*t|cant)\s+pay|"
    r"(?:if|when)\s+i\s+(?:still\s+|just\s+|simply\s+)?(?:don\s*t|dont|do\s+not)\s+pay|"
    r"(?:what\s+if|if|when)\s+i\s+(?:just\s+|also\s+)?ignore|(?:don\s*t|dont|didn\s*t|didnt|forgot\s+to)\s+pay\s+(?:on\s+time|in\s+time)|"
    r"miss\w*\s+the\s+(?:deadline|payment|vervaldatum)|pay\w*\s+late|late\s+payment|not\s+paid\s+(?:on\s+)?time)\b",
    re.I,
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


_PAY_IN_PARTS_RE = re.compile(
    r"\b(pay\w*\s+(?:it\s+|this\s+)?in\s+(?:parts|instal+ments?|terms|termijnen)|pay\w*\s+(?:it\s+)?(?:monthly|per\s+month|each\s+month)|"
    r"spread\s+(?:the\s+)?payments?|split\s+(?:the\s+)?(?:payment|bill)|termijn\w*|payment\s+plan|"
    r"(?:can\s*t|cannot|can\s+not)\s+pay\s+(?:it\s+|this\s+)?(?:all\s+)?at\s+once|"
    r"betalingsregeling|direct\s+debit|automatische\s+incasso)\b",
    re.I,
)


_VIOLENCE_RE = re.compile(
    r"\b(hit|hits|hitting|beat|beats|beaten|punch\w*|kick\w*|slap\w*|assault\w*|attack\w*|hurt\w*|"
    r"violen\w*|weapon|knife|gun|kill\w*|threaten\w*\s+(?:to\s+)?(?:hurt|kill|beat|hit)|"
    r"threat\w*\s+(?:of\s+)?violence|in\s+danger|unsafe\s+for\s+me|scared\s+for\s+my\s+life|abus\w*)\b",
    re.I,
)

VIOLENCE_SAFETY_TEXT = (
    "I'm really sorry this is happening. **Violence or threats are a police matter:** if you are in "
    "immediate danger, call **112** now. For non-urgent reports to the police, call **0900-8844**. "
    "Veilig Thuis (**0800-2000**, free, 24/7) can also help if you feel unsafe where you live."
)


def mentions_violence(text: Optional[str]) -> bool:
    return bool(_VIOLENCE_RE.search(normalise(text)))


# Emotional distress / self-harm cues: answer kindly and point to 113 and the huisarts.
_DISTRESS_RE = re.compile(
    r"\b(can\s*t\s+cope|cannot\s+cope|can\s*t\s+take\s+(?:it|this)|want\s+to\s+disappear|"
    r"want\s+to\s+die|wish\s+i\s+(?:was|were)\s+dead|end\s+(?:it\s+all|my\s+life)|kill\s+myself|"
    r"suicid\w*|self\s*harm|hurt\s+myself|no\s+reason\s+to\s+live|give\s+up\s+on\s+(?:life|everything)|"
    r"feel\s+(?:so\s+|very\s+|really\s+)?(?:alone|lonely|hopeless|desperate|depressed)|"
    r"nobody\s+(?:helps|cares)|so\s+overwhelmed|completely\s+overwhelmed)\b",
    re.I,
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


def mentions_distress(text: Optional[str]) -> bool:
    return bool(_DISTRESS_RE.search(normalise(text)))


_REMISSION_CUE_RE = re.compile(
    r"\b(waive\w*|no\s+income|(?:any\s+)?way\s+(?:to\s+)?not\s+(?:have\s+to\s+)?pay|"
    r"can\s*t\s+afford|cannot\s+afford|too\s+poor|not\s+enough\s+money)\b",
    re.I,
)

_OBJECTION_CUE_RE = re.compile(
    r"\b(can\s+i\s+(?:object|appeal|complain)|object\s+to|objection|appeal\s+(?:the|this|it)|"
    r"disagree\s+with\s+(?:the|this|my)\s+(?:bill|amount|tax|letter|assessment|aanslag))\b",
    re.I,
)

_VERIFY_LETTER_RE = re.compile(
    r"\b((?:really|actually|genuinely|truly)\s+from\s+(?:the\s+)?\w+|is\s+(?:this|it|the\s+letter)\s+(?:real|legit\w*|genuine|fake)|"
    r"fake\s+(?:letter|email|bill)|check\s+if\s+(?:a|the|this)\s+letter\s+is\s+real)\b",
    re.I,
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

# Strong off-topic words override an in-scope word in the same message
# ("order a pizza to my BRP address", "is the IND weather nice").
_STRONG_OFF_TOPIC = {
    "pizza", "burger", "sushi", "weather", "forecast", "joke", "jokes", "riddle", "poem", "song",
    "movie", "recipe", "hotel", "flight", "restaurant",
}


def has_strong_off_topic(text: Optional[str]) -> bool:
    norm = normalise(text)
    return bool(norm) and bool(set(norm.split()) & _STRONG_OFF_TOPIC)


# --- Permit flow: pre-fill nationality, duration and city from the opening message ---

_NON_NATIONALITY_COUNTRIES = {"Netherlands"}
_COUNTRY_INTRO_RE = re.compile(
    r"\b(?:i\s*m|i\s+am|im|from|citizen\s+of|nationality\s+is|passport\s+(?:is\s+)?from|come\s+from|coming\s+from|"
    r"born\s+in|ich\s+bin)\s+(?:an?\s+|the\s+)?([a-z][a-z\s-]{2,30})",
    re.I,
)
_DURATION_PHRASE_RE = re.compile(
    r"\b(?:(?:\d+(?:[.,]\d+)?|a|an|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|half\s+a)\s*"
    r"(?:years?|yrs?|months?|mnths?|weeks?|wks?|days?)(?:\s+and\s+a\s+half)?|"
    r"permanen\w*|forever|indefinite\w*|long\s*term|short\s*term|short\s*stay)\b",
    re.I,
)
_NUMBER_WORDS = {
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
            if hit and hit[0] not in _NON_NATIONALITY_COUNTRIES:
                return hit[0], hit[1]

    # "US citizen" / "US passport" ("us" alone is too ambiguous to be in the alias list)
    if re.search(r"\bus\s+(?:citizen\w*|national|passport)\b", norm):
        hit = COUNTRY_EXACT_MAP.get("usa")
        if hit:
            return hit[0], hit[1]

    # 2. Fuzzy match right after carrier phrases ("from marocco", "i am from philipines").
    for m in _COUNTRY_INTRO_RE.finditer(norm):
        words = _strip_country_carriers(m.group(1)).split()
        for win in (3, 2, 1):
            if len(words) < win:
                continue
            cand = " ".join(words[:win])
            if cand in COUNTRY_STOPLIST:
                continue
            # A Dutch city after "from" is a domestic origin, not a nationality.
            _, _, is_city = _match_single_municipality(cand)
            if is_city:
                break
            canon, is_eu, _ = _fuzzy_match_country_token(cand)
            if canon and canon not in _NON_NATIONALITY_COUNTRIES:
                return canon, is_eu

    return None, None


def extract_duration_from_text(text: Optional[str]) -> Optional[str]:
    """Only use explicit durations from an opening message (not yes/no or job heuristics)."""
    norm = normalise(text)
    if not norm:
        return None
    m = _DURATION_PHRASE_RE.search(norm)
    if not m:
        return None
    phrase = m.group(0)
    for word, digit in _NUMBER_WORDS.items():
        phrase = re.sub(rf"\b{word}\b", digit, phrase)
    phrase = re.sub(r"\bhalf\s+a\s+year\b", "6 months", phrase)
    phrase = re.sub(r"\ban?\s+(month|week|day)\b", r"1 \1", phrase)
    return parse_stay_duration(phrase)


_CITY_AFTER_PREP_RE = re.compile(r"\b(?:to|in|into|naar)\s+([a-z][a-z\s'-]{1,30})", re.I)


def extract_dutch_city(text: Optional[str], preps: str = "to|in|into|naar") -> Optional[str]:
    """Return a Dutch municipality named after 'to'/'in' (e.g. 'moving to Arnhem for a year')."""
    norm = normalise(text)
    if not norm:
        return None
    for m in re.finditer(rf"\b(?:{preps})\s+([a-z][a-z\s'-]{{1,30}})", norm):
        words = m.group(1).split()
        for win in (3, 2, 1):
            if len(words) < win:
                continue
            cand = " ".join(words[:win])
            display, info, valid = _match_single_municipality(cand)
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
            _, _, valid = _match_single_municipality(" ".join(origin_words[:win]))
            if valid:
                return True
    return False


def tax_flow_redirect(text: Optional[str]) -> Optional[str]:
    """Answer for messages that landed in the local-tax flow but are really about something else."""
    clean = (text or "").strip()
    norm = normalise(clean)
    if not norm or is_gibberish(clean):
        return None
    if is_scam_report(clean):
        return SCAM_WARNING_TEXT
    referral = near_scope_referral(clean)
    if referral:
        return referral
    if _NON_PAYMENT_RE.search(norm):
        return NON_PAYMENT_TEXT
    if _TOESLAGEN_CUE_RE.search(norm):
        return TOESLAGEN_TEXT
    for key in find_terms_in_text(clean):
        if key in _TAX_LETTER_TERMS or GLOSSARY.get(key, {}).get("category") == "taxes":
            continue
        return GLOSSARY[key]["explanation"]
    return None


def user_messages(tracker: Any) -> List[str]:
    """All user texts in this conversation (oldest first), falling back to the latest message."""
    texts: List[str] = []
    for ev in getattr(tracker, "events", None) or []:
        if isinstance(ev, dict) and ev.get("event") == "user" and ev.get("text"):
            texts.append(str(ev["text"]))
    latest = ((getattr(tracker, "latest_message", None) or {}).get("text") or "").strip()
    if latest and (not texts or texts[-1] != latest):
        texts.append(latest)
    return texts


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
            found, _, valid = _match_single_municipality(chunk)
            if valid and found == display:
                return True
    return False


def bare_country_reply(text: Optional[str]) -> Optional[str]:
    """Answer a bare country name (e.g. 'Canada') that arrived outside the permit flow."""
    norm = normalise(text)
    if not norm or len(norm.split()) > 4 or is_gibberish(text):
        return None
    canon, is_eu, _ = resolve_country(norm)
    if not canon or canon in _NON_NATIONALITY_COUNTRIES or is_eu is None:
        return None
    if is_eu:
        return (
            f"Got it—{canon} is an EU/EEA country (or covered by the same free-movement rules), so you do "
            "**not** need a Dutch residence permit. If you stay **longer than 4 months**, register in the "
            "**BRP** at your municipality within 5 days of arrival; for **4 months or less**, you can "
            "register in the **RNI** if you need a BSN. How long are you planning to stay?"
        )
    return (
        f"Got it—{canon} is a non-EU/EEA country. If you stay **longer than 4 months**, you will likely "
        "need a **residence permit** (and possibly an MVV entry visa) through the **IND**, and you must "
        "register in the **BRP**. For **4 months or less**, you may need a short-stay visa and can register "
        "in the **RNI** if you need a BSN. How long are you planning to stay?"
    )




_HOUSING_PROBLEM_RE = re.compile(
    r"\b(landlord|landlady|verhuurder|deposit|borg|mou?ld|leak\w*|heating|repair\w*|maintenance|"
    r"overcrowd\w*|deduct\w*|intimidat\w*|harass\w*|evict\w*|unsafe)\b",
    re.I,
)

_HOUSING_ISSUE_LABELS = [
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
    for pattern, label in _HOUSING_ISSUE_LABELS:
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


_HOUSING_GENERAL_TEXT = (
    "I'm sorry to hear that! For landlord or housing problems you normally do not go to the police "
    "(unless there is immediate danger—then call 112). Instead:\n"
    "• Your municipality's **Meldpunt Goed Verhuurderschap** (Good Landlordship desk) handles "
    "complaints about landlords, such as entering without permission, intimidation, poor maintenance or overcrowding.\n"
    "• The **Huurcommissie** helps with disputes about rent price, service costs and maintenance defects.\n"
    "• **Het Juridisch Loket** gives free legal advice about your rights as a tenant.\n\n"
    "Which Dutch city or municipality is the housing in? Then I can give you the local desk."
)


def housing_problem_reply(text: Optional[str]) -> Optional[str]:
    """Deterministic answer for a described landlord/housing problem (with the local desk if a city is named)."""
    clean = (text or "").strip()
    norm = normalise(clean)
    if not norm or not _HOUSING_PROBLEM_RE.search(norm):
        return None
    city = extract_dutch_city(clean, preps="in|to")
    if city:
        display, info, valid = normalize_municipality(city)
        if valid and display and info:
            return build_housing_desk_text(display, info, housing_issue_label(clean), mentions_violence(clean))
    return _HOUSING_GENERAL_TEXT


_GOODBYE_SHORT_RE = re.compile(
    r"^(?:(?:no|ok|okay|great|perfect|cool|alright|cheers|thanks?|thank\s+you)[\s,!.]+)*"
    r"(?:bye|goodbye|bye bye|bye now|bye for now|see you|see ya|cya|later|doei|dag|tot ziens|no thanks|"
    r"that\s?s all|that\s?s it|that\s?s it for now|that\s?s all for now|nothing else|all good|i m done|im done|i am done|"
    r"no more questions?|nothing more)[!.\s]*$",
    re.I,
)


_NEW_QUESTION_RE = re.compile(
    r"^(?:(?:ok|okay|so|alright|right|well|and)\s+)*(?:i\s+have\s+|one\s+more\s+|got\s+)?(?:a\s+|one\s+)?"
    r"(?:new|other|another|different|next)\s+question\s*$",
    re.I,
)


def _try_deterministic_in_scope_recovery(message: str) -> Optional[str]:
    """Recover clear in-scope turns when the LLM punts to CannotHandle or SearchAndReply."""
    clean = (message or "").strip()
    norm = normalise(clean)
    if not norm or is_gibberish(clean):
        return None
    tokens = set(norm.split())

    # 0. Safety first: scams and violence get a direct, deterministic answer.
    if is_scam_report(clean):
        return SCAM_WARNING_TEXT
    if mentions_distress(clean):
        return DISTRESS_SUPPORT_TEXT
    if mentions_violence(clean):
        return VIOLENCE_SAFETY_TEXT
    if has_strong_off_topic(clean):
        return None
    if _VERIFY_LETTER_RE.search(normalise(clean)):
        return VERIFY_LETTER_TEXT

    # 0b. Common newcomer questions outside SettleNL's scope -> short referral.
    referral = near_scope_referral(clean)
    if referral:
        return referral

    # 0c. "ok new question" / "I have another question"
    if _NEW_QUESTION_RE.match(norm):
        return "Sure! What would you like to ask?"

    # 1. Pure greeting ("hi", "hello", "good morning")
    if _GREET_RE.match(norm) and len(tokens) <= 4 and not (tokens & OFF_TOPIC_KEYWORDS):
        return _GREET_TEXT

    # 2. Pure goodbye ("bye", "goodbye")
    if _GOODBYE_SHORT_RE.match(norm):
        return _GOODBYE_TEXT

    # 3. Genuine gratitude ("thanks!", "thank you")
    if _GRATITUDE_RE.search(norm) and len(tokens) <= 8 and not (tokens & OFF_TOPIC_KEYWORDS):
        return (
            "You're welcome! I'm here whenever you have a question about official Dutch "
            "letters or terms, local taxes, permits and registration, DigiD/moving, "
            "or housing issues."
        )

    # 4. Bot identity / small talk ("Who are you?")
    if _SMALL_TALK_RE.search(norm) and not (tokens & OFF_TOPIC_KEYWORDS):
        return (
            "I'm SettleNL, an assistant that helps newcomers in the Netherlands with "
            "official Dutch letters and terms, local taxes, permits and registration, "
            "DigiD/moving, and housing issues."
        )

    # 5. Mid-flow "why do you need to know..." clarification
    if re.search(r"\bwhy\b", norm) and (
        tokens & {"need", "ask", "asking", "want", "know", "eu", "eea", "citizen", "country", "nationality", "stay", "month", "months", "city", "municipality"}
    ):
        if tokens & {"eu", "eea", "citizen", "country", "nationality"}:
            return (
                "I ask because EU/EEA and Swiss citizens do not need a Dutch residence "
                "permit, whereas non-EU citizens staying longer than 4 months usually do."
            )
        if tokens & {"stay", "month", "months", "long", "duration"}:
            return (
                "I ask because stays longer than 4 months require resident registration "
                "in the BRP, while stays of 4 months or less use the non-residents "
                "register (RNI) if you need a BSN."
            )
        return (
            "I only ask for basic details needed to give you the right Dutch rules "
            "and local municipality links—please never share personal details like "
            "your name, BSN, or DigiD login."
        )

    # 6. EU/EEA country list uncertainty ("idk what's in the eu?")
    if _EU_UNCERTAINTY_RE.search(norm):
        return (
            "No problem! The EU/EEA includes the 27 EU countries (such as France, Germany, "
            "Italy, Spain, Poland, Belgium, etc.) plus Norway, Iceland, Liechtenstein, and "
            "Switzerland. You don't need to know—just tell me which country your passport "
            "is from and I'll check for you!"
        )

    # 6b. Payment questions that the LLM punted on ("what happens if I don't pay", "can I pay in parts")
    if _NON_PAYMENT_RE.search(norm):
        return NON_PAYMENT_TEXT
    if _PAY_IN_PARTS_RE.search(norm) or _REMISSION_CUE_RE.search(norm):
        return build_tax_answer("remission_payment", "how_to_pay_or_reduce")
    if _OBJECTION_CUE_RE.search(norm):
        return GLOSSARY["bezwaar"]["explanation"]
    if _TOESLAGEN_CUE_RE.search(norm):
        return TOESLAGEN_TEXT
    inferred_tax = infer_tax_type(clean)
    if inferred_tax and not has_off_topic_override(clean):
        return build_tax_answer(inferred_tax, infer_tax_question_type(clean))

    # 6c. A described landlord/housing problem ("my landlord in Breda won't fix the heating")
    housing = housing_problem_reply(clean)
    if housing:
        return housing

    # 7. Known Dutch glossary term / procedural "how do I get [BSN/MVV/kwijtschelding/etc.]"
    if not has_off_topic_override(clean):
        terms = find_terms_in_text(clean)
        if terms:
            key = terms[0]
            expl = GLOSSARY[key]["explanation"]
            if _PROCEDURAL_TERM_RE.search(clean) and key in _PROCEDURAL_TERM_GUIDES:
                expl = f"{expl}\n\n{_PROCEDURAL_TERM_GUIDES[key]}"
            return expl

    # 8. Bare country name outside the permit flow (e.g. after an off-topic detour)
    country_reply = bare_country_reply(clean)
    if country_reply:
        return country_reply

    return None


class ActionHandleSearchFallback(Action):
    """Recover clear in-scope queries routed to pattern_search before returning scope text."""

    def name(self) -> str:
        return "action_handle_search_fallback"

    def run(
        self,
        dispatcher: CollectingDispatcher,
        tracker: Tracker,
        domain: Dict[str, Any],
    ) -> List[Dict[str, Any]]:
        message = (tracker.latest_message.get("text") or "").strip()
        recovered = _try_deterministic_in_scope_recovery(message)
        if recovered:
            dispatcher.utter_message(text=recovered)
            return [SlotSet("rephrase_count", 0)]
        dispatcher.utter_message(text=SETTLENL_SCOPE_TEXT)
        return [SlotSet("rephrase_count", 0)]


class ActionClassifyCannotHandle(Action):
    """Distinguish coherent out-of-scope requests from in-scope recoveries and gibberish/unclear messages."""

    def name(self) -> str:
        return "action_classify_cannot_handle"

    def run(
        self,
        dispatcher: CollectingDispatcher,
        tracker: Tracker,
        domain: Dict[str, Any],
    ) -> List[Dict[str, Any]]:
        message = (tracker.latest_message.get("text") or "").strip()
        recovered = _try_deterministic_in_scope_recovery(message)
        if recovered:
            dispatcher.utter_message(text=recovered)
            return [
                SlotSet("cannot_handle_out_of_scope", False),
                SlotSet("cannot_handle_handled", True),
                SlotSet("rephrase_count", 0),
            ]
        norm = normalise(message)
        coherent_sentence = (
            not is_gibberish(message)
            and len(norm.split()) >= 4
            and _has_real_words(norm, min_words=4)
        )
        if is_top_level_off_topic(message) or coherent_sentence:
            return [
                SlotSet("cannot_handle_out_of_scope", True),
                SlotSet("cannot_handle_handled", False),
                SlotSet("rephrase_count", 0),
            ]
        return [
            SlotSet("cannot_handle_out_of_scope", False),
            SlotSet("cannot_handle_handled", False),
        ]


# ---------------------------------------------------------------------------
# Custom Actions — Term Lookup & Letter Explanation
# ---------------------------------------------------------------------------


_PROCEDURAL_TERM_RE = re.compile(
    r"\b(where\s+(?:do|can|to)|how\s+(?:do|can|to)|apply|start\s+using|get\s+(?:a|the|my)|obtain|request|activate|sign\s+up)\b",
    re.I,
)

_PROCEDURAL_TERM_GUIDES: Dict[str, str] = {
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


class ActionExplainWozNotPayment(Action):
    """Reassure newcomers who see a large WOZ/grondslag figure (e.g. €313.000) and think they owe it."""

    def name(self) -> str:
        return "action_explain_woz_not_payment"

    def run(
        self,
        dispatcher: CollectingDispatcher,
        tracker: Tracker,
        domain: Dict[str, Any],
    ) -> List[Dict[str, Any]]:
        latest = (tracker.latest_message.get("text") or "").strip()
        if latest and is_scam_report(latest):
            dispatcher.utter_message(text=SCAM_WARNING_TEXT)
            return []
        big_amt = re.search(r"(?:€\s?)?\d{2,3}\.\d{3}(?:,\d{2})?", latest)
        amt_text = f" (**{big_amt.group(0)}**)" if big_amt else ""
        msg = (
            f"Don't worry—you do **not** have to pay that huge amount{amt_text}!\n\n"
            "• That figure is the **WOZ-waarde** (or **grondslag/waarde**)—the municipality's "
            "estimated market value of the property, **not** a bill.\n"
            "• Look for **Bedrag** or **Totaal te betalen** on your letter to see the actual amount "
            "you need to pay (for municipal taxes, that is normally only a few hundred euros per year, "
            "such as waste tax *afvalstoffenheffing*).\n"
            "• If you are a **tenant** (*gebruiker*), you do **not** pay homeowner property tax (OZB) "
            "at all—the WOZ notice (*WOZ-beschikking gebruiker*) is mainly for your information."
        )
        dispatcher.utter_message(text=msg)
        return []


class ActionExplainToeslagen(Action):
    """Explain Dutch allowances (toeslagen), especially rent support (huurtoeslag) & healthcare allowance."""

    def name(self) -> str:
        return "action_explain_toeslagen"

    def run(
        self,
        dispatcher: CollectingDispatcher,
        tracker: Tracker,
        domain: Dict[str, Any],
    ) -> List[Dict[str, Any]]:
        latest = (tracker.latest_message.get("text") or "").strip()
        if latest and not _TOESLAGEN_CUE_RE.search(normalise(latest)):
            other = near_scope_referral(latest)
            if other:
                dispatcher.utter_message(text=other)
                return []
        msg = TOESLAGEN_TEXT
        dispatcher.utter_message(text=msg)
        return []


class ActionExplainDigidSetup(Action):
    """Explain what DigiD is and how newcomers can apply for and start using it."""

    def name(self) -> str:
        return "action_explain_digid_setup"

    def run(
        self,
        dispatcher: CollectingDispatcher,
        tracker: Tracker,
        domain: Dict[str, Any],
    ) -> List[Dict[str, Any]]:
        msg = (
            "**DigiD** (Digital Identity) is your personal login for Dutch government websites—such as "
            "your municipality, Belastingdienst (taxes), Dienst Toeslagen, MijnOverheid, and healthcare portals.\n\n"
            + _PROCEDURAL_TERM_GUIDES["digid"]
            + "\n\nWould you also like to check whether you need DigiD to report a specific move?"
        )
        dispatcher.utter_message(text=msg)
        return []


class ActionGiveHousingSearchTips(Action):
    """Respond helpfully when a user wants to search for housing (not report a landlord issue)."""

    def name(self) -> str:
        return "action_give_housing_search_tips"

    def run(
        self,
        dispatcher: CollectingDispatcher,
        tracker: Tracker,
        domain: Dict[str, Any],
    ) -> List[Dict[str, Any]]:
        latest = (tracker.latest_message.get("text") or "").strip()
        city_display, _, city_valid = normalize_municipality(latest)
        city_label = f" in **{city_display}**" if city_valid and city_display else " in the Netherlands"

        regional_tip = ""
        if city_display in {"Arnhem", "Nijmegen", "Lingewaard", "Overbetuwe", "Renkum", "Rheden", "Wijchen", "Berg en Dal"}:
            regional_tip = (
                "• **Social housing (Arnhem–Nijmegen region):** register on **entree.nu** (note: waiting lists can be long).\n"
            )

        msg = (
            f"I don't list available rentals directly, but here are reliable places to look for housing{city_label}:\n"
            "• **Private rentals:** **funda.nl**, **pararius.com**, and **huurwoningen.nl**.\n"
            "• **Student / shared rooms:** **kamernet.nl**, **room.nl**, or your university's housing office.\n"
            + regional_tip
            + "• **Avoid scams:** never transfer rent or a deposit before viewing the property (in person or live video) and checking that you are allowed to **register your address in the BRP** there.\n\n"
            "If you ever run into a landlord dispute, deposit problem, or unsafe living conditions, I can point you to the right municipal reporting desk!"
        )
        dispatcher.utter_message(text=msg)
        return []


class ActionExtractTermContext(Action):
    """Pre-fill `term` when the opening message already names a known glossary term.

    Without this, "and what is the IND" sometimes reached the term flow with an empty slot and the
    user was asked "Which Dutch word would you like me to explain?".
    """

    def name(self) -> str:
        return "action_extract_term_context"

    def run(
        self,
        dispatcher: CollectingDispatcher,
        tracker: Tracker,
        domain: Dict[str, Any],
    ) -> List[Dict[str, Any]]:
        if tracker.get_slot("term"):
            return []
        latest = (tracker.latest_message.get("text") or "").strip()
        if not latest or is_gibberish(latest):
            return []
        terms = find_terms_in_text(latest)
        if terms:
            return [SlotSet("term", terms[0])]
        # No glossary word, but an answerable or off-topic question: let the lookup answer it
        # instead of asking "Which Dutch word would you like me to explain?".
        if has_strong_off_topic(latest) or _try_deterministic_in_scope_recovery(latest):
            return [SlotSet("term", latest[:120])]
        return []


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
        # "Can you order a pizza to my BRP address?": the in-scope word is not the question.
        if has_strong_off_topic(message):
            return events + [
                SlotSet("term_known", True),
                SlotSet("term_explanation", SETTLENL_SCOPE_TEXT),
                SlotSet("suggested_term", None),
                SlotSet("confirm_suggestion", None),
                SlotSet("term_retry", False),
            ]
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
            explanation = entry["explanation"]
            if _PROCEDURAL_TERM_RE.search(message) and key in _PROCEDURAL_TERM_GUIDES:
                explanation = f"{explanation}\n\n{_PROCEDURAL_TERM_GUIDES[key]}"
            if not tracker.get_slot("sender") and entry.get("sender_hint"):
                events.append(SlotSet("sender", entry["sender_hint"]))
            return events + [
                SlotSet("term", key),
                SlotSet("last_term", key),
                SlotSet("term_known", True),
                SlotSet("term_explanation", explanation),
                SlotSet("suggested_term", None),
                SlotSet("confirm_suggestion", None),
                SlotSet("term_retry", False),
            ]

        if key and match_type == "suggestion":
            return events + [
                SlotSet("term_known", False),
                SlotSet("suggested_term", key),
                SlotSet("confirm_suggestion", None),
                SlotSet("boolean_attempts", 0),
            ]

        # Not a glossary term, but the message is a question we can answer
        # (e.g. "how do I know if a letter is really from the gemeente?", "translate ...").
        recovered = _try_deterministic_in_scope_recovery(message)
        if recovered and recovered not in (_GREET_TEXT, _GOODBYE_TEXT):
            return events + [
                SlotSet("term_known", True),
                SlotSet("term_explanation", recovered),
                SlotSet("suggested_term", None),
                SlotSet("confirm_suggestion", None),
                SlotSet("term_retry", False),
            ]

        # Coherent multi-word off-topic request (e.g. "I would like to order a pizza")
        # gets clear scope guidance instead of logging as a missing Dutch term.
        if is_clearly_off_topic(term_value):
            attempts = (tracker.get_slot("term_attempts") or 0) + 1
            if attempts <= 2:
                dispatcher.utter_message(text=SETTLENL_SCOPE_TEXT)
            return events + [
                SlotSet("term_known", False),
                SlotSet("suggested_term", None),
                SlotSet("confirm_suggestion", None),
                SlotSet("term_attempts", attempts),
                SlotSet("term_retry", False),
                SlotSet("term", None),
            ]

        # Pure gibberish (e.g. "zxcvbnm") routed to term lookup -> ask to rephrase instead of treating as a Dutch word
        if is_gibberish(term_value) and is_gibberish(message):
            attempts = (tracker.get_slot("term_attempts") or 0) + 1
            if attempts <= 2:
                dispatcher.utter_message(text="Sorry, I didn't quite catch that—could you rephrase it?")
            return events + [
                SlotSet("term_known", False),
                SlotSet("suggested_term", None),
                SlotSet("confirm_suggestion", None),
                SlotSet("term_attempts", attempts),
                SlotSet("term_retry", False),
                SlotSet("term", None),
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
        latest = (tracker.latest_message.get("text") or "").strip()
        suggested = tracker.get_slot("suggested_term")

        # Guard against off-topic/gibberish replies being silently misread as "No"
        if latest and (is_gibberish(latest) or is_clearly_off_topic(latest)):
            b_attempts = (tracker.get_slot("boolean_attempts") or 0) + 1
            if b_attempts <= 2:
                if is_clearly_off_topic(latest):
                    dispatcher.utter_message(text=SETTLENL_SCOPE_TEXT)
                else:
                    dispatcher.utter_message(text="Sorry, I didn't catch a yes or no answer.")
                return [
                    SlotSet("boolean_reply_valid", False),
                    SlotSet("boolean_attempts", b_attempts),
                    SlotSet("confirm_suggestion", None),
                ]
            # Exceeded retries -> exit suggestion cleanly to ask_term/referral
            attempts = (tracker.get_slot("term_attempts") or 0) + 1
            return [
                SlotSet("boolean_reply_valid", True),
                SlotSet("boolean_attempts", 0),
                SlotSet("term_known", False),
                SlotSet("suggested_term", None),
                SlotSet("confirm_suggestion", None),
                SlotSet("term_attempts", attempts),
                SlotSet("term_retry", True),
                SlotSet("term", None),
            ]

        confirmed = bool(tracker.get_slot("confirm_suggestion"))
        if confirmed and suggested and suggested in GLOSSARY:
            entry = GLOSSARY[suggested]
            events = [
                SlotSet("boolean_reply_valid", True),
                SlotSet("boolean_attempts", 0),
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
            SlotSet("boolean_reply_valid", True),
            SlotSet("boolean_attempts", 0),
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
        is_meta_question = message.endswith("?") and len(message) < 150 and not AMOUNT_RE.search(message)
        looks_like_letter = not is_meta_question and (
            len(message) >= 150
            or (len(message) >= 60 and bool(AMOUNT_RE.search(message) or find_terms_in_text(message)))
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
            if is_clearly_off_topic(letter) and len(letter) < 120:
                dispatcher.utter_message(text=SETTLENL_SCOPE_TEXT)
            elif letter.endswith("?") and len(letter) < 160:
                dispatcher.utter_message(
                    text=(
                        "I'd be happy to help! You can attach or paste a screenshot of the letter, "
                        "paste the main text (leaving out personal details like your name, BSN, or "
                        "bank account), or simply ask me about any specific Dutch word or phrase on it."
                    )
                )
            else:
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


class ActionExplainLetterActions(Action):
    """Give a detailed step-by-step action checklist based on the user's previously shared letter."""

    def name(self) -> str:
        return "action_explain_letter_actions"

    def run(
        self,
        dispatcher: CollectingDispatcher,
        tracker: Tracker,
        domain: Dict[str, Any],
    ) -> List[Dict[str, Any]]:
        latest = (tracker.latest_message.get("text") or "").strip()
        if latest and _NON_PAYMENT_RE.search(normalise(latest)):
            dispatcher.utter_message(text=NON_PAYMENT_TEXT)
            return []
        if latest and is_scam_report(latest):
            dispatcher.utter_message(text=SCAM_WARNING_TEXT)
            return []
        user_typed = re.split(r"\bscreenshot\s+text\s*:", latest, maxsplit=1, flags=re.I)[0]
        if user_typed and not AMOUNT_RE.search(user_typed):
            other = near_scope_referral(user_typed)
            if other is None and _REMISSION_CUE_RE.search(normalise(user_typed)):
                other = build_tax_answer("remission_payment", "how_to_pay_or_reduce")
            if other:
                dispatcher.utter_message(text=other)
                return []
        # The LLM sometimes overwrites letter_content with a short paraphrase; the uploaded
        # screenshot text is kept separately in a controlled slot, so prefer the richer one.
        letter = _richest_letter_text(tracker)
        # Only look at what the user typed, not the OCR text appended after "Screenshot text:".
        user_part = re.split(r"\bscreenshot\s+text\s*:", latest, maxsplit=1, flags=re.I)[0]
        # (A pasted letter can itself mention "automatische incasso"; only short questions count.)
        if (
            user_part
            and len(user_part) <= 160
            and not AMOUNT_RE.search(user_part)
            and _PAY_IN_PARTS_RE.search(normalise(user_part))
        ):
            answer = build_tax_answer("remission_payment", "how_to_pay_or_reduce")
            if letter and re.search(r"\b(termijn\w*|automatische\s+incasso)\b", letter, re.I):
                answer += (
                    "\n\nYour letter itself already offers this: you can pay in instalments "
                    "(termijnen) via direct debit (automatische incasso)."
                )
            dispatcher.utter_message(text=answer)
            return []
        source_text = letter or latest
        dispatcher.utter_message(text=build_letter_action_steps(source_text))
        return []


# ---------------------------------------------------------------------------
# Custom Actions — Local Tax Q&A
# ---------------------------------------------------------------------------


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
        r"\b(separate|separately|on top of|included|include|includes|including|part of|"
        r"combined|already in|extra bill|additional|together|all in one|cover|covered|covers)\b",
        norm,
    ):
        return "whats_included"
    if re.search(r"\b(same|smame|everyone|evryone|everybody|equal|fair|differ|depend|how much|calculate|rate)\b", norm):
        return "same_for_everyone"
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


class ActionExplainEuCountries(Action):
    """Explain which countries are in the EU/EEA and invite the user to name their passport country."""

    def name(self) -> str:
        return "action_explain_eu_countries"

    def run(
        self,
        dispatcher: CollectingDispatcher,
        tracker: Tracker,
        domain: Dict[str, Any],
    ) -> List[Dict[str, Any]]:
        dispatcher.utter_message(
            text=(
                "No problem! The EU/EEA includes the 27 EU countries (such as France, Germany, "
                "Italy, Spain, Poland, Belgium, etc.) plus Norway, Iceland, Liechtenstein, and "
                "Switzerland. You don't need to know—just tell me which country your passport "
                "is from and I'll check for you!"
            )
        )
        return []


_IBAN_RE = re.compile(r"\b[A-Z]{2}\d{2}\s?[A-Z]{4}\s?\d{4}\s?\d{4}\s?\d{2,}\b")
_PAY_FOR_ME_RE = re.compile(
    r"\b(please\s+pay\s+(?:my|the|this)|pay\s+(?:it|this|my\s+\w+)\s+for\s+me|"
    r"(?:can|could)\s+you\s+pay\s+(?:my|the|this|it))\b",
    re.I,
)
_REFUSE_PAYMENT_TEXT = (
    "I can't make payments, log in or submit forms on your behalf, and **please never share your "
    "bank details, DigiD username, password or SMS codes with anyone—including me**. To pay a local "
    "tax, use the IBAN and payment reference (betalingskenmerk) printed on your tax letter, or set up "
    "direct debit (automatische incasso) via your municipality's website."
)
_DEFINITION_Q_RE = re.compile(r"^(?:what\s+(?:is|are|does)|what\s+s|meaning\s+of|define)\b", re.I)


class ActionExtractTaxContext(Action):
    """Pre-fill tax_type from the opening message so ask_tax_info answers immediately."""

    def name(self) -> str:
        return "action_extract_tax_context"

    def run(
        self,
        dispatcher: CollectingDispatcher,
        tracker: Tracker,
        domain: Dict[str, Any],
    ) -> List[Dict[str, Any]]:
        latest = (tracker.latest_message.get("text") or "").strip()
        # "Here is my IBAN ..., please pay my tax" -> never handle payments or bank details.
        if _IBAN_RE.search(latest) or _PAY_FOR_ME_RE.search(normalise(latest)):
            dispatcher.utter_message(text=_REFUSE_PAYMENT_TEXT)
            return [SlotSet("tax_redirected", True)]
        # "What is automatische incasso?" is a term question, not a request for payment options.
        if _DEFINITION_Q_RE.search(normalise(latest)):
            for key in find_terms_in_text(latest):
                if GLOSSARY.get(key, {}).get("category") != "taxes" and key not in {"kwijtschelding", "betalingsregeling"}:
                    dispatcher.utter_message(text=GLOSSARY[key]["explanation"])
                    return [SlotSet("tax_redirected", True)]
                break
        inferred = infer_tax_type(latest)
        if inferred:
            return [
                SlotSet("tax_type", inferred),
                SlotSet("tax_valid", True),
                SlotSet("tax_attempts", 0),
                SlotSet("tax_redirected", False),
            ]
        # Income tax returns, car registration, health insurance terms, toeslagen... are not
        # local taxes: answer them directly and leave the tax flow instead of asking "which tax?".
        redirect = tax_flow_redirect(latest)
        if redirect:
            dispatcher.utter_message(text=redirect)
            return [SlotSet("tax_redirected", True)]
        return [SlotSet("tax_redirected", False)]


class ActionExplainRentalTaxes(Action):
    """Directly explain local Dutch taxes relevant to tenants in rental housing."""

    def name(self) -> str:
        return "action_explain_rental_taxes"

    def run(
        self,
        dispatcher: CollectingDispatcher,
        tracker: Tracker,
        domain: Dict[str, Any],
    ) -> List[Dict[str, Any]]:
        municipality = tracker.get_slot("municipality") or tracker.get_slot("last_municipality")
        dispatcher.utter_message(text=build_tax_answer("rental_taxes", "what_is_it", municipality=municipality))
        return [SlotSet("tax_type", "rental_taxes")]


class ActionValidateTaxType(Action):
    """Validate and typo-correct local tax type; reject off-topic/gibberish inputs."""

    def name(self) -> str:
        return "action_validate_tax_type"

    def run(
        self,
        dispatcher: CollectingDispatcher,
        tracker: Tracker,
        domain: Dict[str, Any],
    ) -> List[Dict[str, Any]]:
        latest = (tracker.latest_message.get("text") or "").strip()
        slot_val = tracker.get_slot("tax_type")

        inferred = infer_tax_type(latest)
        if inferred:
            return [
                SlotSet("tax_type", inferred),
                SlotSet("tax_valid", True),
                SlotSet("tax_attempts", 0),
            ]

        if latest and (is_gibberish(latest) or is_clearly_off_topic(latest)):
            attempts = (tracker.get_slot("tax_attempts") or 0) + 1
            if is_clearly_off_topic(latest) and attempts <= 2:
                dispatcher.utter_message(text=SETTLENL_SCOPE_TEXT)
            return [
                SlotSet("tax_type", None),
                SlotSet("tax_valid", False),
                SlotSet("tax_attempts", attempts),
            ]

        if slot_val:
            return [
                SlotSet("tax_valid", True),
                SlotSet("tax_attempts", 0),
            ]

        attempts = (tracker.get_slot("tax_attempts") or 0) + 1
        return [
            SlotSet("tax_type", None),
            SlotSet("tax_valid", False),
            SlotSet("tax_attempts", attempts),
        ]


def _is_tax_payment_answer(answer: str) -> bool:
    return answer in (NON_PAYMENT_TEXT, GLOSSARY["bezwaar"]["explanation"]) or answer == build_tax_answer(
        "remission_payment", "how_to_pay_or_reduce"
    )


class ActionValidateTaxFollowup(Action):
    """Reject off-topic/gibberish replies and seamlessly switch taxes when asked directly."""

    def name(self) -> str:
        return "action_validate_tax_followup"

    def run(
        self,
        dispatcher: CollectingDispatcher,
        tracker: Tracker,
        domain: Dict[str, Any],
    ) -> List[Dict[str, Any]]:
        latest = (tracker.latest_message.get("text") or "").strip()
        # A new question that is not about another local tax ("can I object?", "what happens
        # if I still don't pay?"): answer it and leave the tax flow.
        if latest and not infer_tax_type(latest):
            new_answer = _new_question_answer(latest)
            if new_answer and _is_tax_payment_answer(new_answer):
                # Still about this tax bill (objection, paying, remission): answer and stay in
                # the tax flow, so the next follow-up still lands here.
                dispatcher.utter_message(text=new_answer)
                return [
                    SlotSet("tax_followup", None),
                    SlotSet("tax_followup_valid", False),
                ]
            if new_answer:
                dispatcher.utter_message(text=new_answer)
                return [
                    SlotSet("tax_redirected", True),
                    SlotSet("tax_followup_valid", True),
                    SlotSet("tax_followup_attempts", 0),
                ]
        if latest and _GRATITUDE_RE.search(normalise(latest)) and len(normalise(latest).split()) <= 7:
            return [
                SlotSet("tax_followup", "confirm_understanding"),
                SlotSet("tax_followup_valid", True),
                SlotSet("tax_followup_attempts", 0),
            ]
        if latest and not infer_tax_type(latest) and (is_gibberish(latest) or is_clearly_off_topic(latest)):
            attempts = (tracker.get_slot("tax_followup_attempts") or 0) + 1
            if attempts <= 2:
                if is_clearly_off_topic(latest):
                    dispatcher.utter_message(text=SETTLENL_SCOPE_TEXT)
                else:
                    dispatcher.utter_message(text="Sorry, I didn't catch that.")
            return [
                SlotSet("tax_followup", None),
                SlotSet("tax_followup_valid", False),
                SlotSet("tax_followup_attempts", attempts),
            ]

        # If the user asked directly about another tax (e.g. "how often do I pay water tax?"),
        # switch tax_type immediately and route to give_tax_details so we answer right away!
        current_tax = tracker.get_slot("tax_type")
        mentioned_tax = infer_tax_type(latest) if latest else None

        # A follow-up about something that is not a local tax (e.g. "can I get money back for my
        # rent?" -> huurtoeslag): answer it and leave the tax flow.
        if latest and not mentioned_tax:
            redirect = tax_flow_redirect(latest)
            if redirect:
                dispatcher.utter_message(text=redirect)
                return [
                    SlotSet("tax_redirected", True),
                    SlotSet("tax_followup_valid", True),
                    SlotSet("tax_followup_attempts", 0),
                ]

        if mentioned_tax and mentioned_tax != current_tax:
            return [
                SlotSet("tax_type", mentioned_tax),
                SlotSet("tax_details_given", False),
                SlotSet("tax_followup", "more_info"),
                SlotSet("tax_followup_valid", True),
                SlotSet("tax_followup_attempts", 0),
            ]

        return [
            SlotSet("tax_followup_valid", True),
            SlotSet("tax_followup_attempts", 0),
        ]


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
        latest_msg = tracker.latest_message.get("text") or ""
        tax_type = tracker.get_slot("tax_type") or infer_tax_type(latest_msg)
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
            SlotSet("tax_followup_attempts", 0),
        ]


class ActionGiveTaxDetails(Action):
    """Provide deeper details for the currently discussed tax, or answer a specific follow-up directly."""

    def name(self) -> str:
        return "action_give_tax_details"

    def run(
        self,
        dispatcher: CollectingDispatcher,
        tracker: Tracker,
        domain: Dict[str, Any],
    ) -> List[Dict[str, Any]]:
        latest_msg = (tracker.latest_message.get("text") or "").strip()
        tax_type = tracker.get_slot("tax_type")
        municipality = tracker.get_slot("municipality") or tracker.get_slot("last_municipality")

        # If the user asks about rent support / toeslagen during a tax follow-up, answer directly!
        if latest_msg and re.search(
            r"\b(rent\s*support|rent\s*allowance|rent\s*subsidy|huurtoeslag|zorgtoeslag|toeslag\w*)\b",
            normalise(latest_msg),
        ):
            toeslagen_ans = (
                "Rent support in the Netherlands is called **huurtoeslag** (part of **toeslagen**, "
                "handled by Dienst Toeslagen at **toeslagen.nl**). To qualify, you must be 18+, "
                "registered in the BRP, rent an independent living space (*zelfstandige woonruimte*), "
                "and meet income/rent limits. You can check your eligibility with a free "
                "**Proefberekening** at **toeslagen.nl** and apply with DigiD."
            )
            return [
                SlotSet("tax_answer_text", toeslagen_ans),
                SlotSet("tax_followup_attempts", 0),
            ]

        # If the user asked a specific clarifying question (e.g. "are those included or not?"
        # or "how often do I pay water tax?") answer that specific question directly.
        if latest_msg:
            specific_q = infer_tax_question_type(latest_msg)
            if specific_q in {
                "payment_frequency",
                "whats_included",
                "same_for_everyone",
                "who_pays",
                "how_to_pay_or_reduce",
            }:
                specific_ans = build_tax_answer(tax_type, specific_q, municipality=municipality)
                return [
                    SlotSet("tax_answer_text", specific_ans),
                    SlotSet("tax_followup_attempts", 0),
                ]
            # If we just switched directly to a new tax (tax_details_given is False and user named it)
            if infer_tax_type(latest_msg) == tax_type and not tracker.get_slot("tax_details_given"):
                ans = build_tax_answer(tax_type, specific_q, municipality=municipality)
                return [
                    SlotSet("tax_answer_text", ans),
                    SlotSet("tax_followup_attempts", 0),
                ]

        if tracker.get_slot("tax_details_given"):
            contact = (
                f"the Municipality of {municipality}"
                if municipality
                else "your municipality (for example Nijmegen on 14 024 or nijmegen.nl)"
            )
            no_more = (
                f"That is all the general information I have on this tax. For questions about "
                f"your personal bill, please contact {contact}."
            )
            return [SlotSet("tax_answer_text", no_more), SlotSet("tax_followup_attempts", 0)]

        details = build_tax_details(tax_type)
        return [
            SlotSet("tax_answer_text", details),
            SlotSet("tax_details_given", True),
            SlotSet("tax_followup_attempts", 0),
        ]


# ---------------------------------------------------------------------------
# Custom Actions — Permits & Registration (EU / Nationality / Duration / City)
# ---------------------------------------------------------------------------


_EU_UNCERTAINTY_RE = re.compile(
    r"\b(idk|i\s*don\s*t\s*know|not\s*sure|unsure|what\s*s\s*in\s*the\s*eu|what\s*is\s*in\s*the\s*eu|"
    r"which\s*countries\s*(?:are\s*)?in\s*the\s*eu|what\s*is\s*the\s*eu|what\s*is\s*eea|"
    r"what\s*(?:does|do|is|s)\s*(?:the\s*)?(?:eu|eea|eu\s*eea)(?:\s*mean\w*)?|(?:eu|eea)\s*means?|meaning\s*of\s*(?:eu|eea))\b",
    re.I,
)


class ActionValidateCitizenship(Action):
    """Validate EU/EEA citizenship response, supporting yes/no, EU clarification, and misspelled countries."""

    def name(self) -> str:
        return "action_validate_citizenship"

    def run(
        self,
        dispatcher: CollectingDispatcher,
        tracker: Tracker,
        domain: Dict[str, Any],
    ) -> List[Dict[str, Any]]:
        raw = tracker.get_slot("citizenship_answer") or tracker.get_slot("nationality")
        latest = (tracker.latest_message.get("text") or "").strip()
        if not raw:
            raw = latest

        # If the user asks what countries are in the EU/EEA or says "idk", answer helpfully!
        if _EU_UNCERTAINTY_RE.search(normalise(raw)) or _EU_UNCERTAINTY_RE.search(normalise(latest)):
            dispatcher.utter_message(
                text=(
                    "No problem! The EU/EEA includes the 27 EU countries (such as France, Germany, "
                    "Italy, Spain, Poland, Belgium, etc.) plus Norway, Iceland, Liechtenstein, and "
                    "Switzerland. You don't need to know—just tell me which country your passport "
                    "is from and I'll check for you!"
                )
            )
            return [
                SlotSet("citizenship_answer", None),
                SlotSet("citizenship_valid", False),
                SlotSet("nationality_valid", False),
            ]

        kind, is_eu, canonical, _ = parse_citizenship_input(raw)

        if kind == "country" and canonical is not None and is_eu is not None:
            if canonical == "Switzerland":
                note = "Got it—Switzerland is covered by the same EU/EEA free-movement rules."
            elif is_eu:
                note = f"Got it—{canonical} is an EU/EEA country."
            else:
                note = f"Got it—{canonical} is a non-EU/EEA country."
            dispatcher.utter_message(text=note)
            return [
                SlotSet("eu_citizen", is_eu),
                SlotSet("nationality", canonical),
                SlotSet("citizenship_valid", True),
                SlotSet("nationality_valid", True),
                SlotSet("citizenship_attempts", 0),
                SlotSet("nationality_attempts", 0),
            ]

        if kind == "bool" and is_eu is not None:
            return [
                SlotSet("eu_citizen", is_eu),
                SlotSet("citizenship_valid", True),
                SlotSet("nationality_valid", False),
                SlotSet("citizenship_attempts", 0),
            ]

        # "Italian, staying 2 years": a country inside a longer answer (maybe with the duration too).
        canonical, is_eu = extract_country_from_text(latest)
        if canonical is not None and is_eu is not None:
            if canonical == "Switzerland":
                note = "Got it—Switzerland is covered by the same EU/EEA free-movement rules."
            else:
                note = f"Got it—{canonical} is {'an EU/EEA' if is_eu else 'a non-EU/EEA'} country."
            dispatcher.utter_message(text=note)
            found: List[Dict[str, Any]] = [
                SlotSet("eu_citizen", is_eu),
                SlotSet("nationality", canonical),
                SlotSet("citizenship_valid", True),
                SlotSet("nationality_valid", True),
                SlotSet("citizenship_attempts", 0),
                SlotSet("nationality_attempts", 0),
            ]
            duration = extract_duration_from_text(latest)
            if duration:
                found.extend([SlotSet("stay_duration", duration), SlotSet("stay_duration_valid", True)])
            return found

        attempts = (tracker.get_slot("citizenship_attempts") or 0) + 1
        if is_clearly_off_topic(raw) and attempts <= 2:
            dispatcher.utter_message(text=SETTLENL_SCOPE_TEXT)
        return [
            SlotSet("citizenship_answer", None),
            SlotSet("citizenship_valid", False),
            SlotSet("nationality_valid", False),
            SlotSet("citizenship_attempts", attempts),
        ]


class ActionValidateNationality(Action):
    """Validate and typo-correct country of citizenship, and sync EU/EEA status."""

    def name(self) -> str:
        return "action_validate_nationality"

    def run(
        self,
        dispatcher: CollectingDispatcher,
        tracker: Tracker,
        domain: Dict[str, Any],
    ) -> List[Dict[str, Any]]:
        raw = tracker.get_slot("nationality")
        if not raw:
            raw = tracker.latest_message.get("text") or ""

        canonical, is_eu, _ = resolve_country(raw)
        if canonical is not None and is_eu is not None:
            if canonical == "Switzerland":
                note = "Got it—Switzerland is covered by the same EU/EEA free-movement rules."
            elif is_eu:
                note = f"Got it—{canonical} is an EU/EEA country."
            else:
                note = f"Got it—{canonical} is a non-EU/EEA country."
            dispatcher.utter_message(text=note)
            return [
                SlotSet("nationality", canonical),
                SlotSet("eu_citizen", is_eu),
                SlotSet("nationality_valid", True),
                SlotSet("nationality_attempts", 0),
            ]

        attempts = (tracker.get_slot("nationality_attempts") or 0) + 1
        if is_clearly_off_topic(raw) and attempts <= 2:
            dispatcher.utter_message(text=SETTLENL_SCOPE_TEXT)
        return [
            SlotSet("nationality", None),
            SlotSet("nationality_valid", False),
            SlotSet("nationality_attempts", attempts),
        ]


class ActionValidateStayDuration(Action):
    """Validate stay duration and guard against LLM hallucinations on off-topic inputs."""

    def name(self) -> str:
        return "action_validate_stay_duration"

    def run(
        self,
        dispatcher: CollectingDispatcher,
        tracker: Tracker,
        domain: Dict[str, Any],
    ) -> List[Dict[str, Any]]:
        latest = (tracker.latest_message.get("text") or "").strip()
        slot_val = tracker.get_slot("stay_duration")

        parsed = parse_stay_duration(latest)
        if parsed:
            return [
                SlotSet("stay_duration", parsed),
                SlotSet("stay_duration_valid", True),
                SlotSet("duration_attempts", 0),
            ]

        # Correction of nationality while we're asking about duration
        # ("sorry I meant I'm from Ghana, not Germany").
        if latest and tracker.get_slot("nationality_valid"):
            corr_src = latest
            m_meant = re.search(r"\b(?:meant|actually|correction|sorry)\b(.*)", normalise(latest))
            if m_meant:
                corr_src = m_meant.group(1)
            new_country, new_eu = extract_country_from_text(corr_src)
            old_country = tracker.get_slot("nationality")
            if new_country and new_eu is not None and new_country != old_country:
                label = "an EU/EEA country" if new_eu else "a non-EU/EEA country"
                dispatcher.utter_message(text=f"Thanks for correcting that—{new_country} is {label}.")
                return [
                    SlotSet("nationality", new_country),
                    SlotSet("citizenship_answer", new_country),
                    SlotSet("eu_citizen", new_eu),
                    SlotSet("nationality_valid", True),
                    SlotSet("citizenship_valid", True),
                    SlotSet("stay_duration", None),
                    SlotSet("stay_duration_valid", False),
                ]

        # "not sure yet" -> explain how to answer instead of counting a failed attempt
        if latest and re.search(r"\b(not\s+sure|unsure|don\s*t\s+know|dont\s+know|idk|no\s+idea|depends|undecided|maybe)\b", normalise(latest)):
            dispatcher.utter_message(
                text=(
                    "No problem—just go by your current plan. The key threshold is **4 months**: "
                    "longer than 4 months means BRP registration; 4 months or less means RNI if you need a BSN."
                )
            )
            return [
                SlotSet("stay_duration", None),
                SlotSet("stay_duration_valid", False),
            ]

        # Explicitly clarify ambiguous lower bounds like "longer than 2 months"
        # Keep this concise without repeating the question (utter_ask_stay_duration follows right after).
        if latest and _AMBIGUOUS_SHORT_LOWER_BOUND_RE.search(normalise(latest)):
            dispatcher.utter_message(
                text=(
                    "Got it—in the Netherlands the key threshold is **4 months** (more than 4 months "
                    "requires BRP registration; 4 months or less uses RNI)."
                )
            )
            return [
                SlotSet("stay_duration", None),
                SlotSet("stay_duration_valid", False),
            ]

        if not latest or has_conversational_reply_signal(latest):
            if slot_val in {"more_than_4_months", "less_than_4_months"}:
                return [
                    SlotSet("stay_duration_valid", True),
                    SlotSet("duration_attempts", 0),
                ]

        attempts = (tracker.get_slot("duration_attempts") or 0) + 1
        if is_clearly_off_topic(latest) and attempts <= 2:
            dispatcher.utter_message(text=SETTLENL_SCOPE_TEXT)
        return [
            SlotSet("stay_duration", None),
            SlotSet("stay_duration_valid", False),
            SlotSet("duration_attempts", attempts),
        ]


_MOVE_REPORT_RE = re.compile(
    r"\b((?:report|register)\w*\s+(?:my\s+|a\s+|the\s+|our\s+)?(?:move|moving|relocation)|"
    r"change\s+of\s+address|address\s+change|verhuizing\w*|adreswijziging\w*)\b",
    re.I,
)


class ActionExtractPermitContext(Action):
    """Pre-fill nationality, stay duration and destination city from the user's opening message.

    Without this, the permit flow always asked "Are you an EU/EEA citizen?" even when the user
    had just said "I'm Indian" or "I'm from Spain for 3 months", and the next answer then
    landed on the wrong question.
    """

    def name(self) -> str:
        return "action_extract_permit_context"

    def run(
        self,
        dispatcher: CollectingDispatcher,
        tracker: Tracker,
        domain: Dict[str, Any],
    ) -> List[Dict[str, Any]]:
        latest = (tracker.latest_message.get("text") or "").strip()
        events: List[Dict[str, Any]] = [SlotSet("permit_domestic_move", False), SlotSet("handled_elsewhere", False)]
        if not latest or is_gibberish(latest):
            return events

        # "How do I extend my residence permit?" is not the permit check: answer it directly.
        referral = near_scope_referral(latest)
        if referral:
            dispatcher.utter_message(text=referral)
            return [SlotSet("permit_domestic_move", False), SlotSet("handled_elsewhere", True)]

        # "I'm moving from Zwolle to Den Haag" is a move inside NL -> hand over to check_digid_move.
        if is_domestic_move(latest) or _MOVE_REPORT_RE.search(normalise(latest)) or re.search(r"\bdigid\b", normalise(latest)):
            return [SlotSet("permit_domestic_move", True)]

        canonical, is_eu = extract_country_from_text(latest)
        if canonical is not None and is_eu is not None:
            if canonical == "Switzerland":
                note = "Got it—Switzerland is covered by the same EU/EEA free-movement rules."
            elif is_eu:
                note = f"Got it—{canonical} is an EU/EEA country."
            else:
                note = f"Got it—{canonical} is a non-EU/EEA country."
            dispatcher.utter_message(text=note)
            events.extend([
                SlotSet("eu_citizen", is_eu),
                SlotSet("nationality", canonical),
                SlotSet("citizenship_answer", canonical),
                SlotSet("citizenship_valid", True),
                SlotSet("nationality_valid", True),
            ])
            duration = extract_duration_from_text(latest)
            if duration:
                events.extend([
                    SlotSet("stay_duration", duration),
                    SlotSet("stay_duration_valid", True),
                ])

        city = extract_dutch_city(latest)
        if city:
            display, info, valid = normalize_municipality(city)
            if valid and display and info:
                events.extend([
                    SlotSet("municipality", display),
                    SlotSet("last_municipality", display),
                    SlotSet("municipality_valid", True),
                    SlotSet("municipality_website", info["registration_url"]),
                    SlotSet("municipality_housing_url", info["housing_url"]),
                    SlotSet("municipality_phone", info["phone"]),
                ])
        return events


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

        # Safety net: normalize misspelled nationalities and sync EU/EEA status even on direct calls
        if nationality:
            canon, resolved_eu, _ = resolve_country(nationality)
            if canon is not None and resolved_eu is not None:
                if canon != nationality:
                    nationality = canon
                    events.append(SlotSet("nationality", canon))
                if resolved_eu != eu_citizen:
                    eu_citizen = resolved_eu
                    events.append(SlotSet("eu_citizen", resolved_eu))
            elif normalise(nationality) in EU_EEA_COUNTRIES and not eu_citizen:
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
            # Let utter_ask_want_registration_guide invite the user to name their city in one clean prompt
            events.extend([
                SlotSet("municipality_website", None),
                SlotSet("municipality_phone", None),
            ])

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
            if is_clearly_off_topic(raw) and attempts <= 2:
                dispatcher.utter_message(text=SETTLENL_SCOPE_TEXT)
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


# ---------------------------------------------------------------------------
# Custom Actions — Moving & DigiD
# ---------------------------------------------------------------------------


_ORIGIN_ABROAD_PHRASES = {
    "abroad",
    "outside the netherlands",
    "outside netherlands",
    "outside nl",
    "another country",
    "foreign country",
    "overseas",
}


class ActionExtractMoveContext(Action):
    """Pre-fill origin/destination from the opening message when clearly stated (e.g. 'from India')."""

    def name(self) -> str:
        return "action_extract_move_context"

    def run(
        self,
        dispatcher: CollectingDispatcher,
        tracker: Tracker,
        domain: Dict[str, Any],
    ) -> List[Dict[str, Any]]:
        latest = (tracker.latest_message.get("text") or "").strip()
        norm = normalise(latest)
        events: List[Dict[str, Any]] = []
        if not norm:
            return events

        # Guard against the LLM copying destination_city into origin_city when the user
        # only said "I'm moving to Nijmegen" (without mentioning where they are moving FROM).
        slot_origin = tracker.get_slot("origin_city")
        slot_dest = tracker.get_slot("destination_city")
        if slot_origin and slot_dest and normalise(slot_origin) == normalise(slot_dest):
            if not re.search(r"\b(from|within|inside)\b", norm):
                events.extend([
                    SlotSet("origin_city", None),
                    SlotSet("origin_valid", False),
                ])

        if not tracker.get_slot("origin_city"):
            m_from = re.search(r"\bfrom\s+([a-z][a-z\s-]{1,30}?)(?:\s+(?:to|and|for|in|into|who|but|because)\b|$)", norm)
            if m_from:
                cand = m_from.group(1).strip()
                muni_disp, _, muni_valid = normalize_municipality(cand)
                if cand in _ORIGIN_ABROAD_PHRASES:
                    events.extend([
                        SlotSet("origin_city", "abroad"),
                        SlotSet("origin_valid", True),
                    ])
                elif muni_valid and muni_disp:
                    events.extend([
                        SlotSet("origin_city", muni_disp),
                        SlotSet("origin_valid", True),
                    ])
                else:
                    canon_c, _, _ = resolve_country(cand)
                    if canon_c:
                        events.extend([
                            SlotSet("origin_city", canon_c),
                            SlotSet("origin_valid", True),
                        ])

        if not tracker.get_slot("destination_city"):
            m_to = re.search(r"\bto\s+([a-z][a-z\s-]{1,30}?)(?:\s+(?:for|from|and|in|because|soon)\b|$)", norm)
            if m_to:
                cand_to = m_to.group(1).strip()
                muni_disp, info, muni_valid = normalize_municipality(cand_to)
                if muni_valid and muni_disp and info:
                    events.extend([
                        SlotSet("destination_city", muni_disp),
                        SlotSet("municipality", muni_disp),
                        SlotSet("last_municipality", muni_disp),
                        SlotSet("municipality_valid", True),
                        SlotSet("municipality_website", info["registration_url"]),
                        SlotSet("municipality_housing_url", info["housing_url"]),
                        SlotSet("municipality_phone", info["phone"]),
                    ])

        return events


class ActionValidateOriginCity(Action):
    """Validate origin city/country for reporting a move; reject off-topic/gibberish."""

    def name(self) -> str:
        return "action_validate_origin_city"

    def run(
        self,
        dispatcher: CollectingDispatcher,
        tracker: Tracker,
        domain: Dict[str, Any],
    ) -> List[Dict[str, Any]]:
        raw = tracker.get_slot("origin_city")
        latest = (tracker.latest_message.get("text") or "").strip()
        norm = normalise(raw)

        # Guard against placeholder strings or LLM copying destination_city into origin_city
        dest_slot = tracker.get_slot("destination_city")
        if norm in INVALID_MUNICIPALITY_WORDS or (
            dest_slot
            and norm == normalise(dest_slot)
            and not re.search(r"\b(from|within|inside)\b", normalise(latest))
        ):
            return [
                SlotSet("origin_city", None),
                SlotSet("origin_valid", False),
            ]

        # If the user replied with "from <origin> to <destination>" (e.g. "from amsterdam to arnhem"),
        # immediately sync destination_city and municipality slots too so stale cities never linger!
        extra_events: List[Dict[str, Any]] = []
        m_to = re.search(
            r"\bto\s+([a-z][a-z\s-]{1,30}?)(?:\s+(?:for|from|and|in|because|soon)\b|$)",
            normalise(latest),
        )
        if m_to:
            dest_disp, dest_info, dest_valid = normalize_municipality(m_to.group(1).strip())
            if dest_valid and dest_disp and dest_info:
                extra_events.extend([
                    SlotSet("destination_city", dest_disp),
                    SlotSet("municipality", dest_disp),
                    SlotSet("last_municipality", dest_disp),
                    SlotSet("municipality_valid", True),
                    SlotSet("municipality_website", dest_info["registration_url"]),
                    SlotSet("municipality_housing_url", dest_info["housing_url"]),
                    SlotSet("municipality_phone", dest_info["phone"]),
                ])

        if not norm or is_gibberish(raw):
            attempts = (tracker.get_slot("origin_attempts") or 0) + 1
            return extra_events + [
                SlotSet("origin_city", None),
                SlotSet("origin_valid", False),
                SlotSet("origin_attempts", attempts),
            ]

        if norm in _ORIGIN_ABROAD_PHRASES:
            return extra_events + [
                SlotSet("origin_city", "abroad"),
                SlotSet("origin_valid", True),
                SlotSet("origin_attempts", 0),
            ]

        muni_disp, _, muni_valid = normalize_municipality(raw)
        if muni_valid and muni_disp:
            # Domestic move between Dutch municipalities: already living in NL, so pre-fill
            # stay_duration to avoid an unnecessary "> 4 months?" prompt.
            return extra_events + [
                SlotSet("origin_city", muni_disp),
                SlotSet("origin_valid", True),
                SlotSet("origin_attempts", 0),
                SlotSet("moving_from_abroad", False),
                SlotSet("stay_duration", "more_than_4_months"),
                SlotSet("stay_duration_valid", True),
            ]

        canon_country, _, _ = resolve_country(raw)
        if canon_country:
            return extra_events + [
                SlotSet("origin_city", canon_country),
                SlotSet("origin_valid", True),
                SlotSet("origin_attempts", 0),
            ]

        # Accept plausible short foreign city names (1-3 words, no sentence/off-topic verbs)
        cleaned = re.sub(r"^(?:from|in|city of)\s+", "", norm).strip()
        tokens = cleaned.split()
        if (
            1 <= len(tokens) <= 3
            and re.fullmatch(r"[a-z][a-z\s-]{1,35}", cleaned)
            and not (set(tokens) & (OFF_TOPIC_KEYWORDS | ORIGIN_CITY_REJECT_VERBS))
            and cleaned not in COUNTRY_STOPLIST
            and cleaned not in INVALID_MUNICIPALITY_WORDS
        ):
            display = " ".join(part.capitalize() for part in tokens)
            return [
                SlotSet("origin_city", display),
                SlotSet("origin_valid", True),
                SlotSet("origin_attempts", 0),
            ]

        attempts = (tracker.get_slot("origin_attempts") or 0) + 1
        if is_clearly_off_topic(raw) and attempts <= 2:
            dispatcher.utter_message(text=SETTLENL_SCOPE_TEXT)
        return [
            SlotSet("origin_city", None),
            SlotSet("origin_valid", False),
            SlotSet("origin_attempts", attempts),
        ]


class ActionValidateDestinationCity(Action):
    """Validate destination Dutch municipality immediately upon collection."""

    def name(self) -> str:
        return "action_validate_destination_city"

    def run(
        self,
        dispatcher: CollectingDispatcher,
        tracker: Tracker,
        domain: Dict[str, Any],
    ) -> List[Dict[str, Any]]:
        raw = tracker.get_slot("destination_city")
        display, info, valid = normalize_municipality(raw)
        if not valid or not display or not info:
            attempts = (tracker.get_slot("municipality_attempts") or 0) + 1
            if is_clearly_off_topic(raw) and attempts <= 2:
                dispatcher.utter_message(text=SETTLENL_SCOPE_TEXT)
            return [
                SlotSet("destination_city", None),
                SlotSet("municipality_valid", False),
                SlotSet("municipality_attempts", attempts),
            ]

        return [
            SlotSet("destination_city", display),
            SlotSet("municipality", display),
            SlotSet("last_municipality", display),
            SlotSet("municipality_valid", True),
            SlotSet("municipality_website", info["registration_url"]),
            SlotSet("municipality_housing_url", info["housing_url"]),
            SlotSet("municipality_phone", info["phone"]),
            SlotSet("municipality_attempts", 0),
        ]


_MOVE_REASON_RE = re.compile(
    r"\b(work|job|employ\w*|career|study|studying|student|university|uni|college|school|"
    r"erasmus|exchange|master\w*|bachelor\w*|phd|research|internship|family|partner|spouse|"
    r"marriage|love|personal|housing|home|house|apartment|room|rent|cheaper|closer|commute|"
    r"retire\w*|relocat\w*)\b",
    re.I,
)


class ActionValidateMoveReason(Action):
    """Validate and normalize move reason; reject off-topic/gibberish replies."""

    def name(self) -> str:
        return "action_validate_move_reason"

    def run(
        self,
        dispatcher: CollectingDispatcher,
        tracker: Tracker,
        domain: Dict[str, Any],
    ) -> List[Dict[str, Any]]:
        raw = tracker.get_slot("move_reason")
        norm = normalise(raw)

        if not norm or is_gibberish(raw):
            attempts = (tracker.get_slot("move_reason_attempts") or 0) + 1
            return [
                SlotSet("move_reason", None),
                SlotSet("move_reason_valid", False),
                SlotSet("move_reason_attempts", attempts),
            ]

        tokens = norm.split()
        if _MOVE_REASON_RE.search(norm) and not (set(tokens) & OFF_TOPIC_KEYWORDS):
            normalized_reason = raw
            if len(tokens) > 4:
                if re.search(r"\b(work|job|employ\w*|career)\b", norm):
                    normalized_reason = "work"
                elif re.search(r"\b(internship)\b", norm):
                    normalized_reason = "an internship"
                elif re.search(r"\b(research)\b", norm):
                    normalized_reason = "research"
                elif re.search(r"\b(study|studying|student|university|uni|college|master\w*|bachelor\w*|phd)\b", norm):
                    normalized_reason = "study"
                elif re.search(r"\b(family|partner|spouse|marriage|love)\b", norm):
                    normalized_reason = "family"
                else:
                    normalized_reason = "personal reasons"
            return [
                SlotSet("move_reason", normalized_reason),
                SlotSet("move_reason_valid", True),
                SlotSet("move_reason_attempts", 0),
            ]

        if (
            len(tokens) <= 5
            and not is_clearly_off_topic(raw)
            and not (set(tokens) & OFF_TOPIC_KEYWORDS)
        ):
            return [
                SlotSet("move_reason_valid", True),
                SlotSet("move_reason_attempts", 0),
            ]

        attempts = (tracker.get_slot("move_reason_attempts") or 0) + 1
        if is_clearly_off_topic(raw) and attempts <= 2:
            dispatcher.utter_message(text=SETTLENL_SCOPE_TEXT)
        return [
            SlotSet("move_reason", None),
            SlotSet("move_reason_valid", False),
            SlotSet("move_reason_attempts", attempts),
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
            if is_clearly_off_topic(destination) and attempts <= 2:
                dispatcher.utter_message(text=SETTLENL_SCOPE_TEXT)
            return [
                SlotSet("destination_city", None),
                SlotSet("municipality_valid", False),
                SlotSet("municipality_attempts", attempts),
            ]

        place_text = f" to {display}"
        if origin and not is_clearly_off_topic(origin) and not is_gibberish(origin):
            place_text = f" from {origin} to {display}"

        reason_text = ""
        if reason and not is_clearly_off_topic(reason) and not is_gibberish(reason):
            if not (set(normalise(reason).split()) & OFF_TOPIC_KEYWORDS):
                reason_text = f" for {reason}"

        origin_norm = normalise(origin)
        origin_is_dutch = bool(origin_norm and normalize_municipality(origin)[2])
        origin_country, _, _ = resolve_country(origin) if origin_norm else (None, None, "none")
        origin_is_abroad = bool(
            origin_norm
            and not origin_is_dutch
            and (
                origin_norm in _ORIGIN_ABROAD_PHRASES
                or (origin_country is not None and origin_country != "Netherlands")
            )
        )

        if origin_is_abroad and stay_duration == "less_than_4_months":
            msg = (
                f"Since you are arriving{place_text}{reason_text} from abroad for 4 months or "
                "less, you do not need DigiD beforehand and do not register as a resident in the "
                "BRP. If you need a BSN, you register once in person at an RNI municipality; "
                "afterwards you can apply for DigiD if needed."
            )
        elif origin_is_abroad:
            msg = (
                f"No—since you are moving{place_text}{reason_text} from abroad, you cannot use "
                "DigiD yet for your first registration. Instead, you first need to book an "
                f"in-person appointment at {display}'s city hall to register in the BRP (within "
                "5 days of arrival) and receive your BSN. Once you have your BSN and Dutch "
                "address, you can apply for DigiD at digid.nl to handle Dutch government "
                "services online."
            )
        elif stay_duration == "less_than_4_months":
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
            SlotSet("moving_from_abroad", origin_is_abroad),
            SlotSet("municipality_valid", True),
            SlotSet("municipality_website", info["registration_url"]),
            SlotSet("municipality_housing_url", info["housing_url"]),
            SlotSet("municipality_phone", info["phone"]),
            SlotSet("municipality_attempts", 0),
        ]


# ---------------------------------------------------------------------------
# Custom Actions — Housing Issues
# ---------------------------------------------------------------------------


_HOUSING_CUE_RE = re.compile(
    r"\b(landlord|tenant|rent|rental|room|house|housing|apartment|flat|home|deposit|borg|"
    r"mould|mold|leak|heating|repair|maintenance|overcrowd\w*|crowd\w*|deduct\w*|wage|salary|"
    r"employer|agency|intimidat\w*|threat\w*|harass\w*|evict\w*|contract|service\s*cost\w*|"
    r"unsafe|dirty|noise|illegal|scam|police|living|condition\w*|key|keys|lock)\b",
    re.I,
)


class ActionPrefillHousingIssue(Action):
    """Pre-fill the housing issue (and city) from the opening message so we don't ask for what was just said."""

    def name(self) -> str:
        return "action_prefill_housing_issue"

    def run(
        self,
        dispatcher: CollectingDispatcher,
        tracker: Tracker,
        domain: Dict[str, Any],
    ) -> List[Dict[str, Any]]:
        latest = (tracker.latest_message.get("text") or "").strip()
        norm = normalise(latest)
        events: List[Dict[str, Any]] = []
        if not latest or is_gibberish(latest):
            return events
        if not tracker.get_slot("housing_issue_type") and _HOUSING_PROBLEM_RE.search(norm):
            events.append(SlotSet("housing_issue_type", housing_issue_label(latest)))
        if not tracker.get_slot("housing_municipality"):
            city = extract_dutch_city(latest, preps="in|to")
            if city:
                events.append(SlotSet("housing_municipality", city))
        return events


class ActionValidateHousingIssue(Action):
    """Validate housing issue description; reject off-topic/gibberish inputs."""

    def name(self) -> str:
        return "action_validate_housing_issue"

    def run(
        self,
        dispatcher: CollectingDispatcher,
        tracker: Tracker,
        domain: Dict[str, Any],
    ) -> List[Dict[str, Any]]:
        raw = tracker.get_slot("housing_issue_type")
        norm = normalise(raw)

        if not norm or is_gibberish(raw):
            attempts = (tracker.get_slot("housing_issue_attempts") or 0) + 1
            return [
                SlotSet("housing_issue_type", None),
                SlotSet("housing_issue_valid", False),
                SlotSet("housing_issue_attempts", attempts),
            ]

        latest = (tracker.latest_message.get("text") or "").strip()
        if mentions_violence(raw) or mentions_violence(latest):
            dispatcher.utter_message(text=VIOLENCE_SAFETY_TEXT)
            return [
                SlotSet("housing_issue_valid", True),
                SlotSet("housing_issue_attempts", 0),
            ]

        if _HOUSING_CUE_RE.search(norm):
            return [
                SlotSet("housing_issue_valid", True),
                SlotSet("housing_issue_attempts", 0),
            ]

        if is_clearly_off_topic(raw) or (set(norm.split()) & OFF_TOPIC_KEYWORDS):
            attempts = (tracker.get_slot("housing_issue_attempts") or 0) + 1
            if attempts <= 2:
                dispatcher.utter_message(text=SETTLENL_SCOPE_TEXT)
            return [
                SlotSet("housing_issue_type", None),
                SlotSet("housing_issue_valid", False),
                SlotSet("housing_issue_attempts", attempts),
            ]

        return [
            SlotSet("housing_issue_valid", True),
            SlotSet("housing_issue_attempts", 0),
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
        latest = (tracker.latest_message.get("text") or "").strip()

        # Guard against the LLM inventing a city (e.g. copying "Huissen" from an example) when the
        # user never named one: only accept a city the user actually mentioned in this conversation
        # or one we confirmed earlier.
        user_texts = user_messages(tracker)
        if valid and display and user_texts and not (
            any(city_mentioned_in(t, display) for t in user_texts[-6:])
            or normalise(tracker.get_slot("last_municipality")) == normalise(display)
        ):
            return [
                SlotSet("housing_municipality", None),
                SlotSet("municipality_valid", False),
            ]

        housing_type = tracker.get_slot("housing_type")
        raw_issue = tracker.get_slot("housing_issue_type")
        if raw_issue and _HOUSING_CUE_RE.search(normalise(raw_issue)):
            issue = raw_issue
        else:
            issue = "this landlord or employer housing issue"
        deduction = tracker.get_slot("housing_deduction")

        if not valid or not display or not info:
            attempts = (tracker.get_slot("municipality_attempts") or 0) + 1
            if is_clearly_off_topic(raw_city) and attempts <= 2:
                dispatcher.utter_message(text=SETTLENL_SCOPE_TEXT)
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

        violent = mentions_violence(raw_issue) or mentions_violence(latest)
        msg = build_housing_desk_text(display, info, context_bits, violent)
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


# ---------------------------------------------------------------------------
# Custom Actions — Shared Guards & Counters
# ---------------------------------------------------------------------------


_YES_NO_START_RE = re.compile(
    r"^(?:yes|yeah|yep|yup|ya|sure|ok|okay|please|no|nope|nah|not|nee|ja|definitely|of\s+course|absolutely)\b",
    re.I,
)


_GUIDE_INTENT_RE = re.compile(
    r"\b(register\w*|registration|inschrijv\w*|brp|report\w*\s+(?:my\s+|the\s+|a\s+)?move|steps?|checklist|guide|appointment)\b",
    re.I,
)


def _new_question_answer(text: Optional[str]) -> Optional[str]:
    """Answer for a message that is a new question rather than a yes/no reply, else None."""
    norm = normalise(text)
    if not norm or len(norm.split()) < 4 or _YES_NO_START_RE.match(norm):
        return None
    # "how do I register?", "send me the steps": that is a yes to the guide, not a new question.
    if _GUIDE_INTENT_RE.search(norm):
        return None
    recovered = _try_deterministic_in_scope_recovery(text or "")
    if not recovered or recovered in (_GOODBYE_TEXT, _GREET_TEXT, SETTLENL_SCOPE_TEXT):
        return None
    if recovered.startswith(("You're welcome!", "No problem! The EU/EEA")):
        return None
    return recovered


class ActionDeclineGuideAck(Action):
    """Say 'no problem' after a declined guide, unless we just answered a new question instead."""

    def name(self) -> str:
        return "action_decline_guide_ack"

    def run(self, dispatcher: CollectingDispatcher, tracker: Tracker, domain: Dict[str, Any]) -> List[Dict[str, Any]]:
        if tracker.get_slot("new_question_answered"):
            return [SlotSet("new_question_answered", False)]
        dispatcher.utter_message(text="No problem! You can check the website whenever you're ready.")
        return []


class ActionGoodbyeUnlessAnswered(Action):
    """Say goodbye after 'anything else? -> no', unless we just answered a new question instead."""

    def name(self) -> str:
        return "action_goodbye_unless_answered"

    def run(self, dispatcher: CollectingDispatcher, tracker: Tracker, domain: Dict[str, Any]) -> List[Dict[str, Any]]:
        if tracker.get_slot("new_question_answered"):
            return [SlotSet("new_question_answered", False)]
        dispatcher.utter_message(text=_GOODBYE_TEXT)
        return []


class ActionHandleHumanHandoff(Action):
    """Replace Rasa's default 'cannot connect you to a human' with safety help or an in-scope answer."""

    def name(self) -> str:
        return "action_handle_human_handoff"

    def run(self, dispatcher: CollectingDispatcher, tracker: Tracker, domain: Dict[str, Any]) -> List[Dict[str, Any]]:
        message = (tracker.latest_message.get("text") or "").strip()
        recovered = _try_deterministic_in_scope_recovery(message)
        if recovered and recovered != SETTLENL_SCOPE_TEXT:
            dispatcher.utter_message(text=recovered)
            return []
        dispatcher.utter_message(
            text=(
                "I can't connect you to a person, but here is who can help: your **municipality** "
                "(phone **14 + area code**) for registration and local taxes, Het Juridisch Loket "
                "(**0800-8020**, free) for legal questions, and **113** (0800-0113) if you are struggling "
                "emotionally. In an emergency call **112**."
            )
        )
        return []


class ActionValidateBooleanReply(Action):
    """Conservative guard rejecting clear off-topic/gibberish on yes/no prompts,
    while smartly accepting a Dutch city name or duration update on the registration guide prompt."""

    def name(self) -> str:
        return "action_validate_boolean_reply"

    def run(
        self,
        dispatcher: CollectingDispatcher,
        tracker: Tracker,
        domain: Dict[str, Any],
    ) -> List[Dict[str, Any]]:
        latest = (tracker.latest_message.get("text") or "").strip()
        # A new question instead of a yes/no ("a year later he won't return the deposit",
        # "what if I ignore this one too?"): answer it and close the yes/no step quietly.
        new_answer = _new_question_answer(latest)
        if new_answer and not normalize_municipality(latest)[2]:
            dispatcher.utter_message(text=new_answer)
            answered: List[Dict[str, Any]] = [SlotSet("boolean_reply_valid", True), SlotSet("boolean_attempts", 0)]
            for slot in ("want_housing_guide", "want_registration_guide", "want_move_guide", "anything_else"):
                if tracker.get_slot(slot) is not None:
                    answered.append(SlotSet(slot, False))
            answered.append(SlotSet("new_question_answered", True))
            return answered
        # "so do I need to register in the BRP?" on the guide offer means yes.
        guide_yes: List[Dict[str, Any]] = []
        norm_latest = normalise(latest)
        if latest and _GUIDE_INTENT_RE.search(norm_latest) and not re.match(r"^(?:no|nope|nah|not)\b", norm_latest):
            for slot in ("want_housing_guide", "want_registration_guide", "want_move_guide"):
                if tracker.get_slot(slot) is False:
                    guide_yes.append(SlotSet(slot, True))
        if guide_yes:
            return [SlotSet("boolean_reply_valid", True), SlotSet("boolean_attempts", 0)] + guide_yes
        if latest and (is_gibberish(latest) or is_clearly_off_topic(latest)):
            attempts = (tracker.get_slot("boolean_attempts") or 0) + 1
            if attempts <= 2:
                if is_clearly_off_topic(latest):
                    dispatcher.utter_message(text=SETTLENL_SCOPE_TEXT)
                else:
                    dispatcher.utter_message(text="Sorry, I didn't catch a yes or no answer.")
            return [
                SlotSet("boolean_reply_valid", False),
                SlotSet("boolean_attempts", attempts),
            ]

        events: List[Dict[str, Any]] = [
            SlotSet("boolean_reply_valid", True),
            SlotSet("boolean_attempts", 0),
        ]

        # If we're in check_permit_and_registration asking whether they want the guide,
        # handle two natural user replies smoothly:
        # 1) Naming their Dutch city directly (e.g. "I want to live in Nijmegen") -> treat as Yes + fill city!
        # 2) Updating stay duration to > 4 months (e.g. "yes, if I stay longer than 4 months") -> clarify BRP rule!
        if latest and tracker.get_slot("eu_citizen") is not None:
            city_disp, city_info, city_valid = normalize_municipality(latest)
            if city_valid and city_disp and city_info:
                events.extend([
                    SlotSet("want_registration_guide", True),
                    SlotSet("municipality", city_disp),
                    SlotSet("last_municipality", city_disp),
                    SlotSet("municipality_valid", True),
                    SlotSet("municipality_website", city_info["registration_url"]),
                    SlotSet("municipality_housing_url", city_info["housing_url"]),
                    SlotSet("municipality_phone", city_info["phone"]),
                ])
            if (
                tracker.get_slot("stay_duration") == "less_than_4_months"
                and parse_stay_duration(latest) == "more_than_4_months"
            ):
                eu_flag = bool(tracker.get_slot("eu_citizen"))
                if eu_flag:
                    dispatcher.utter_message(
                        text=(
                            "Good catch! If you stay **longer than 4 months** as an EU/EEA/Swiss citizen, "
                            "you still don't need a residence permit, **but you must register in the BRP** "
                            "at your municipality within 5 days of arrival to get your BSN."
                        )
                    )
                else:
                    dispatcher.utter_message(
                        text=(
                            "Good catch! If you stay **longer than 4 months** as a non-EU/EEA citizen, "
                            "you will likely need a residence permit through the **IND** (`ind.nl`) and "
                            "must register in the **BRP** at your municipality after arriving."
                        )
                    )
                events.extend([
                    SlotSet("stay_duration", "more_than_4_months"),
                    SlotSet("want_registration_guide", True),
                ])

        return events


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
