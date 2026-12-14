"""
Intent classification: keyword rules first, optional Gemini fallback.
Implements AGENTS.md Section 4 (LLM is optional) and Section 12 Rule 4.
SOS keywords are detected BEFORE this module is called (see router).
"""
from __future__ import annotations
import json
import logging
import os
import pathlib
import re
from typing import Optional

from app.schemas import LLMIntentResponse
from app.sos import is_sos

logger = logging.getLogger(__name__)

GEMINI_MODEL = "gemini-3.5-flash-lite"
INTENTS: frozenset[str] = frozenset({
    "website",
    "ticket",
    "facilities",
    "crowd_status",
    "divert",
    "lost_person",
    "found_person",
    "language_switch",
    "subscribe",
    "unsubscribe",
    "sos",
    "menu",
})

# Keyword rules
# Priority-ordered rule list: higher-priority intents are listed first.
# Order: lost_person, found_person, divert, crowd_status, facilities,
#        ticket, website, subscribe, unsubscribe, language_switch.
# When a message matches multiple intents the first match wins.
_LANGUAGE_NAMES = (
    "english", "hindi", "bengali", "bangla", "marathi", "gujarati", "telugu", "tamil", "angrezi",
    "हिंदी", "हिन्दी", "अंग्रेजी", "বাংলা", "মরাঠী", "मराठी", "ગુજરાતી", "తెలుగు", "தமிழ்",
)
_PERSON_NOUNS = (
    "person|child|kid|son|daughter|mother|father|mom|dad|parent|parents|"
    "wife|husband|brother|sister|friend|family|relative|grandmother|grandfather|"
    "uncle|aunt|elder|boy|girl|baby|man|woman"
)

