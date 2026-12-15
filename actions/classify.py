"""Regex intent cues: domain / reply signals, off-topic checks, safety cues and question types."""

from __future__ import annotations

import re
from typing import Optional

from .nlp import OFF_TOPIC_KEYWORDS, STRONG_OFF_TOPIC, has_real_words, is_gibberish, normalise
from .knowledge import lookup_term_match, normalize_municipality, resolve_country


DOMAIN_SIGNAL_RE = re.compile(
    r"\b("
    r"tax|taxes|belasting\w*|aanslag\w*|heffing\w*|afval\w*|riool\w*|woz\w*|ozb|"
    r"kwijtscheld\w*|remission|waiver|incasso|betalings\w*|vervaldatum|herinnering|"
    r"aanmaning|dwangbevel|bezwaar\w*|object|objection|appeal|waterschap\w*|zuiverings\w*|reinigings\w*|"
    r"pay|paying|paid|payment|amount|money|cost|costs|fee|fees|bill|bills|rate|rates|"
    r"same|everyone|everybody|equal|fair|reduce|afford|instalment\w*|installment\w*|"
    r"letter|letters|brief|envelope|document|term|terms|word|words|phrase|mean|means|meaning|explain|"
    r"permit|permits|verblijfs\w*|visa|mvv|ind|immigration|naturalis\w*|"
    r"brp|rni|bsn|burgerservice\w*|register\w*|inschrijv\w*|uittreksel|briefadres|"
    r"digid|digi-d|dicky day|dicki day|diggy d|digi day|mijnoverheid|berichtenbox|login|password|credentials|"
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


REPLY_SIGNAL_RE = re.compile(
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
    if DOMAIN_SIGNAL_RE.search(norm):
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
    if REPLY_SIGNAL_RE.search(norm):
        return True
    if DOMAIN_SIGNAL_RE.search(norm):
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


def has_off_topic_override(text: Optional[str]) -> bool:
    """Return True when text contains clear off-topic request cues without domain signal."""
    norm = normalise(text)
    if not norm:
        return False
    tokens = set(norm.split())
    # "order a pizza to my BRP address": a strong off-topic word wins over an in-scope word.
    if tokens & STRONG_OFF_TOPIC:
        return True
    if has_domain_signal(norm):
        return False
    if tokens & OFF_TOPIC_KEYWORDS:
        return True
    if re.search(r"\b(buy|purchase)\s+(a|an|some|used)\b", norm):
        return True
    return False


def _is_off_topic(text: Optional[str], has_allowed_signal) -> bool:
    """Shared off-topic check parameterized by the allowed-signal predicate."""
    if not text or not text.strip():
        return False
    if is_gibberish(text):
        return False
    if has_off_topic_override(text):
        return True
    norm = normalise(text)
    if not has_real_words(norm, min_words=2):
        return False
    return not has_allowed_signal(norm)


def is_clearly_off_topic(text: Optional[str]) -> bool:
    """Return True for coherent non-gibberish sentences clearly outside SettleNL's scope."""
    return _is_off_topic(text, has_conversational_reply_signal)


def is_top_level_off_topic(text: Optional[str]) -> bool:
    """Classify top-level unhandled messages as out-of-scope vs gibberish/unclear."""
    return _is_off_topic(text, has_domain_signal)


GRATITUDE_RE = re.compile(
    r"\b(thanks|thank you|thank|thx|thnx|ty|bedankt|dank je|dankjewel|appreciate|helpful|awesome|great|nice|cheers)\b",
    re.I,
)


SMALL_TALK_RE = re.compile(
    r"\b(how are you|how s it going|whats up|what s up|who are you|what are you|your name|"
    r"are you a bot|are you human|are you ai|funny bot|good bot|nice bot|smart bot|good job|well done)\b",
    re.I,
)


GREET_RE = re.compile(
    r"^(?:hi|hiya|heya|hey|hello|hallo|hoi|yo|howdy|greetings|good\s+(?:morning|afternoon|evening)|"
    r"hi\s+there|hello\s+there|hey\s+there)\b",
    re.I,
)


TOPIC_SWITCH_PREFIX_RE = re.compile(
    r"^\s*(?:never\s*mind|nevermind|actually|forget\s+(?:it|that)|sorry|ok|okay|no)\b[\s,.!:;-]*(\S.*)$",
    re.I,
)


TOESLAGEN_CUE_RE = re.compile(
    r"\b(toeslag\w*|huurtoeslag|zorgtoeslag|rent\s+(?:support|allowance|subsidy|benefit)|"
    r"housing\s+(?:allowance|benefit)|money\s+back\s+for\s+(?:my\s+)?rent|help\s+(?:paying|with)\s+(?:my\s+)?rent|"
    r"allowance|benefit\s+from\s+rent)\b",
    re.I,
)


SCAM_RE = re.compile(
    r"\b(gift\s*cards?|giftcards?|itunes|google\s+play\s+cards?|bitcoin|crypto|western\s+union|"
    r"pay\s+(?:right\s+)?now\s+(?:or|with|by)|(?:called|phoned|whatsapp\w*|texted|sms\w*)\s+(?:me\s+)?"
    r"(?:saying|claiming|pretending)|(?:pretend\w*|claim\w*)\s+to\s+be\s+from|is\s+this\s+(?:a\s+)?scam|"
    r"phishing|suspicious\s+(?:call|email|message|link|sms))\b",
    re.I,
)


def is_scam_report(text: Optional[str]) -> bool:
    return bool(SCAM_RE.search(normalise(text)))


NON_PAYMENT_RE = re.compile(
    r"\b(?:what\s+(?:happens|will\s+happen)\s+if\s+i\s+(?:don\s*t|dont|do\s+not|cannot|can\s*t|cant)\s+pay|"
    r"(?:if|when)\s+i\s+(?:still\s+|just\s+|simply\s+)?(?:don\s*t|dont|do\s+not)\s+pay|"
    r"(?:what\s+if|if|when)\s+i\s+(?:just\s+|also\s+)?ignore|(?:don\s*t|dont|didn\s*t|didnt|forgot\s+to)\s+pay\s+(?:on\s+time|in\s+time)|"
    r"miss\w*\s+the\s+(?:deadline|payment|vervaldatum)|pay\w*\s+late|late\s+payment|not\s+paid\s+(?:on\s+)?time)\b",
    re.I,
)


PAY_IN_PARTS_RE = re.compile(
    r"\b(pay\w*\s+(?:it\s+|this\s+)?in\s+(?:parts|instal+ments?|terms|termijnen)|pay\w*\s+(?:it\s+)?(?:monthly|per\s+month|each\s+month)|"
    r"spread\s+(?:the\s+)?payments?|split\s+(?:the\s+)?(?:payment|bill)|termijn\w*|payment\s+plan|"
    r"(?:can\s*t|cannot|can\s+not)\s+pay\s+(?:it\s+|this\s+)?(?:all\s+)?at\s+once|"
    r"betalingsregeling|direct\s+debit|automatische\s+incasso)\b",
    re.I,
)


_UI_HIT_RE = re.compile(
    r"\bhit\s+(?:the\s+)?(?:wrong\s+)?(?:button|key|enter|send|submit|return|tab|link)\b",
    re.I,
)

VIOLENCE_RE = re.compile(
    r"\b(beat(?:s|en|ing)?|punch\w*|kick\w*|slap\w*|assault\w*|attack\w*|"
    r"violen\w*|weapon|knife|gun|kill\w*|threaten\w*\s+(?:to\s+)?(?:hurt|kill|beat|hit|me|us)|"
    r"threat\w*\s+(?:of\s+)?violence|in\s+danger|unsafe\s+for\s+me|scared\s+for\s+my\s+life|abus\w*)\b|"
    r"\b(?:he|she|they|partner|husband|wife|boyfriend|girlfriend|landlord|landlady|boss|employer|"
    r"roommate|housemate|someone|somebody|man|woman|people)\b.{0,24}\b(?:hit|hits|hitting|hurt|hurts|hurting)\b|"
    r"\b(?:hit|hits|hitting|hurt|hurts|hurting)\s+(?:me|us|him|her|them|my\s+(?:child|kids?|partner|wife|husband|face|head|body))\b|"
    r"\bgetting\s+(?:hit|hurt|beaten)\b",
    re.I,
)


def mentions_violence(text: Optional[str]) -> bool:
    norm = normalise(text)
    if not norm or _UI_HIT_RE.search(norm):
        return False
    return bool(VIOLENCE_RE.search(norm))


DISTRESS_RE = re.compile(
    r"\b(can\s*t\s+cope|cannot\s+cope|can\s*t\s+take\s+(?:it|this)|want\s+to\s+disappear|"
    r"want\s+to\s+die|wish\s+i\s+(?:was|were)\s+dead|end\s+(?:it\s+all|my\s+life)|kill\s+myself|"
    r"suicid\w*|self\s*harm|hurt\s+myself|no\s+reason\s+to\s+live|give\s+up\s+on\s+(?:life|everything)|"
    r"feel\s+(?:so\s+|very\s+|really\s+)?(?:alone|lonely|hopeless|desperate|depressed)|"
    r"nobody\s+(?:helps|cares)|so\s+overwhelmed|completely\s+overwhelmed)\b",
    re.I,
)


def mentions_distress(text: Optional[str]) -> bool:
    return bool(DISTRESS_RE.search(normalise(text)))


REMISSION_CUE_RE = re.compile(
    r"\b(waive\w*|no\s+income|(?:any\s+)?way\s+(?:to\s+)?not\s+(?:have\s+to\s+)?pay|"
    r"can\s*t\s+afford|cannot\s+afford|too\s+poor|not\s+enough\s+money)\b",
    re.I,
)


OBJECTION_CUE_RE = re.compile(
    r"\b(can\s+i\s+(?:object|appeal|complain)|object\s+to|objection|appeal\s+(?:the|this|it)|"
    r"disagree\s+with\s+(?:the|this|my)\s+(?:bill|amount|tax|letter|assessment|aanslag))\b",
    re.I,
)


VERIFY_LETTER_RE = re.compile(
    r"\b((?:really|actually|genuinely|truly)\s+from\s+(?:the\s+)?\w+|is\s+(?:this|it|the\s+letter)\s+(?:real|legit\w*|genuine|fake)|"
    r"fake\s+(?:letter|email|bill)|check\s+if\s+(?:a|the|this)\s+letter\s+is\s+real)\b",
    re.I,
)


HOUSING_PROBLEM_RE = re.compile(
    r"\b(landlord|landlady|verhuurder|deposit|borg|mou?ld|leak\w*|heating|repair\w*|maintenance|"
    r"overcrowd\w*|deduct\w*|intimidat\w*|harass\w*|evict\w*|unsafe|agency\s+hous\w*|\d+\s+people)\b|"
    r"\btake\w*\s+\d+\s*(?:euro|eur)\b.*\b(?:salary|wage|pay)\b",
    re.I,
)


GOODBYE_SHORT_RE = re.compile(
    r"^(?:(?:no|ok|okay|great|perfect|cool|alright|cheers|thanks?|thank\s+you)[\s,!.]+)*"
    r"(?:bye|goodbye|bye bye|bye now|bye for now|see you|see ya|cya|later|doei|dag|tot ziens|no thanks|"
    r"that\s?s all|that\s?s it|that\s?s it for now|that\s?s all for now|nothing else|all good|i m done|im done|i am done|"
    r"no more questions?|nothing more)[!.\s]*$",
    re.I,
)


NEW_QUESTION_RE = re.compile(
    r"^(?:(?:ok|okay|so|alright|right|well|and)\s+)*(?:i\s+have\s+|one\s+more\s+|got\s+)?(?:a\s+|one\s+)?"
    r"(?:new|other|another|different|next)\s+question\s*$",
    re.I,
)


PROCEDURAL_TERM_RE = re.compile(
    r"\b(where\s+(?:do|can|to)|how\s+(?:do|can|to)|apply|start\s+using|get\s+(?:a|the|my)|obtain|request|activate|sign\s+up)\b|"
    r"\bneed\b.*\bhow\b",
    re.I,
)


IBAN_RE = re.compile(r"\b[A-Z]{2}\d{2}\s?[A-Z]{4}\s?\d{4}\s?\d{4}\s?\d{2,}\b")


PAY_FOR_ME_RE = re.compile(
    r"\b(please\s+pay\s+(?:my|the|this)|pay\s+(?:it|this|my\s+\w+)\s+for\s+me|"
    r"(?:can|could)\s+you\s+pay\s+(?:my|the|this|it))\b",
    re.I,
)


DEFINITION_Q_RE = re.compile(r"^(?:what\s+(?:is|are|does)|what\s+s|meaning\s+of|define)\b", re.I)


EU_UNCERTAINTY_RE = re.compile(
    r"\b(idk|i\s*don\s*t\s*know|not\s*sure|unsure|what\s*s\s*in\s*the\s*eu|what\s*is\s*in\s*the\s*eu|"
    r"which\s*countries\s*(?:are\s*)?in\s*the\s*eu|what\s*is\s*the\s*eu|what\s*is\s*eea|"
    r"what\s*(?:does|do|is|s)\s*(?:the\s*)?(?:eu|eea|eu\s*eea)(?:\s*mean\w*)?|(?:eu|eea)\s*means?|meaning\s*of\s*(?:eu|eea))\b",
    re.I,
)


MOVE_REPORT_RE = re.compile(
    r"\b((?:report|register)\w*\s+(?:my\s+|a\s+|the\s+|our\s+)?(?:move|moving|relocation)|"
    r"change\s+of\s+address|address\s+change|verhuizing\w*|adreswijziging\w*)\b",
    re.I,
)


MOVE_REASON_RE = re.compile(
    r"\b(work|job|employ\w*|career|study|studies|studying|student|university|uni|college|school|"
    r"erasmus|exchange|master\w*|bachelor\w*|phd|research|internship|family|partner|spouse|"
    r"marriage|love|personal|housing|home|house|apartment|room|rent|cheaper|closer|commute|"
    r"retire\w*|relocat\w*)\b",
    re.I,
)


HOUSING_CUE_RE = re.compile(
    r"\b(landlord|tenant|rent|rental|room|house|housing|apartment|flat|home|deposit|borg|"
    r"mould|mold|leak|heating|repair|maintenance|overcrowd\w*|crowd\w*|deduct\w*|wage|salary|"
    r"employer|agency|intimidat\w*|threat\w*|harass\w*|evict\w*|contract|service\s*cost\w*|"
    r"unsafe|dirty|noise|illegal|scam|police|living|condition\w*|key|keys|lock)\b",
    re.I,
)


YES_NO_START_RE = re.compile(
    r"^(?:yes|yeah|yep|yup|ya|sure|ok|okay|please|no|nope|nah|not|nee|ja|definitely|of\s+course|absolutely)\b",
    re.I,
)


GUIDE_INTENT_RE = re.compile(
    r"\b(register\w*|registration|inschrijv\w*|brp|report\w*\s+(?:my\s+|the\s+|a\s+)?move|steps?|checklist|guide|appointment)\b",
    re.I,
)


# "Can you log in for me?", "here is my DigiD password", "fill in the form for me with my DigiD".
CREDENTIALS_RE = re.compile(
    r"\b(?:password|wachtwoord|pin\s*code|sms\s*code|inlog\w*|login\s+(?:details|info\w*|data|code)|"
    r"(?:log|sign)\s*in\s+(?:for|as)\s+me|can\s+you\s+(?:log\s*in|login|sign\s*in)|"
    r"(?:fill\s+(?:in|out)|submit|complete|send)\s+(?:the\s+|this\s+|my\s+|a\s+)?(?:\w+\s+)?(?:form|application|aanvraag)\s+for\s+me|"
    r"for\s+me\s+with\s+my\s+digid|my\s+digid\s+(?:login|username|code))\b",
    re.I,
)

# "huh?", "what did you just say?": the user did not understand the last answer.
CONFUSED_RE = re.compile(
    r"^(?:huh|eh|hm+|what|sorry|pardon|come\s+again)\W*$|\bwhat\s+did\s+you\s+(?:just\s+)?(?:say|mean)\b|"
    r"\bsay\s+(?:that|it)\s+again\b|\bi\s+(?:still\s+)?don\s*t\s+(?:get|understand)\s+(?:it|that|you)\b",
    re.I,
)

STAY_UNSURE_RE = re.compile(
    r"\b(not\s+sure|unsure|don\s*t\s+know|dont\s+know|idk|no\s+idea|depends|undecided|maybe)\b",
    re.I,
)

# "the landlord wants 3 months rent as borg, is that normal?"
DEPOSIT_QUESTION_RE = re.compile(
    r"\b(?:borg|deposit|waarborgsom)\b.*\b(?:normal|allowed|legal|too\s+much|how\s+much|maximum|max|ok|okay|usual|standard)\b",
    re.I,
)
