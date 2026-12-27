"""Arabic/English text normalization for search.

Original text is always kept separately; normalization only produces an
additional search representation so exact matching (error codes, numbers,
technical terms) is never destroyed.
"""
import re
import unicodedata

_DIACRITICS = re.compile(r"[ً-ٰٟۖ-ۭ]")
_TATWEEL = "ـ"
_ARABIC_INDIC = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")
_ALEF = str.maketrans({"أ": "ا", "إ": "ا", "آ": "ا", "ٱ": "ا"})
# Careful, search-only folding: ya/alef-maqsura and ta-marbuta/ha are folded
# in the normalized copy only. The original text remains untouched, and exact
# phrase/code matching runs against the original representation too.
_FOLD = str.maketrans({"ى": "ي", "ة": "ه", "ؤ": "و", "ئ": "ي"})
_TOKEN = re.compile(r"[0-9A-Za-z_À-ɏ؀-ۿ]+(?:[-.][0-9A-Za-z_]+)*")


def normalize(text: str) -> str:
    if not text:
        return ""
    t = unicodedata.normalize("NFKC", text)
    t = t.translate(_ARABIC_INDIC)
    t = _DIACRITICS.sub("", t)
    t = t.replace(_TATWEEL, "")
    t = t.translate(_ALEF).translate(_FOLD)
    t = t.lower()
    t = re.sub(r"\s+", " ", t).strip()
    return t


def tokenize(text: str) -> list:
    return _TOKEN.findall(normalize(text))


def exact_tokens(text: str) -> list:
    """Tokens from the original text (case-folded only), for codes/numbers."""
    return _TOKEN.findall((text or "").lower())