RULES_ORDERED: list[tuple[str, list[str], list[str]]] = [
    (
        "lost_person",
        ["missing", "child", "separated", "khoya", "lost person", "gumshuda", "lost child", "lost and found", "lost & found"],
        ["खोया", "गुम", "बच्चा", "बिछड़", "लापता", "हारিয়ে", "হারানো", "हरवला", "ખોવાઈ", "పోయిన", "காணவில்லை"],
    ),
    (
        "found_person",
        ["found", "wandering", "mila", "found child", "found person"],
        ["मिला", "व्यक्ति", "भटक", "बच्चा मिला", "খুঁজে", "सापडला", "મળ્યો", "దొరికిన", "கிடைத்தார்"],
    ),
    (
        "divert",
        ["route", "avoid", "alternate", "rasta", "detour", "direction", "corridor", "divert", "safe divert", "divert route", "safe divert route"],
        [
            "जाएं", "रास्ता", "बचें", "मार्ग", "निकास", "सुरक्षित वैकल्पिक मार्ग", "वैकल्पिक मार्ग", "सुरक्षित रास्ता बताएं",
            "পথ", "রুট", "বিকল্প", "বিকল্প নিরাপদ রুট", "বিকল্প রুট",
            "रस्ता", "मार्ग", "पर्यायी सुरक्षित मार्ग", "पर्यायी मार्ग",
            "રસ્તો", "વૈકલ્પિક સુરક્ષિત રસ્તો", "વૈકલ્પિક માર્ગ", "વૈકલ્પિક", "માર્ગ",
            "దారి", "సురక్షిత ప్రత్యామ్నాయం", "సురక్షిత ప్రత్యామ్నాయ మార్గం", "ప్రత్యామ్నాయ", "మార్గం",
            "பாதை", "மாற்றுப் பாதை", "பாதுகாப்பான மாற்று வழி", "மாற்று வழி", "வழி", "மாற்று",
        ],
    ),
    (
        "crowd_status",
        ["crowd", "crowded", "density", "safe", "zone", "bheed", "level", "rush", "status", "people", "crowd status"],
        [
            "भीड़", "घाट", "सुरक्षित", "स्तर", "हालत", "भीड़ स्थिति", "घाटों पर भीड़ स्थिति",
            "ভিড়", "ঘাট", "ঘাটের ভিড়",
            "गर्दी", "घाटावर", "घाटावरील गर्दी",
            "ભીડ", "ઘાટ", "ઘાટ પર ભીડ",
            "రద్దీ", "ఘాట్", "ఘాట్ రద్దీ",
            "கூட்டம்", "படித்துறை", "படித்துறை கூட்டம்",
        ],
    ),
    (
        "facilities",
        [
            "facility", "facilities", "toilet", "washroom", "restroom", "water", "drinking", "medical",
            "doctor", "hospital", "dispensary", "police", "langar", "prasad", "tent", "ashram",
            "dharamsala", "complaint", "helpline", "shauchalay", "paani",
        ],
        [
            "सुविधा", "सुविधाएं", "शौचालय", "पानी", "जल", "डॉक्टर", "दवा", "अस्पताल", "पुलिस", "लंगर", "प्रसाद",
            "आश्रम", "धर्मशाला", "रुकना", "शिकायत", "हेल्पलाइन", "चिकित्सा", "पेयजल",
            "টয়লেট", "জল", "ডাক্তার", "সমস্যা", "চিকিৎসা", "পানীয় জল",
            "पाणी", "दवाखाना", "वैद्यकीय",
            "પાણી", "પ્રશ્ન", "તબીબી", "દવા",
            "వైద్య", "నీరు", "సౌకర్యాలు", "వైద్య కేంద్రం",
            "மருத்துவ", "மருத்துவர்", "தண்ணீர்", "குடிநீர்", "வசதிகள்",
        ],
    ),
    (
        "ticket",
        ["ticket", "pass", "snan pass", "epass", "e-pass", "booking", "darshan", "entry token", "bath pass", "get snan pass", "book free snan pass"],
        [
            "टिकट", "पास", "स्नान पास", "स्नान ई-पास", "ई-पास", "बुकिंग", "टोकन", "दर्शन", "स्नान ई-पास प्राप्त करें", "स्नान ई-पास बुक करें",
            "টিকিট", "পাস", "স্নান পাস", "স্নান ই-পাস", "বিনামূল্যে স্নান পাস", "স্নান ই-পাস বুক করুন",
            "तिकीट", "स्नान ई-पास", "मोफत स्नान ई-पास", "स्नान ई-पास बुक करा",
            "ટિકિટ", "સ્નાન ઇ-પાસ", "મફત સ્નાન ઇ-પાસ", "સ્નાન ઇ-પાસ બુક કરો",
            "టికెట్", "స్నాన ఈ-పాస్", "ఉచిత స్నాన ఈ-పాస్", "స్నాన ఈ-పాస్ బుక్ చేసుకోండి",
            "டிக்கெட்", "நீராடல் பாஸ்", "இலவச நீராடல் பாஸ்", "நீராடல் இ-பாஸ் பதிவு செய்யவும்", "இ-பாஸ்", "நீராடல்",
        ],
    ),
    (
        "website",
        [
            "website", "dashboard", "portal", "live map", "web link", "web app",
            "open website", "open map", "open dashboard", "live dashboard", "map link",
            "view dashboard", "view map", "live map & website", "open live dashboard",
        ],
        [
            "वेबसाइट", "डैशबोर्ड", "पोर्टल", "नक्शा", "मैप", "साइट", "वेब लिंक", "लाइव मैप",
            "लाइव डैशबोर्ड", "वेबसाइट खोलें", "नक्शा देखें", "डैशबोर्ड देखें", "वेब", "लाइव पोर्टल",
            "ওয়েবসাইট", "ড্যাশবোর্ড", "ম্যাপ", "পোর্টাল", "ওয়েব", "ওয়েবসাইট খুলুন", "লাইভ ড্যাশবোর্ড",
            "वेबसाईट", "डॅशबोर्ड", "नकाशा", "पोर्टल", "थेट डॅशबोर्ड",
            "વેબસાઇટ", "ડેશબોર્ડ", "નકશો", "પોર્ટલ", "લાઈવ ડેશબોર્ડ",
            "వెబ్‌సైట్", "డాష్‌బోర్డ్", "మ్యాప్", "పోర్టల్", "లైవ్ డాష్‌బోర్డ్",
            "வலைத்தளம்", "டாஷ்போர்டு", "வரைபடம்", "வலைப்பக்கம்", "நேரலை டாஷ்போர்டு",
        ],
    ),
    (
        "subscribe",
        ["alert", "notify", "subscribe", "notification", "updates"],
        ["सूचना", "अलर्ट", "सब्सक्राइब", "अपडेट"],
    ),
    (
        "unsubscribe",
        ["stop alerts", "cancel alerts"],
        ["बंद", "रोको", "अनसब्सक्राइब"],
    ),
    (
        "language_switch",
        ["change language", "switch language", "select language", "bhasha badlo"],
        ["भाषा बदलो", "भाषा बदलें", "भाषा बदला", "ભાષા બદલો", "భాష మార్చండి", "மொழி மாற்றவும்", "ভাষা পরিবর্তন"],
    ),
]

