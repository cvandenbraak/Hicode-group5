"""Text normalisation, fuzzy matching and basic word lists (gibberish, off-topic, stoplists)."""

from __future__ import annotations

import difflib
import re
import unicodedata
from typing import Optional


INVALID_MUNICIPALITY_WORDS = {
    "yes",
    "issue",
    "issues",
    "tissue",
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


def similarity(a: str, b: str) -> float:
    return difflib.SequenceMatcher(None, a, b).ratio()


def fuzzy_score(a: str, b: str) -> float:
    """Combined similarity using SequenceMatcher and normalized Damerau-Levenshtein."""
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    seq = similarity(a, b)
    max_len = max(len(a), len(b))
    dl_sim = 1.0 - (damerau_levenshtein(a, b) / max_len)
    return max(seq, dl_sim)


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


def has_real_words(norm: str, min_words: int = 2) -> bool:
    words = [re.sub(r"[^a-z]", "", tok) for tok in norm.split()]
    valid_words = [w for w in words if len(w) >= 1 and (len(w) <= 2 or re.search(r"[aeiouy]", w))]
    return len(valid_words) >= min_words


STRONG_OFF_TOPIC = {
    "pizza", "burger", "sushi", "weather", "forecast", "joke", "jokes", "riddle", "poem", "song",
    "movie", "recipe", "hotel", "flight", "restaurant",
}


def has_strong_off_topic(text: Optional[str]) -> bool:
    norm = normalise(text)
    return bool(norm) and bool(set(norm.split()) & STRONG_OFF_TOPIC)
