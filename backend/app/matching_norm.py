"""
Normalization helpers for multilingual lost-and-found descriptors (EN / Hinglish / Hindi).
"""
from __future__ import annotations

import re
from typing import Optional

_SEP_RE = re.compile(r"[\s_-]+")
_PUNCT_RE = re.compile(r"[^\w\s\u0900-\u0DFF]+")

COLOR_GROUPS: dict[str, set[str]] = {
    "red": {
        "red", "maroon", "crimson", "scarlet", "burgundy", "vermilion",
        "ruby", "wine", "cherry", "dark red", "brick red",
        "lal", "laal", "sindoori", "रक्त", "लाल", "गहरा लाल", "मेरून", "सिंदूरी",
        "লাল", "तांबडा", "લાલ", "ఎరుపు", "சிவப்பு",
    },
    "orange": {
        "orange", "saffron", "bhagwa", "gerua", "kesari", "kesaria", "kesariya",
        "narangi", "santri", "amber", "tangerine", "ochre",
        "भगवा", "केसरिया", "नारंगी", "संतरी", "गेरुआ",
    },
    "yellow": {
        "yellow", "mustard", "haldi", "gold", "golden", "lemon", "peela", "pila",
        "पीला", "हल्दी", "सुनहरा",
    },
    "blue": {
        "blue", "navy", "navy blue", "sky blue", "royal blue", "indigo",
        "cobalt", "teal", "cyan", "neela", "nila",
        "नीला", "गहरा नीला", "आसमानी",
    },
    "green": {
        "green", "olive", "emerald", "mint", "lime", "parrot green", "dark green",
        "hara", "हरा", "मेहंदी",
    },
    "white": {
        "white", "off white", "off-white", "cream", "ivory", "beige",
        "safed", "सफेद", "सफ़ेद", "क्रीम",
    },
    "black": {
        "black", "charcoal", "jet black", "kala", "kaala", "काला",
    },
    "grey": {
        "grey", "gray", "silver", "ash", "slate", "slaty", "सलेटी",
    },
    "brown": {
        "brown", "khaki", "tan", "chocolate", "coffee", "bhura", "भूरा", "खाकी",
    },
    "pink": {
        "pink", "rose", "magenta", "fuchsia", "peach", "rani pink", "gulabi",
        "गुलाबी", "रानी",
    },
    "purple": {
        "purple", "violet", "lavender", "mauve", "plum", "jamuni", "baingani",
        "बैंगनी", "जामुनी",
    },
}

GARMENT_GROUPS: dict[str, set[str]] = {
    "kurta": {
        "kurta", "kurti", "kurtha", "kurta-pajama", "kurta pajama",
        "kurta-pyjama", "kurta pyjama", "kameez", "pathani",
        "कुर्ता", "कुर्ती", "कुर्ता पजामा", "कुर्ता पायजामा", "कुर्ता-पायजामा",
    },
    "saree": {
        "saree", "sari", "saari", "साड़ी", "साडी",
    },
    "dhoti": {
        "dhoti", "dhoti-kurta", "dhoti kurta", "lungi", "mundu",
        "धोती", "धोती कुर्ता", "लुंगी",
    },
    "salwar_suit": {
        "salwar", "shalwar", "salwar suit", "salwar kameez", "churidar", "suit",
        "सलवार", "सूट", "सलवार सूट", "चूड़ीदार",
    },
    "shirt": {
        "shirt", "t-shirt", "tshirt", "t shirt", "tee", "polo", "top", "blouse",
        "शर्ट", "टी-शर्ट", "टीशर्ट", "टी शर्ट", "कमीज", "ब्लाउज",
    },
    "trousers": {
        "pant", "pants", "trouser", "trousers", "jeans", "pajama", "pyjama",
        "lower", "trackpant", "track pant", "chinos",
        "पैंट", "जींस", "पायजामा", "पजामा",
    },
    "jacket": {
        "jacket", "coat", "sweater", "hoodie", "sweatshirt", "shawl", "cardigan",
        "pullover", "blazer", "जैकेट", "स्वेटर", "शॉल", "हुडी",
    },
    "lehenga": {
        "lehenga", "lehnga", "ghagra", "skirt", "लहंगा", "घाघरा",
    },
    "frock": {
        "frock", "dress", "gown", "फ्रॉक", "ड्रेस",
    },
    "shorts": {
        "shorts", "half pant", "nikkar", "knicker", "निक्कर", "शॉर्ट्स",
    },
}

_COLOR_SYNONYMS: dict[str, str] = {
    _SEP_RE.sub(" ", alias.lower().strip()): canonical
    for canonical, aliases in COLOR_GROUPS.items()
    for alias in aliases
}

_GARMENT_SYNONYMS: dict[str, str] = {
    _SEP_RE.sub(" ", alias.lower().strip()): canonical
    for canonical, aliases in GARMENT_GROUPS.items()
    for alias in aliases
}

_GENDER_SYNONYMS: dict[str, str] = {
    "male": "male",
    "m": "male",
    "man": "male",
    "boy": "male",
    "पुरुष": "male",
    "लड़का": "male",
    "female": "female",
    "f": "female",
    "woman": "female",
    "girl": "female",
    "महिला": "female",
    "लड़की": "female",
    "other": "other",
    "unknown": "unknown",
}

_MARKS_STOPWORDS = frozenset({"on", "the", "a", "an", "in", "near", "with", "of", "at", "side"})


def clean_text(value: Optional[str]) -> str:
    """Lower-case, strip, and normalize whitespace/hyphen separators."""
    if not value:
        return ""
    return _SEP_RE.sub(" ", value.lower().strip())


def _lookup_synonym(cleaned: str, table: dict[str, str]) -> str:
    if not cleaned:
        return ""
    if cleaned in table:
        return table[cleaned]
    for token in cleaned.split():
        if token in table:
            return table[token]
    return cleaned


def normalize_color(color: Optional[str]) -> str:
    """Normalize a clothing color to its canonical synonym group."""
    return _lookup_synonym(clean_text(color), _COLOR_SYNONYMS)


def normalize_garment(garment: Optional[str]) -> str:
    """Normalize a garment descriptor to its canonical synonym group."""
    return _lookup_synonym(clean_text(garment), _GARMENT_SYNONYMS)


def normalize_gender(gender: Optional[str]) -> str:
    """Normalize gender to male, female, other, or unknown."""
    cleaned = clean_text(gender)
    if not cleaned:
        return "unknown"
    return _GENDER_SYNONYMS.get(cleaned, cleaned)


def normalize_height_band(height_band: Optional[str]) -> str:
    """Lower-case and strip height band identifiers."""
    return clean_text(height_band).replace(" ", "_")


def normalize_marks_tokens(marks: Optional[str]) -> set[str]:
    """Tokenize distinguishing marks into lowercase content tokens."""
    if not marks:
        return set()
    stripped = _PUNCT_RE.sub(" ", marks.lower().strip())
    return {tok for tok in stripped.split() if tok and tok not in _MARKS_STOPWORDS}