_EXTRA_LATIN_PATTERNS: dict[str, list[str]] = {
    "lost_person": [
        r"^\s*lost\s*$",
        rf"\blost\s+(?:(?:my|our|a|the)\s+)?(?:{_PERSON_NOUNS})\b",
        rf"\b(?:{_PERSON_NOUNS})\s+(?:(?:is|was|got)\s+)?lost\b",
    ],
    "crowd_status": [
        r"^\s*ghat\s*$",
        r"\b(?:how\s+is\s+(?:the\s+)?.*ghat|ghat\s+(?:crowd|status|density|safety|level))\b",
    ],
    "unsubscribe": [
        r"^\s*(?:stop|unsubscribe)\s*$",
    ],
    "language_switch": [
        r"^\s*(?:" + "|".join(re.escape(name) for name in _LANGUAGE_NAMES) + r")(?:\s+language)?\s*$",
    ],
}


def _compile_intent_regex(
    latin_keywords: list[str],
    extra_patterns: list[str],
) -> Optional[re.Pattern[str]]:
    parts: list[str] = list(extra_patterns)
    for kw in sorted((k.lower() for k in latin_keywords), key=len, reverse=True):
        tokens = kw.split()
        escaped = r"\s+".join(re.escape(tok) for tok in tokens)
        parts.append(rf"\b{escaped}\b")
    if not parts:
        return None
    return re.compile("|".join(parts))


_COMPILED_RULES: list[tuple[str, Optional[re.Pattern[str]], tuple[str, ...]]] = [
    (
        intent,
        _compile_intent_regex(en_kws, _EXTRA_LATIN_PATTERNS.get(intent, [])),
        tuple(k.lower() for k in hi_kws),
    )
    for intent, en_kws, hi_kws in RULES_ORDERED
]

# Keep the dict form for any legacy callers
RULES: dict[str, tuple[list[str], list[str]]] = {
    intent: (en_kws, hi_kws)
    for intent, en_kws, hi_kws in RULES_ORDERED
}

MENU_TRIGGERS = {
    "hi", "hello", "start", "/start", "help", "/help", "menu", "/menu", "main menu", "namaste", "नमस्ते", "शुरू", "हेलो",
    "নমস্কার", "नमस्कार", "નમસ્તે", "నమస్కారం", "வணக்கம்"
}


def classify_keywords(text: str) -> str:
    """Return intent name via precompiled Latin word-boundary regexes and Indic substrings."""
    lower = text.lower()

    for intent, latin_re, indic_kws in _COMPILED_RULES:
        if latin_re is not None and latin_re.search(lower):
            return intent
        if indic_kws and any(kw in lower for kw in indic_kws):
            return intent

    words = set(lower.split())
    if words & MENU_TRIGGERS:
        return "menu"
    return "menu"


async def classify(text: str, language: str = "en") -> str:
    """
    Classify intent. SOS/keyword rules first; optional Gemini fallback via google-genai.
    Never calls an external LLM for SOS or lost-and-found messages.
    """
    if is_sos(text):
        return "sos"

    # Keyword rules first
    intent = classify_keywords(text)
    if intent != "menu":
        return intent

    # Defense in depth: never send lost-and-found phrasing to an external LLM (Rule 18).
    lower_text = text.lower()
    if any(tok in lower_text for tok in ("lost", "missing", "found", "khoya", "gum", "mila", "खोया", "गुम", "मिला")):
        return "menu"

    # Try Gemini if key is set
    api_key = os.getenv("GEMINI_API_KEY", "")
    if not api_key:
        return intent

    try:
        import asyncio
        from google import genai

        # Strip digits from user text before LLM call (AGENTS.md Rule 18)
        sanitized = re.sub(r"\d+", "", text)
        allowed_str = ", ".join(sorted(INTENTS))
        prompt = (
            f"Classify this pilgrim message into one of these intents: {allowed_str}.\n"
            f"Message: {sanitized!r}\n"
            f"Language hint: {language}\n"
            'Respond ONLY with valid JSON like: {"intent": "crowd_status", "zone_id": null, "language": "en"}'
        )

        def _call_gemini() -> str:
            client = genai.Client(api_key=api_key)
            resp = client.models.generate_content(
                model=GEMINI_MODEL,
                contents=prompt,
            )
            return (resp.text or "").strip()

        raw = await asyncio.wait_for(asyncio.to_thread(_call_gemini), timeout=3.0)
        # Strip markdown fences if present
        if raw.startswith("```"):
            raw = raw.split("```")[1]
            if raw.startswith("json"):
                raw = raw[4:]
        parsed = LLMIntentResponse.model_validate_json(raw)
        if parsed.intent not in INTENTS:
            logger.warning(f"Gemini returned non-allowlisted intent: {parsed.intent!r}")
            return "menu"
        logger.info(f"Gemini intent: {parsed.intent}")
        return parsed.intent

    except Exception as exc:
        logger.warning(f"Gemini fallback triggered: {exc}")
        return "menu"


_DATA_DIR = pathlib.Path(__file__).resolve().parents[3] / "data"
ZONES_GEOJSON_PATH = _DATA_DIR / "zones.geojson"
ZONE_ALIASES_PATH = _DATA_DIR / "zone_aliases.json"

# Each entry: (zone_id, compiled_latin_re_or_None, indic_alias_or_None)
_ZONE_ALIAS_MATCHERS: list[tuple[str, Optional[re.Pattern[str]], Optional[str]]] = []
_VALID_ZONE_IDS: set[str] = set()


def _compile_latin_alias_regex(alias: str) -> re.Pattern[str]:
    tokens = alias.lower().split()
    escaped = r"\s+".join(re.escape(tok) for tok in tokens)
    return re.compile(rf"(?<!\w){escaped}(?!\w)")


def load_zone_aliases(
    aliases_path: pathlib.Path = ZONE_ALIASES_PATH,
    zones_path: pathlib.Path = ZONES_GEOJSON_PATH,
) -> list[tuple[str, Optional[re.Pattern[str]], Optional[str]]]:
    """Load zone aliases and validate that every zone id exists in zones.geojson."""
    global _ZONE_ALIAS_MATCHERS, _VALID_ZONE_IDS

    if not zones_path.exists():
        raise FileNotFoundError(f"Required zones.geojson not found at {zones_path}")
    if not aliases_path.exists():
        raise FileNotFoundError(f"Required zone_aliases.json not found at {aliases_path}")

    zones_raw = json.loads(zones_path.read_text(encoding="utf-8"))
    valid_ids = {
        feature["properties"]["id"]
        for feature in zones_raw.get("features", [])
        if isinstance(feature, dict)
        and isinstance(feature.get("properties"), dict)
        and feature["properties"].get("id")
    }
    if not valid_ids:
        raise ValueError(f"No valid zone IDs found in {zones_path}")

    aliases_raw = json.loads(aliases_path.read_text(encoding="utf-8"))
    if not isinstance(aliases_raw, dict):
        raise ValueError(f"{aliases_path} must map zone IDs to alias lists")

    unknown_ids = sorted(set(aliases_raw) - valid_ids)
    if unknown_ids:
        raise ValueError(
            f"zone_aliases.json contains unknown zone id(s): {', '.join(unknown_ids)}. "
            f"Valid zone ids: {', '.join(sorted(valid_ids))}"
        )

    missing_ids = sorted(valid_ids - set(aliases_raw))
    if missing_ids:
        raise ValueError(
            f"zone_aliases.json is missing aliases for zone id(s): {', '.join(missing_ids)}"
        )

    flat_aliases: list[tuple[str, str]] = []
    for zone_id, aliases in aliases_raw.items():
        if not isinstance(aliases, list) or not aliases:
            raise ValueError(f"Aliases for zone {zone_id!r} must be a non-empty list")
        for alias in aliases:
            if not isinstance(alias, str) or not alias.strip():
                raise ValueError(f"Invalid alias {alias!r} for zone {zone_id!r}")
            flat_aliases.append((alias.strip(), zone_id))

    # Match longer, more specific aliases before shorter ones.
    flat_aliases.sort(key=lambda item: len(item[0]), reverse=True)

    compiled: list[tuple[str, Optional[re.Pattern[str]], Optional[str]]] = []
    seen_pairs: set[tuple[str, str]] = set()
    for alias, zone_id in flat_aliases:
        norm = alias.lower()
        if (zone_id, norm) in seen_pairs:
            continue
        seen_pairs.add((zone_id, norm))
        if norm.isascii():
            compiled.append((zone_id, _compile_latin_alias_regex(norm), None))
        else:
            compiled.append((zone_id, None, norm))

    _ZONE_ALIAS_MATCHERS = compiled
    _VALID_ZONE_IDS = valid_ids
    return compiled


load_zone_aliases()


def find_matching_zone_id(text: str) -> Optional[str]:
    """Find a zone_id mentioned in text using validated zone aliases."""
    lower = text.lower()
    for zone_id, latin_re, indic_alias in _ZONE_ALIAS_MATCHERS:
        if latin_re is not None and latin_re.search(lower):
            return zone_id
        if indic_alias is not None and indic_alias in lower:
            return zone_id
    return None


_GENERIC_LOCATION_WORDS = {
    "the", "a", "an", "this", "that", "these", "those", "each", "every", "any", "all",
    "which", "what", "where", "how", "is", "are", "was", "were", "be", "to", "of",
    "for", "at", "near", "in", "on", "from", "by", "with", "and", "or",
    "ghat", "ghats", "zone", "zones", "area", "areas", "sector", "sectors", "place",
    "crowd", "crowded", "density", "status", "level", "levels", "rush", "safe", "safety",
    "here", "there", "me", "us", "you", "everyone", "everywhere", "now", "today",
    "tonight", "morning", "evening", "night", "moment", "present", "current",
    "nearby", "nearest", "closest", "adjacent", "other", "another", "next", "main",
    "less", "lower", "higher", "least", "most", "safest", "worst", "best", "busy",
    "mela", "kumbh", "haridwar", "snan", "situation", "it", "sim", "simulated",
    "peak", "check", "show", "tell", "find", "suggest", "avoid", "divert", "route",
}
_PREPOSITION_PLACE_RE = re.compile(
    r"\b(?:at|near|in|around|from|to|towards)\s+(?:the\s+)?([a-z0-9][a-z0-9\s-]{1,40})"
)
_POSTPOSITION_PLACE_RE = re.compile(
    r"\b([a-z][a-z0-9\s-]{1,35})\s+(?:pe|par|mein|me|ke\s+paas)\b"
)
_PLACE_SUFFIX_RE = re.compile(
    r"\b([a-z][a-z0-9-]{1,30})\s+"
    r"(?:ghat|ghats|bazaar|bazar|road|marg|nagar|bridge|pul|gate|chowk|temple|mandir|kund|chowki|entry|chauraha)\b"
)
_INDIC_PLACE_SUFFIX_RE = re.compile(
    r"([^\s,?!।]+)\s+(?:घाट|बाजार|बाज़ार|रोड|मार्ग|मंदिर|नगर|पुल|चौक)"
)
_INDIC_GENERIC_MODIFIERS = {
    "किस", "कौन", "इस", "उस", "हर", "सभी", "किसी", "पास", "सबसे", "भीड़", "पर", "में", "के",
}
_HOW_IS_PLACE_RE = re.compile(
    r"\b(?:how\s+is|check|what\s+is)\s+(?:the\s+)?([a-z][a-z0-9\s-]{1,35})"
)


def mentions_unknown_zone(text: str) -> bool:
    """Return True when the user appears to name a place that matches no known zone."""
    if find_matching_zone_id(text) is not None:
        return False
    lower = re.sub(r"[?!.,;:'\"()]+", " ", text.lower())

    for match in _PLACE_SUFFIX_RE.finditer(lower):
        modifier = match.group(1).strip()
        if modifier and modifier not in _GENERIC_LOCATION_WORDS:
            return True

    for match in _INDIC_PLACE_SUFFIX_RE.finditer(lower):
        modifier = match.group(1).strip()
        if modifier and modifier not in _INDIC_GENERIC_MODIFIERS:
            return True

    for pattern in (_PREPOSITION_PLACE_RE, _POSTPOSITION_PLACE_RE, _HOW_IS_PLACE_RE):
        for match in pattern.finditer(lower):
            words = [w for w in match.group(1).split() if w not in _GENERIC_LOCATION_WORDS]
            if words:
                return True

    return False
