"""
LOMINII Tokenizer
===================

Multilingual lexical tokenizer and deterministic identity foundation.

The tokenizer is responsible for:

- language normalization
- multilingual character/alphabet handling
- multilingual keyboard/input metadata
- Unicode-safe tokenization
- lexical normalization
- character decomposition
- 0-based alphabet indexing
- ordered lexical UID generation
- lexical UID serialization
- lexical UID S calculation
- L / S / SC generation
- 46 × 26 word-grid placement inputs
- letter-grid indexing
- symbol recognition
- lightweight stem metadata
- lexical similarity signals
- compatibility helpers used by existing LOMINII modules

The tokenizer does NOT own:

- GSP crawler traversal
- GSP K traversal
- GSP forward/backward jumps
- XOR sharding
- quorum routing
- MemoryGrid storage
- full-text placement
- full-text UID chaining
- ranking policy
- WordChain
- WordUnderstanding
- POS analysis
- linguistic analysis
- semantic analysis
- dictionary enrichment
- prompt management
- AI response generation

IMPORTANT IDENTITY RULE
-----------------------

Alphabet indexes are ZERO-BASED.

English:

    A = 0
    B = 1
    ...
    Z = 25

Example:

    ZED -> [25, 4, 3]
    ZEE -> [25, 4, 4]

The ordered UID sequence is preserved.

Serialized UID:

    ZED -> "2543"
    ZEE -> "2544"

S is NOT the digit sum of the serialized UID.

Instead:

    S = sum(uid_sequence)

Therefore:

    ZED -> 25 + 4 + 3 = 32
    ZEE -> 25 + 4 + 4 = 33

WORD GRID
---------

The word grid remains:

    46 columns × 26 rows

Word placement uses:

    row = ((L + S - 1) % 26) + 1

where:

    L = normalized lexical token length
    S = sum(uid_sequence)

SC is:

    SC = first-letter alphabet index

SC is NOT a random value and is NOT derived from word-row math.

FULL TEXT
---------

The tokenizer preserves each word's ordered UID sequence.

The full-text placement layer may then use those UID sequences for
column-index chaining and calculate the total/full-text UID and S.

The tokenizer does not perform full-text placement.

GSP START ROW
-------------

Lexical UID identity is separate from the GSP keyboard-placement
authority.

When a GSP start row is requested, this module delegates to keyboard.py
when available.

The tokenizer does not apply crawler K/D traversal.
"""

from __future__ import annotations

# LOMINII-P2-HOIST-SYMBOLS — once at module level
try:
    match_code_symbol, CODE_SYMBOL_TO_COLUMN  # LOMINII-P2-HOIST-SYMBOLS (module)
except Exception:
    try:
        from lominii_platform.code_symbol_registry import match_code_symbol, CODE_SYMBOL_TO_COLUMN
    except Exception:
        def match_code_symbol(*a, **k):
            return None
        CODE_SYMBOL_TO_COLUMN = {}


import re
import unicodedata
from typing import Any, Iterable


# ---------------------------------------------------------------------
# Optional GSP keyboard companion
# ---------------------------------------------------------------------

try:
    import keyboard  # type: ignore
except ImportError:
    keyboard = None


# =====================================================================
# MULTILINGUAL KEY LINES
# =====================================================================

EN_KEY_LINE = "QWERTYUIOPASDFGHJKLZXCVBNM"
FR_KEY_LINE = "AZERTYUIOPQSDFGHJKLMWXCVBN"
DE_KEY_LINE = "QWERTZUIOPASDFGHJKLYXCVBNM"

AR_KEY_LINE = "ضصثقفغعهخحجدشسيبلاتنمكطئءؤرلاىةوزظ"
HE_KEY_LINE = "קראטוןםפשדגכעיחלךףזסבהנמצתץ"
EL_KEY_LINE = ";ςερτυθιοπασδφγηξκλζχψωβνμ"
RU_KEY_LINE = "йцукенгшщзхъфывапролджэячсмитьбю"
UK_KEY_LINE = "йцукенгшщзхїфівапролдэжячсмитьбю"

HI_KEY_LINE = "कखगघङचछजझञटठडढणतथदधनपफबभमयरलवशषसह"
BN_KEY_LINE = "কখগঘঙচছজঝঞটঠডঢণতথদধনপফবভমযরলশষসহ"

JA_HIRAGANA_KEY_LINE = (
    "あいうえお"
    "かきくけこ"
    "さしすせそ"
    "たちつてと"
    "なにぬねの"
    "はひふへほ"
    "まみむめも"
    "やゆよ"
    "らりるれろ"
    "わをん"
)

KO_HANGUL_KEY_LINE = (
    "ㅂㅈㄷㄱㅅㅛㅕㅑㅐㅔ"
    "ㅁㄴㅇㄹㅎㅗㅓㅏㅣ"
    "ㅋㅌㅊㅍㅠㅜㅡ"
)

ZH_PINYIN_KEY_LINE = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"

TR_KEY_LINE = "QWERTYUIOPĞÜASDFGHJKLŞİZXCVBNMÖÇ"
ES_KEY_LINE = "QWERTYUIOPASDFGHJKLÑZXCVBNM"
IT_KEY_LINE = "QWERTYUIOPÈASDFGHJKLÒÀZXCVBNM"
PT_KEY_LINE = "QWERTYUIOP´ASDFGHJKLÇ~ZXCVBNM"
NL_KEY_LINE = "QWERTYUIOPASDFGHJKLZXCVBNM"
PL_KEY_LINE = "QWERTYUIOPĄASDFGHJKLŚZXCVBNMĘ"
CS_KEY_LINE = "QWERTZUIOPÚASDFGHJKLÝZXCVBNM"
SV_KEY_LINE = "QWERTYUIOPÅASDFGHJKLÖZXCVBNM"
NO_KEY_LINE = "QWERTYUIOPÅASDFGHJKLØZXCVBNM"
DA_KEY_LINE = "QWERTYUIOPÅASDFGHJKLÆZXCVBNM"
FI_KEY_LINE = "QWERTYUIOPÅASDFGHJKLÖZXCVBNM"
VI_KEY_LINE = "QWERTYUIOPASDFGHJKLZXCVBNMĐ"

TH_KEY_LINE = (
    "กขคฆงจฉชซฌญฎฏฐฑฒณดตถทธน"
    "บปผฝพฟภมยรฤลฦวศษสหฬอฮ"
)


KEY_LINES: dict[str, str] = {
    "en": EN_KEY_LINE,
    "fr": FR_KEY_LINE,
    "de": DE_KEY_LINE,
    "ar": AR_KEY_LINE,
    "he": HE_KEY_LINE,
    "el": EL_KEY_LINE,
    "ru": RU_KEY_LINE,
    "uk": UK_KEY_LINE,
    "hi": HI_KEY_LINE,
    "bn": BN_KEY_LINE,
    "ja": JA_HIRAGANA_KEY_LINE,
    "ko": KO_HANGUL_KEY_LINE,
    "zh": ZH_PINYIN_KEY_LINE,
    "tr": TR_KEY_LINE,
    "es": ES_KEY_LINE,
    "it": IT_KEY_LINE,
    "pt": PT_KEY_LINE,
    "nl": NL_KEY_LINE,
    "pl": PL_KEY_LINE,
    "cs": CS_KEY_LINE,
    "sv": SV_KEY_LINE,
    "no": NO_KEY_LINE,
    "da": DA_KEY_LINE,
    "fi": FI_KEY_LINE,
    "vi": VI_KEY_LINE,
    "th": TH_KEY_LINE,
}


# =====================================================================
# LANGUAGE ALPHABETS
# =====================================================================

ALPHABETS: dict[str, str] = {
    "en": "abcdefghijklmnopqrstuvwxyz",

    "fr": "abcdefghijklmnopqrstuvwxyzàâäæçéèêëïîôœùûüÿ",
    "de": "abcdefghijklmnopqrstuvwxyzäöüß",
    "es": "abcdefghijklmnopqrstuvwxyzáéíóúüñ",
    "pt": "abcdefghijklmnopqrstuvwxyzáàâãéêíóôõúç",

    "ar": "ابتثجحخدذرزسشصضطظعغفقكلمنهويءآأؤإئىة",

    "zh": "abcdefghijklmnopqrstuvwxyz",

    "hi": (
        "अआइईउऊऋएऐओऔ"
        "कखगघङचछजझञटठडढण"
        "तथदधनपफबभम"
        "यरलवशषसह"
        "क्षज्ञ"
    ),

    "yo": "abcdefghijklmnopqrstuvwxyzáàéèẹíìóòọúùṣń",
    "ha": "abcdefghijklmnopqrstuvwxyzɓɗƙƴ",
    "ig": "abcdefghijklmnopqrstuvwxyzịñọụ",
    "sw": "abcdefghijklmnopqrstuvwxyz",

    "tr": "abcçdefgğhıijklmnoöprsştuüvyz",
    "id": "abcdefghijklmnopqrstuvwxyz",
    "it": "abcdefghijklmnopqrstuvwxyzàèéìíîòóùú",

    "he": "אבגדהוזחטיכלמנסעפצקרשתךםןףץ",
    "el": "αβγδεζηθικλμνξοπρστυφχψω",

    "ru": "абвгдеёжзийклмнопрстуфхцчшщъыьэюя",
    "uk": "абвгдеєжзиіїйклмнопрстуфхцчшщьюя",

    "bn": (
        "অআইঈউঊঋএঐওঔ"
        "কখগঘঙচছজঝঞ"
        "টঠডঢণতথদধন"
        "পফবভমযরলশষসহ"
    ),

    "ja": (
        "あいうえお"
        "かきくけこ"
        "さしすせそ"
        "たちつてと"
        "なにぬねの"
        "はひふへほ"
        "まみむめも"
        "やゆよ"
        "らりるれろ"
        "わをん"
    ),

    "ko": (
        "ㅂㅈㄷㄱㅅㅛㅕㅑㅐㅔ"
        "ㅁㄴㅇㄹㅎㅗㅓㅏㅣ"
        "ㅋㅌㅊㅍㅠㅜㅡ"
    ),

    "th": (
        "กขฃคฅฆงจฉชซฌญฎฏฐฑฒณดตถทธน"
        "บปผฝพฟภมยรลวศษสหฬอฮ"
    ),

    "vi": "abcdefghijklmnopqrstuvwxyzăâđêôơư",

    "nl": "abcdefghijklmnopqrstuvwxyz",
    "pl": "aąbcćdeęfghijklłmnńoóprsśtuwyzźż",
    "cs": "aábcčdďeéfghiíjklmnoópqrřsštťuúůvwxyýzž",
    "sv": "abcdefghijklmnopqrstuvwxyzåäö",
    "no": "abcdefghijklmnopqrstuvwxyzæøå",
    "da": "abcdefghijklmnopqrstuvwxyzæøå",
    "fi": "abcdefghijklmnopqrstuvwxyzåäö",
}

ALPHABETS["default"] = ALPHABETS["en"]

# =====================================================================
# DIGIT SPECIAL IDENTIFIERS (roman-style markers — avoid serialize collapse)
# =====================================================================
# Raw digit indexes 0-9 in uid_sequence collapse under serialize_uid
# (e.g. [4,2] == "42"). Each digit expands to letter indexes of a marker.

DIGIT_MARKERS: dict[str, str] = {
    "0": "000",
    "1": "001",
    "2": "002",
    "3": "003",
    "4": "004",
    "5": "005",
    "6": "006",
    "7": "007",
    "8": "008",
    "9": "009",
}


KEY_LINES["default"] = KEY_LINES["en"]


# =====================================================================
# LANGUAGE ALIASES
# =====================================================================

LANG_ALIASES: dict[str, str] = {
    "eng": "en",
    "fra": "fr",
    "fre": "fr",
    "deu": "de",
    "ger": "de",
    "spa": "es",
    "por": "pt",
    "ara": "ar",
    "zho": "zh",
    "cmn": "zh",
    "mandarin": "zh",
    "hin": "hi",
    "yor": "yo",
    "hau": "ha",
    "ibo": "ig",
    "swa": "sw",
    "tur": "tr",
    "ind": "id",
    "msa": "id",
    "ms": "id",
    "ita": "it",
    "heb": "he",
    "ell": "el",
    "gre": "el",
    "rus": "ru",
    "ukr": "uk",
    "ben": "bn",
    "jpn": "ja",
    "kor": "ko",
    "tha": "th",
    "vie": "vi",
    "nld": "nl",
    "dut": "nl",
    "pol": "pl",
    "ces": "cs",
    "cze": "cs",
    "swe": "sv",
    "nor": "no",
    "dan": "da",
    "fin": "fi",
    "pcm": "en",
}


# =====================================================================
# GRID CONSTANTS
# =====================================================================

# Letter grid is one row.
LETTER_GRID_R = 1

# Word placement is always reduced against 26 rows.
WORD_GRID_R = 26

# LOMINII-WORD-GRID-COLS-FACE: cols from face; rows stay 26
WORD_GRID_COLUMNS = 46
WORD_GRID_ROWS = 26


# These remain metadata only.
FORWARD_D = 5
BACKWARD_D = 1


# =====================================================================
# STEM METADATA
# =====================================================================

PREFIXES = (
    "un",
    "re",
    "pre",
    "mis",
    "dis",
    "over",
    "under",
    "out",
)

SUFFIXES = (
    "tions",
    "tion",
    "ings",
    "ing",
    "edly",
    "ed",
    "es",
    "s",
    "ly",
    "ness",
    "ment",
    "able",
    "ible",
    "ers",
    "er",
    "ors",
    "or",
)


# =====================================================================
# CHARACTER FOLDING
# =====================================================================

_FOLD = str.maketrans(
    {
        "à": "a",
        "á": "a",
        "â": "a",
        "ä": "a",
        "ã": "a",
        "å": "a",
        "æ": "ae",
        "ç": "c",

        "è": "e",
        "é": "e",
        "ê": "e",
        "ë": "e",

        "ì": "i",
        "í": "i",
        "î": "i",
        "ï": "i",
        "ı": "i",

        "ò": "o",
        "ó": "o",
        "ô": "o",
        "ö": "o",
        "õ": "o",
        "œ": "oe",

        "ù": "u",
        "ú": "u",
        "û": "u",
        "ü": "u",

        "ÿ": "y",
        "ñ": "n",

        "ş": "s",
        "ṣ": "s",
        "ğ": "g",
        "ß": "ss",

        "ẹ": "e",
        "ọ": "o",
        "ị": "i",
        "ụ": "u",
        "ń": "n",

        "ɓ": "b",
        "ɗ": "d",
        "ƙ": "k",
        "ƴ": "y",

        "đ": "d",
        "ơ": "o",
        "ư": "u",
        "ă": "a",
    }
)


# =====================================================================
# GLOBAL SYMBOL BOARD
# =====================================================================

GLOBAL_SYMBOLS_BOARD: dict[str, tuple[str, ...]] = {
    "punctuation": (
        ".",
        ",",
        ";",
        ":",
        "!",
        "?",
        "¿",
        "¡",
        "'",
        '"',
        "`",
        "´",
        "’",
        "‘",
        "“",
        "”",
        "…",
        "-",
        "–",
        "—",
        "_",
    ),

    "mathematical": (
        "+",
        "-",
        "*",
        "/",
        "%",
        "=",
        "<",
        ">",
        "≤",
        "≥",
        "≠",
        "≈",
        "≡",
        "×",
        "÷",
        "±",
        "√",
        "∞",
        "^",
        "|",
    ),

    "programming": (
        "#",
        "@",
        "$",
        "&",
        "~",
        "^",
        "*",
        "/",
        "\\",
        "%",
        "!",
        "?",
        ":",
        ";",
        ".",
        ",",
        "(",
        ")",
        "[",
        "]",
        "{",
        "}",
        "<",
        ">",
        "=",
        "_",
        "`",
    ),

    "structure": (
        "(",
        ")",
        "[",
        "]",
        "{",
        "}",
        "<",
        ">",
        "/",
        "\\",
        "|",
        ":",
        ";",
        ",",
        ".",
    ),

    "currency": (
        "$",
        "€",
        "£",
        "₦",
        "¥",
        "₹",
        "₽",
        "₩",
        "₺",
        "₴",
        "₫",
        "₵",
        "₡",
        "₱",
    ),

    "logic": (
        "&",
        "|",
        "!",
        "¬",
        "∧",
        "∨",
        "→",
        "←",
        "↔",
        "⊕",
        "⊤",
        "⊥",
    ),

    "comparison": (
        "=",
        "==",
        "===",
        "!=",
        "!==",
        "<",
        ">",
        "<=",
        ">=",
        "≤",
        "≥",
    ),

    "arrows": (
        "→",
        "←",
        "↑",
        "↓",
        "↔",
        "↕",
        "⇒",
        "⇐",
        "⇔",
        "↗",
        "↘",
        "↙",
        "↖",
    ),

    "operators": (
        "+",
        "-",
        "*",
        "/",
        "%",
        "**",
        "//",
        "++",
        "--",
        "+=",
        "-=",
        "*=",
        "/=",
    ),

    "markup": (
        "#",
        "##",
        "###",
        "*",
        "**",
        "_",
        "__",
        "`",
        "```",
        ">",
        "-",
        "+",
    ),

    "social": (
        "@",
        "#",
        "&",
    ),

    "special": (
        "©",
        "®",
        "™",
        "§",
        "¶",
        "°",
        "•",
        "·",
        "†",
        "‡",
    ),
}


def _build_symbol_index() -> dict[str, list[str]]:
    index: dict[str, list[str]] = {}

    for category, symbols in GLOBAL_SYMBOLS_BOARD.items():
        for symbol in symbols:
            index.setdefault(symbol, [])

            if category not in index[symbol]:
                index[symbol].append(category)

    return index


GLOBAL_SYMBOL_INDEX = _build_symbol_index()


def recognize_global_symbols(text: str) -> list[dict[str, Any]]:
    """
    Return recognized symbols without altering the original text.
    """

    if not text:
        return []

    found: list[dict[str, Any]] = []

    # Longest symbols first so === is recognized before =.
    symbols = sorted(
        GLOBAL_SYMBOL_INDEX.items(),
        key=lambda item: len(item[0]),
        reverse=True,
    )

    for symbol, categories in symbols:
        if symbol in text:
            found.append(
                {
                    "symbol": symbol,
                    "categories": list(categories),
                }
            )

    return found


def global_symbols_board() -> dict[str, tuple[str, ...]]:
    return {
        category: tuple(symbols)
        for category, symbols in GLOBAL_SYMBOLS_BOARD.items()
    }


# =====================================================================
# LANGUAGE NORMALIZATION
# =====================================================================

def normalize_lang(lang: str | None) -> str:
    """
    Normalize a language code.

    Unknown language codes are preserved as lower-case codes rather
    than forcing the text itself into English.
    """

    if not lang:
        return "en"

    code = (
        str(lang)
        .strip()
        .lower()
        .replace("_", "-")
    )

    code = code.split("-")[0]

    return LANG_ALIASES.get(code, code)



def detect_lang(text: str | None, fallback: str = "en") -> str:
    """
    Detect language for GSP placement / tokenization.

    Order:
      1) Script heuristics (Arabic, Cyrillic, CJK, Hangul, Hebrew, Thai, Devanagari, Bengali, Kana)
      2) langdetect when available and text is long enough
      3) fallback (default en)

    Result is always passed through normalize_lang / LANG_ALIASES.
    """
    s = (text or "").strip()
    if not s:
        return normalize_lang(fallback)

    # Script-first (short names / labels often too short for langdetect)
    for ch in s:
        o = ord(ch)
        if 0x0600 <= o <= 0x06FF or 0x0750 <= o <= 0x077F:
            return normalize_lang("ar")
        if 0x0400 <= o <= 0x04FF:
            return normalize_lang("ru")
        if 0x4E00 <= o <= 0x9FFF:
            return normalize_lang("zh")
        if 0x3040 <= o <= 0x30FF:
            return normalize_lang("ja")
        if 0xAC00 <= o <= 0xD7AF:
            return normalize_lang("ko")
        if 0x0590 <= o <= 0x05FF:
            return normalize_lang("he")
        if 0x0E00 <= o <= 0x0E7F:
            return normalize_lang("th")
        if 0x0900 <= o <= 0x097F:
            return normalize_lang("hi")
        if 0x0980 <= o <= 0x09FF:
            return normalize_lang("bn")
        if 0x0370 <= o <= 0x03FF:
            return normalize_lang("el")

    # Latin extended hints (Yoruba / French diacritics common in Lominii)
    low = s.lower()
    if any(ch in low for ch in "ẹọṣń"):
        return normalize_lang("yo")
    if any(ch in low for ch in "àâäæçéèêëïîôœùûüÿ") and len(s) >= 3:
        # Prefer fr when French-heavy diacritics dominate
        fr_marks = sum(1 for ch in low if ch in "àâäæçéèêëïîôœùûüÿ")
        if fr_marks >= 1:
            return normalize_lang("fr")

    try:
        from langdetect import detect as _ld_detect
        from langdetect.lang_detect_exception import LangDetectException
        sample = s if len(s) >= 12 else (s + " " + s)  # pad short labels slightly
        code = _ld_detect(sample)
        return normalize_lang(code)
    except Exception:
        pass

    return normalize_lang(fallback)


def alphabet_for(lang: str | None) -> str:
    """
    Return the known alphabet for a language.

    Unknown languages receive the generic Unicode alphabet sentinel.
    Their actual characters are indexed deterministically through the
    fallback alphabet builder.
    """

    code = normalize_lang(lang)

    if code in ALPHABETS:
        return ALPHABETS[code]

    return ALPHABETS["default"]


def key_line_for(lang: str | None) -> str:
    code = normalize_lang(lang)
    return KEY_LINES.get(code, KEY_LINES["default"])


def _unicode_alphabet_for_text(text: str) -> str:
    """
    Build a deterministic alphabet for an unsupported script/language.

    This is intentionally based on Unicode code-point ordering rather
    than an arbitrary encounter order.

    Known language alphabets always take precedence.
    """

    chars: set[str] = set()

    for ch in text:
        if ch.isalpha():
            chars.add(ch.lower())

    return "".join(sorted(chars, key=lambda c: ord(c)))


def grid_dims(lang: str | None) -> dict[str, Any]:
    """
    Report tokenizer/grid dimensions.

    Letter-grid dimensions follow the active language alphabet.

    Word placement itself remains fixed at:

        46 × 26
    """

    code = normalize_lang(lang)
    alpha = alphabet_for(code)

    return {
        "A": len(alpha),
        "letter": f"{len(alpha)}x1",
        "word": f"{WORD_GRID_COLUMNS}x{WORD_GRID_ROWS}",
        "letter_R": LETTER_GRID_R,
        "word_R": WORD_GRID_R,
        "word_columns": WORD_GRID_COLUMNS,
        "word_rows": WORD_GRID_ROWS,
        "lang": code,
    }


# =====================================================================
# NORMALIZATION
# =====================================================================

def normalize_text(text: str | None) -> str:
    """
    Unicode-safe general text normalization.

    Keeps letters, numbers, whitespace and symbols.
    """

    if text is None:
        return ""

    text = unicodedata.normalize("NFKC", str(text))

    # Normalize whitespace without destroying non-Latin scripts.
    text = re.sub(r"\s+", " ", text)

    return text.strip()


def normalize_lexical_token(
    token: str | None,
    lang: str | None = "en",
) -> str:
    """
    Normalize a lexical token while preserving its script.

    IMPORTANT:
    - punctuation around a word is not part of lexical identity
    - Unicode letters/numbers are retained
    - the lexical UID is based on this full normalized token
    - stemming does NOT alter UID identity
    """

    if token is None:
        return ""

    text = unicodedata.normalize("NFKC", str(token)).strip().lower()

    if not text:
        return ""

    # Keep every Unicode letter/number.
    chars = []

    for ch in text:
        if ch.isalnum():
            chars.append(ch)

    return "".join(chars)


# =====================================================================
# STEM METADATA
# =====================================================================

def stem_token(token: str, lang: str = "en") -> str:
    """
    Lightweight stem metadata.

    The stem is NOT used to generate lexical UID.

    This function remains intentionally conservative for non-Latin
    languages.
    """

    code = normalize_lang(lang)
    w = normalize_lexical_token(token, code)

    if not w:
        return ""

    if code in {
        "ar",
        "hi",
        "bn",
        "ja",
        "ko",
        "th",
        "he",
        "el",
        "ru",
        "uk",
    }:
        return w

    if len(w) < 4:
        return w

    for pref in sorted(PREFIXES, key=len, reverse=True):
        if w.startswith(pref) and len(w) - len(pref) >= 3:
            w = w[len(pref):]
            break

    for suffix in sorted(SUFFIXES, key=len, reverse=True):
        if w.endswith(suffix) and len(w) - len(suffix) >= 3:
            w = w[: -len(suffix)]
            break

    return w or normalize_lexical_token(token, code)


# =====================================================================
# ALPHABET INDEXING
# =====================================================================

def alphabet_index(
    ch: str,
    lang: str = "en",
    text_context: str | None = None,
) -> int | None:
    """
    Return the deterministic ZERO-BASED alphabet index.

    For known languages:
        use the configured language alphabet.

    For unknown languages/scripts:
        construct a deterministic Unicode alphabet from the supplied
        text context.

    English example:

        A -> 0
        Z -> 25
    """

    if not ch:
        return None

    code = normalize_lang(lang)
    ch = str(ch)[0].lower()

    alpha = ALPHABETS.get(code)

    if alpha is not None:
        if ch in alpha:
            return alpha.index(ch)

        # Accent/code-mix bridge.
        folded = ch.translate(_FOLD)

        if folded in alpha:
            return alpha.index(folded)

        # Latin bridge to English.
        if folded in ALPHABETS["en"]:
            return ALPHABETS["en"].index(folded)

        if len(folded) > 1 and folded[0] in ALPHABETS["en"]:
            return ALPHABETS["en"].index(folded[0])

        return None

    # Unknown language/script.
    context = text_context or ch
    dynamic_alpha = _unicode_alphabet_for_text(context)

    if ch in dynamic_alpha:
        return dynamic_alpha.index(ch)

    return None


def raw_letter_index(
    ch: str,
    lang: str = "en",
    text_context: str | None = None,
) -> int | None:
    """
    Alias for the unreduced zero-based alphabet index.
    """

    return alphabet_index(ch, lang, text_context)


def letter_index(
    ch: str,
    lang: str = "en",
    text_context: str | None = None,
) -> int | None:
    """
    Letter-grid column.

    Letter grid is A × 1.

    Row is always 0.

    No K.
    No GSP traversal.
    """

    return alphabet_index(ch, lang, text_context)


def letter_cell(
    ch: str,
    lang: str = "en",
    text_context: str | None = None,
) -> dict[str, int] | None:
    col = letter_index(ch, lang, text_context)

    if col is None:
        return None

    return {
        "col": col,
        "row": 0,
        "R": LETTER_GRID_R,
    }


def letter_cells(
    token: str,
    lang: str = "en",
) -> list[int]:
    """
    Return the ordered character-index path.

    This is NOT the lexical UID helper; it is retained as a
    compatibility/letter-grid signal.
    """

    token = str(token or "")
    cells: list[int] = []

    for ch in token:
        index = letter_index(
            ch,
            lang,
            text_context=token,
        )

        if index is not None:
            cells.append(index)

    return cells


def first_letter_index(
    word: str,
    lang: str = "en",
) -> int:
    """
    SC — first-letter alphabet index.

    SC is constant for the token.

    It is not:
        - random
        - modulo 26
        - modulo word-row
        - derived from L + S
    """

    if not word:
        return 0

    normalized = normalize_lexical_token(word, lang)

    if not normalized:
        return 0

    index = alphabet_index(
        normalized[0],
        lang,
        text_context=normalized,
    )

    return 0 if index is None else index


# =====================================================================
# LEXICAL UID
# =====================================================================

def uid_sequence(
    token: str,
    lang: str = "en",
) -> list[int]:
    """
    Ordered identity sequence for train + content place.

    Letters  -> zero-based alphabet indexes (A/a -> 0 kept).
    Digits   -> DIGIT_MARKERS expanded (never stripped).
    Other alnum kept via alphabet_index when in alphabet.

    Code symbols (# / . ( ) etc.) are NOT stripped at this layer when
    present in the raw token: use uid_sequence_with_code() so registry
    markers are interleaved. Plain uid_sequence still walks the raw
    string for digits+letters without alnum-only wiping of the scan.
    """

    raw = str(token or "")
    if not raw:
        return []

    code = normalize_lang(lang)
    sequence: list[int] = []

    # Walk RAW characters so digits are not lost before marker expand.
    # Letters use alphabet_index; digits expand DIGIT_MARKERS.
    for ch in raw:
        if ch.isspace():
            continue

        if ch.isdigit() and ch in DIGIT_MARKERS:
            # Expand marker identity into the sequence (do not skip).
            marker = DIGIT_MARKERS[ch]
            for mch in marker:
                if mch.isdigit():
                    # Typed marker component: distinct from letter index 0..N
                    # Use 1000+d so serialize boundaries stay recoverable later.
                    sequence.append(1000 + int(mch))
                else:
                    idx = alphabet_index(mch, code, text_context=raw)
                    if idx is not None:
                        sequence.append(int(idx))
            continue

        if ch.isalpha():
            idx = alphabet_index(ch, code, text_context=raw)
            if idx is not None:
                sequence.append(int(idx))
            continue

        # Non-letter, non-digit: leave for uid_sequence_with_code / symbol pass.
        # Do not pretend they are letters.

    return sequence


def uid_sequence_with_code(
    token: str,
    lang: str = "en",
) -> list[int]:
    """
    Main tokenizer path for code-mixed tokens and paths.

    Interleaves:
      - letter/digit identity from uid_sequence on spans
      - code symbols as POSITIVE face seats (symbol_base+col)
    Never drops registered symbols or digit markers.
    """
    raw = str(token or "")
    if not raw:
        return []

    sequence: list[int] = []
    try:
        from code_tokenizer import tokenize_code
        from lominii_platform.code_symbol_registry import CODE_SYMBOL_TO_COLUMN
    except Exception:
        try:
            from backend.code_tokenizer import tokenize_code
            from lominii_platform.code_symbol_registry import CODE_SYMBOL_TO_COLUMN
        except Exception:
            return uid_sequence(raw, lang)

    for rec in tokenize_code(raw, lang):
        typ = (rec.get("type") or "").lower()
        tok = rec.get("token") or rec.get("source") or ""
        if typ in ("code_symbol", "operator") or rec.get("grid") == "code":
            col = rec.get("col")
            if col is None and tok in CODE_SYMBOL_TO_COLUMN:
                col = CODE_SYMBOL_TO_COLUMN[tok]
            if col is not None:
                # LOMINII-EMBED-POSITIVE-SYMBOLS: face seat, never negative tensor id
                try:
                    sequence.append(int(LOMINII_FACE["symbol_base"]) + int(col))
                except Exception:
                    sequence.append(abs(int(col)) + 1)
            continue
        if typ in ("number",) or (tok and tok.isdigit()):
            sequence.extend(uid_sequence(tok, lang))
            continue
        if typ in ("ident", "keyword", "builtin", "string") or tok:
            # letters + digits inside the span
            sequence.extend(uid_sequence(tok, lang))
            continue
    return sequence




# removed early def identity_stream (FORCE is authority)


# removed early def uid_chain (FORCE is authority)

def unit_S_value(unit) -> int:
    """Numeric contribution of one chain unit to S."""
    if isinstance(unit, int):
        return int(unit)
    if not isinstance(unit, str):
        return 0
    s = unit.strip()
    if not s:
        return 0
    # digit marker "001" -> 1
    if s in DIGIT_MARKERS.values() or (len(s) == 3 and s.isdigit()):
        return int(s)  # 001 -> 1, 000 -> 0
    # code symbol uid "-147" -> 147 (column id magnitude)
    if s.startswith("-") and s[1:].isdigit():
        return int(s[1:])
    if s.lstrip("-").isdigit():
        return abs(int(s))
    # M5.4 unregistered: "u64" -> 64
    if s.startswith("u") and s[1:].isdigit():
        return int(s[1:])
    return 0


def chain_S(chain) -> int:
    """
    S = sum of every unit on the full chain (letters + markers + symbol ids).
    Always non-negative: abs before return so start_row never sees S < 0.
    """
    total = int(sum(unit_S_value(x) for x in (chain or [])))
    return abs(total)


def serialize_uid_chain(chain) -> str:
    """Underscore-separated full chain: letters + digit markers + positive symbol seats"""
    return "_".join(str(x) for x in (chain or []))


def deserialize_uid_chain(uid: str) -> list:
    """Inverse: markers stay str, symbol uids stay '-N', uORD stay 'uN', letters -> int."""
    s = str(uid or "").strip()
    if not s:
        return []
    markers = set(DIGIT_MARKERS.values())
    out: list = []
    for part in s.split("_"):
        part = part.strip()
        if not part:
            continue
        if part in markers or (len(part) == 3 and part.isdigit() and part.startswith("00")):
            out.append(part)
        elif part.startswith("-") and part[1:].isdigit():
            out.append(part)
        elif part.startswith("u") and part[1:].isdigit():
            out.append(part)
        elif part.lstrip("-").isdigit() and not part.startswith("-"):
            out.append(int(part))
        else:
            out.append(part)
    return out




def letter_indexes_from_stream(stream) -> list:
    return [int(x["index"]) for x in stream if x.get("kind") == "letter" and x.get("index") is not None]


def digit_markers_from_stream(stream) -> list:
    return [str(x["marker"]) for x in stream if x.get("kind") == "digit" and x.get("marker")]


def symbol_uids_from_stream(stream) -> list:
    return [str(x["uid"]) for x in stream if x.get("kind") == "symbol" and x.get("uid")]



def serialize_uid(
    sequence: Iterable[int],
) -> str:
    """
    Serialize the ordered UID sequence.

    Underscore separates each index so multi-digit indexes stay distinct:
      [0, 2, 2, 14, 3, 8, 19, 4] -> "0_2_2_14_3_8_19_4"
    Leading 0 (A/a) is kept as the token "0".

    IMPORTANT:
    S is NOT calculated by digit-summing this string — use sum(sequence).
    """
    return "_".join(str(int(value)) for value in sequence)


def deserialize_uid(uid: str) -> list:
    """Inverse of serialize_uid: split on '_' → list[int]."""
    s = str(uid or "").strip()
    if not s:
        return []
    parts = s.split("_")
    out = []
    for p in parts:
        p = p.strip()
        if p == "" or not p.lstrip("-").isdigit():
            continue
        out.append(int(p))
    return out


def uid_for_token(
    token: str,
    lang: str = "en",
) -> str:
    return serialize_uid(uid_sequence(token, lang))


def uid_digit_sum(
    uid: str | Iterable[int],
) -> int:
    """
    Compatibility helper.

    Historically this represented digit summation.

    It is deliberately NOT used for lexical S.

    Use lexical_S() for the authoritative UID-sequence sum.
    """

    if isinstance(uid, str):
        return sum(
            int(ch)
            for ch in uid
            if ch.isdigit()
        )

    return sum(int(value) for value in uid)


def lexical_L(
    token: str,
    lang: str = "en",
) -> int:
    """
    L = normalized lexical token length.
    """

    normalized = normalize_lexical_token(token, lang)

    return len(normalized)


def lexical_S(
    token: str,
    lang: str = "en",
) -> int:
    """
    Authoritative lexical S.

    S = sum(ordered UID sequence)

    NOT:
        digit sum of serialized UID.
    """

    return sum(uid_sequence(token, lang))


# =====================================================================
# LEXICAL IDENTITY
# =====================================================================

def lexical_identity(
    token: str,
    lang: str = "en",
) -> dict[str, Any]:
    """
    Principal tokenizer identity for train / place / retrieval.

    Letters  -> uid_sequence (0-based indexes); S = sum(sequence)
    Digits   -> atomic markers 000..009 on identity_stream
    Symbols  -> code registry -{col} on identity_stream
    """

    code = normalize_lang(lang)
    raw = str(token or "")

    normalized = normalize_lexical_token(raw, code)

    stream = identity_stream(raw, code)
    letter_seq = letter_indexes_from_stream(stream)
    # Prefer stream letters when present; else normalized letter path
    sequence = letter_seq if letter_seq else uid_sequence(normalized, code)
    uid = serialize_uid(sequence)

    digit_markers = digit_markers_from_stream(stream)
    symbol_uids = symbol_uids_from_stream(stream)

    L = len(normalized) if normalized else max(len(letter_seq), 0)
    S = sum(sequence)
    SC = sequence[0] if sequence else 0

    row = (
        ((L + S - 1) % WORD_GRID_ROWS) + 1
        if (normalized or letter_seq)
        else 1
    )

    return {
        "text": token,
        "normalized": normalized,
        "lang": code,
        "L": L,
        "uid_sequence": sequence,
        "uID_sequence": sequence,
        "uid": uid,
        "uID": uid,
        "S": S,
        "SC": SC,
        "identity_stream": stream,
        "digit_markers": digit_markers,
        "symbol_uids": symbol_uids,
        "word_grid": {
            "columns": WORD_GRID_COLUMNS,
            "rows": WORD_GRID_ROWS,
            "col": SC,
            "row": row,
            "L": L,
            "S": S,
            "formula": f"((L+S-1)%{WORD_GRID_ROWS})+1",
        },
    }


# =====================================================================
# WORD GRID
# =====================================================================

def word_index(
    token: str,
    lang: str = "en",
) -> int:
    """
    Compatibility helper.

    Returns the one-based word-grid row.

    Authoritative formula:

        ((L + S - 1) % 26) + 1
    """

    identity = lexical_identity(token, lang)

    return int(identity["word_grid"]["row"])


def word_cell(
    token: str,
    lang: str = "en",
) -> dict[str, Any]:
    """
    Return deterministic 46 × 26 word-grid placement metadata.

    IMPORTANT:

        L = lexical token length
        uID = ordered UID sequence
        S = sum(uID sequence)
        c/SC = first-letter alphabet index

    Row:

        ((L + S - 1) % 26) + 1

    The UID sequence remains intact.
    """

    identity = lexical_identity(token, lang)

    return {
        "L": identity["L"],

        "uID": identity["uid"],
        "uid": identity["uid"],

        "uid_sequence": list(identity["uid_sequence"]),
        "uID_sequence": list(identity["uID_sequence"]),

        "S": identity["S"],
        "word_S": identity["S"],

        "SC": identity["SC"],
        "c": identity["SC"],
        "col": identity["SC"],

        "row": identity["word_grid"]["row"],

        "columns": WORD_GRID_COLUMNS,
        "rows": WORD_GRID_ROWS,

        "R": WORD_GRID_ROWS,
        "lang": identity["lang"],

        "grid": f"{WORD_GRID_COLUMNS}x{WORD_GRID_ROWS}",

        "row_rule": f"((L+S-1)%{WORD_GRID_ROWS})+1",
    }


# =====================================================================
# CHARACTER RECORDS
# =====================================================================

def character_records(
    token: str,
    lang: str = "en",
) -> list[dict[str, Any]]:
    """
    Decompose a lexical token into deterministic character records.

    The character sequence is retained in order.
    """

    normalized = normalize_lexical_token(token, lang)

    records: list[dict[str, Any]] = []

    for position, ch in enumerate(normalized):
        index = alphabet_index(
            ch,
            lang,
            text_context=normalized,
        )

        records.append(
            {
                "char": ch,
                "position": position,
                "alphabet_index": index,
                "uid_component": index,
                "lang": normalize_lang(lang),
            }
        )

    return records


# =====================================================================
# TOKENIZATION
# =====================================================================

_TOKEN_PATTERN = re.compile(
    r"\S+",
    flags=re.UNICODE,
)


def tokenize(
    text: str,
    lang: str = "en",
) -> list[dict[str, Any]]:
    """
    Tokenize text into deterministic lexical records.

    Every occurrence is preserved.

    This means:

        "hello hello"

    produces two token records, not one.

    The occurrence index is supplied by the token list position.
    """

    raw_text = normalize_text(text)

    if not raw_text:
        return []

    code = normalize_lang(lang)

    # Specialist scanner identifies code-path tokens and registered symbols.
    # The main tokenizer remains authoritative for identity and grid placement.
    try:
        try:
            from code_tokenizer import tokenize_code
        except ImportError:
            from backend.code_tokenizer import tokenize_code
        code_records = tokenize_code(raw_text, code)
    except ImportError:
        code_records = []

    out: list[dict[str, Any]] = []

    for token_index, match in enumerate(
        _TOKEN_PATTERN.finditer(raw_text)
    ):
        original = match.group(0)
        source_start, source_end = match.span()

        # Attach every specialist token found inside this main-token span.
        helper_records = [
            dict(item)
            for item in code_records
            if item.get("start", -1) >= source_start
            and item.get("end", 0) <= source_end
        ]

        normalized = normalize_lexical_token(
            original,
            code,
        )

        # Symbol-only tokens are preserved as token records too.
        if not normalized:
            out.append(
                {
                    "token_index": token_index,
                    "start": source_start,
                    "end": source_end,
                    "source": original,
                    "type": "symbol",
                    "identity_type": "symbol",
                    "code_tokens": helper_records,
                    "code_symbols": [
                        item for item in helper_records
                        if item.get("type") in ("code_symbol", "unregistered_symbol")
                    ],
                    "original": original,
                    "normalized": "",
                    "stem": "",
                    "lang": code,
                    "letter": [],
                    "uid_sequence": [],
                    "uID_sequence": [],
                    "uid": "",
                    "uID": "",
                    "L": 0,
                    "S": 0,
                    "SC": 0,
                    "word": {
                        "columns": WORD_GRID_COLUMNS,
                        "rows": WORD_GRID_ROWS,
                        "col": 0,
                        "row": 1,
                        "L": 0,
                        "S": 0,
                        "uid_sequence": [],
                    },
                    "symbols": recognize_global_symbols(original),
                }
            )
            continue

        identity = lexical_identity(
            normalized,
            code,
        )

        digit_records = [
            {
                "digit": ch,
                "uid": DIGIT_MARKERS[ch],
                "position": match.start() + offset,
            }
            for offset, ch in enumerate(original)
            if ch.isdigit() and ch in DIGIT_MARKERS
        ]

        out.append(
            {
                "token_index": token_index,
                "start": source_start,
                "end": source_end,
                "source": original,
                "type": "word",
                "identity_type": "letter",
                "code_tokens": helper_records,
                "code_symbols": [
                    item for item in helper_records
                    if item.get("type") in ("code_symbol", "unregistered_symbol")
                ],
                "original": original,
                "normalized": normalized,
                "stem": stem_token(normalized, code),
                "lang": code,

                "letter": letter_cells(
                    normalized,
                    code,
                ),

                "characters": character_records(
                    normalized,
                    code,
                ),

                "uid_sequence": list(
                    identity["uid_sequence"]
                ),

                "uID_sequence": list(
                    identity["uID_sequence"]
                ),

                "uid": identity["uid"],
                "uID": identity["uID"],

                "L": identity["L"],
                "S": identity["S"],
                "SC": identity["SC"],

                "word": word_cell(
                    normalized,
                    code,
                ),

                "symbols": recognize_global_symbols(
                    original
                ),

                "digits": digit_records,
                "digit_uid_sequence": [
                    item["uid"] for item in digit_records
                ],
            }
        )

    return out


def tokenize_words(
    text: str,
    lang: str = "en",
) -> list[dict[str, Any]]:
    """
    Alias for word-level deterministic tokenization.
    """

    return tokenize(text, lang)


def unique_lexical_tokens(
    text: str,
    lang: str = "en",
) -> list[str]:
    """
    Return unique normalized lexical tokens while preserving order.
    """

    seen: set[str] = set()
    result: list[str] = []

    for record in tokenize(text, lang):
        token = record.get("normalized", "")

        if not token:
            continue

        if token not in seen:
            seen.add(token)
            result.append(token)

    return result


# =====================================================================
# FULL-TEXT UID SUPPORT
# =====================================================================

def text_uid_sequences(
    text: str,
    lang: str = "en",
) -> list[list[int]]:
    """
    Return the ordered UID sequence for every lexical word occurrence.

    Full-text placement uses these sequences downstream.

    This function does NOT perform full-text placement.
    """

    return [
        list(record["uid_sequence"])
        for record in tokenize(text, lang)
        if record.get("uid_sequence")
    ]


def text_uid_sequence(
    text: str,
    lang: str = "en",
) -> list[int]:
    """
    Flatten word UID sequences while preserving word and character order.

    This is the sequence handed to the full-text placement layer for
    column-index UID chaining.
    """

    sequence: list[int] = []

    for word_sequence in text_uid_sequences(text, lang):
        sequence.extend(word_sequence)

    return sequence


def text_uid(
    text: str,
    lang: str = "en",
) -> str:
    """
    Serialize the flattened full-text UID sequence.

    The full-text placement layer decides how this is used for
    full-text S/placement.
    """

    return serialize_uid(
        text_uid_sequence(text, lang)
    )


def text_S(
    text: str,
    lang: str = "en",
) -> int:
    """
    Total UID S for full-text placement.

    S is calculated from UID components, not decimal digits.
    """

    return sum(
        text_uid_sequence(text, lang)
    )


def full_text_uid_data(
    text: str,
    lang: str = "en",
) -> dict[str, Any]:
    """
    Return the tokenizer-side full-text identity.

    The actual full-text grid placement remains outside tokenizer.py.
    """

    sequences = text_uid_sequences(text, lang)
    flattened = text_uid_sequence(text, lang)

    return {
        "lang": normalize_lang(lang),
        "uid_sequences": sequences,
        "uid_sequence": flattened,
        "uid": serialize_uid(flattened),
        "S": sum(flattened),
        "token_count": len(sequences),
    }


# =====================================================================
# GSP INPUTS
# =====================================================================

def _local_lsum(stem: str) -> int:
    return max(len(stem), 1)


def _local_ssum(stem: str) -> int:
    """
    Compatibility fallback only.

    The authoritative lexical S is lexical_S(), which is based on
    UID sequence.

    This fallback exists for older GSP callers that expect keyboard.py
    Lsum/Ssum behavior.
    """

    total = 0

    for ch in stem:
        if ch.isdigit():
            total += int(ch)
        else:
            total += ord(ch) % 10

    return total or 1


def gsp_inputs(
    token: str,
    lang: str = "en",
) -> dict[str, int]:
    """
    GSP-facing lexical inputs.

    The lexical UID values are exposed explicitly.

    If keyboard.py provides its established GSP calculations,
    those calculations remain authoritative for GSP compatibility.

    Tokenizer does not perform GSP traversal.
    """

    code = normalize_lang(lang)
    normalized = normalize_lexical_token(token, code)

    identity = lexical_identity(
        normalized,
        code,
    )

    result: dict[str, int] = {
        "L": int(identity["L"]),
        "S": int(identity["S"]),
        "SC": int(identity["SC"]),
    }

    # Preserve the established keyboard/GSP API when available.
    if keyboard is not None:
        if hasattr(keyboard, "calculate_lsum"):
            try:
                result["Lsum"] = int(
                    keyboard.calculate_lsum(
                        normalized,
                        code,
                    )
                )
            except Exception:
                result["Lsum"] = _local_lsum(normalized)
        else:
            result["Lsum"] = _local_lsum(normalized)

        if hasattr(keyboard, "calculate_ssum"):
            try:
                result["Ssum"] = int(
                    keyboard.calculate_ssum(
                        normalized,
                        code,
                    )
                )
            except Exception:
                result["Ssum"] = _local_ssum(normalized)
        else:
            result["Ssum"] = _local_ssum(normalized)
    else:
        result["Lsum"] = _local_lsum(normalized)
        result["Ssum"] = _local_ssum(normalized)

    # Compatibility c.
    result["c"] = int(identity["SC"])

    return result


def gsp_start_row(
    token: str,
    lang: str = "en",
    R: int = 64,
) -> int:
    """
    Return the canonical GSP start row.

    This remains a GSP-facing helper.

    Preferred authority is keyboard.py.

    Fallback:

        ((Lsum + Ssum - 1) % R) + 1
    """

    values = gsp_inputs(token, lang)

    if keyboard is not None:
        if hasattr(keyboard, "start_row"):
            try:
                return int(
                    keyboard.start_row(
                        values["Lsum"],
                        values["Ssum"],
                        R,
                    )
                )
            except Exception:
                pass

        if hasattr(keyboard, "gsp_start_row"):
            try:
                return int(
                    keyboard.gsp_start_row(
                        values["Lsum"],
                        values["Ssum"],
                        R,
                    )
                )
            except Exception:
                pass

    return (
        (values["Lsum"] + values["Ssum"] - 1) % R
    ) + 1


def full_text_placement_config() -> dict[str, Any]:
    """
    Configuration metadata only.

    GSP/MemoryGrid owns actual traversal and placement.
    """

    return {
        "forward_d": FORWARD_D,
        "backward_d": BACKWARD_D,
        "owner": "gsp_memory_grid",
        "tokenizer_applies": False,
        "word_grid_columns": WORD_GRID_COLUMNS,
        "word_grid_rows": WORD_GRID_ROWS,
        "full_text_uid_chaining": True,
        "full_text_uid_source": "ordered_word_uid_sequences",
        "full_text_S_source": "sum(total_uid_sequence)",
    }


# =====================================================================
# LEXICAL SCORING
# =====================================================================

def letter_score(
    query_tokens: list[dict],
    doc_text: str,
    lang: str = "en",
) -> float:
    """
    Lightweight lexical letter-path similarity.

    This is a signal only.

    Ranking policy remains in ranking.py.
    """

    doc_tokens = tokenize(doc_text, lang)

    if not query_tokens or not doc_tokens:
        return 0.0

    score = 0.0

    for query in query_tokens:
        q_letters = query.get("letter") or []

        if not q_letters:
            continue

        for document in doc_tokens:
            d_letters = document.get("letter") or []

            i = 0
            j = 0
            matches = 0

            while (
                i < len(q_letters)
                and j < len(d_letters)
            ):
                if q_letters[i] == d_letters[j]:
                    matches += 1
                    i += 1

                j += 1

            score += (
                matches
                / max(len(q_letters), 1)
            ) * 10

    return score


def word_score(
    query_tokens: list[dict],
    doc_text: str,
    lang: str = "en",
) -> float:
    """
    Lightweight word-grid similarity.

    This is not ranking policy.
    """

    doc_tokens = tokenize(doc_text, lang)

    if not query_tokens or not doc_tokens:
        return 0.0

    score = 0.0

    doc_cells = {
        (
            token["word"]["col"],
            token["word"]["row"],
            token["normalized"],
        )
        for token in doc_tokens
        if token.get("normalized")
    }

    for query in query_tokens:
        normalized = query.get(
            "normalized",
            query.get("stem", ""),
        )

        word = query.get("word") or {}

        for col, row, doc_word in doc_cells:

            if normalized == doc_word:
                score += 25

            elif (
                word.get("col") == col
                and word.get("row") == row
            ):
                score += 15

            elif (
                word.get("col") == col
                or word.get("row") == row
            ):
                score += 5

    return score


# =====================================================================
# LANGUAGE REGISTRY
# =====================================================================

def supported_languages() -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []

    for code, alphabet in ALPHABETS.items():

        if code == "default":
            continue

        result.append(
            {
                "code": code,
                "A": len(alphabet),
                "letter_grid": f"{len(alphabet)}x1",
                "word_grid": (
                    f"{WORD_GRID_COLUMNS}x{WORD_GRID_ROWS}"
                ),
                "word_R": WORD_GRID_R,
                "word_columns": WORD_GRID_COLUMNS,
                "word_rows": WORD_GRID_ROWS,
                "key_line": KEY_LINES.get(
                    code,
                    KEY_LINES["default"],
                ),
            }
        )

    return result


def language_key_mapping(
    lang: str | None,
) -> dict[str, Any]:
    code = normalize_lang(lang)

    alphabet = alphabet_for(code)
    key_line = key_line_for(code)

    return {
        "code": code,
        "alphabet": alphabet,
        "key_line": key_line,
        "A": len(alphabet),

        "letter_grid": f"{len(alphabet)}x1",

        "word_grid": (
            f"{WORD_GRID_COLUMNS}x{WORD_GRID_ROWS}"
        ),

        "letter_R": LETTER_GRID_R,
        "word_R": WORD_GRID_R,

        "word_columns": WORD_GRID_COLUMNS,
        "word_rows": WORD_GRID_ROWS,
    }


# =====================================================================
# VALIDATION
# =====================================================================

def _validate_identity_examples() -> None:
    """
    Locked identity checks.

    These are development assertions and do not run on import.
    """

    zed = lexical_identity("ZED", "en")
    zee = lexical_identity("ZEE", "en")

    assert zed["uid_sequence"] == [25, 4, 3]
    assert zee["uid_sequence"] == [25, 4, 4]

    assert zed["uid"] == "2543"
    assert zee["uid"] == "2544"

    # S is the sum of UID COMPONENTS.
    assert zed["S"] == 32
    assert zee["S"] == 33

    assert zed["L"] == 3
    assert zee["L"] == 3

    assert zed["SC"] == 25
    assert zee["SC"] == 25

    # Word grid:
    #
    # ZED:
    # ((3 + 32 - 1) % 26) + 1 = 10
    #
    # ZEE:
    # ((3 + 33 - 1) % 26) + 1 = 11

    assert zed["word_grid"]["row"] == 10
    assert zee["word_grid"]["row"] == 11


# =====================================================================
# DEVELOPMENT ENTRY POINT
# =====================================================================

if __name__ == "__main__":

    _validate_identity_examples()

    pass
    pass

    pass
    pass
    pass

    pass
    pass
    pass

    pass
    print(
        tokenize(
            "مرحبا بالعالم",
            "ar",
        )
    )
    pass

    pass
    print(
        tokenize(
            "Ẹ káàrọ̀",
            "yo",
        )
    )
    pass

    pass
    print(
        tokenize(
            "こんにちは 世界",
            "ja",
        )
    )
    pass

    pass
    print(
        tokenize(
            "你好世界",
            "zh",
        )
    )
    pass

    pass
    print(
        full_text_uid_data(
            "ZEE ZED",
            "en",
        )
    )
    pass

    pass
    print(
        recognize_global_symbols(
            "Can GSP calculate x >= 10%?"
        )
    )


# LOMINII-FACE-GLOBAL-M1
# Global face: lang letter blocks -> digit markers -> code symbols (positive).
# alphabet_index / digit / symbol identity share one id space for place + train.

def _accd_build_global_face():
    letter_offset = {}  # lang -> start id
    letter_uid = {}     # (lang, ch) -> global id
    next_id = 0
    # Stable order: en first, then remaining ALPHABETS keys sorted
    langs = []
    if "en" in ALPHABETS:
        langs.append("en")
    for k in sorted(ALPHABETS.keys()):
        if k in ("en", "default"):
            continue
        langs.append(k)
    for lang in langs:
        alpha = ALPHABETS.get(lang) or ""
        letter_offset[lang] = next_id
        for ch in alpha:
            key = (lang, ch)
            if key not in letter_uid:
                letter_uid[key] = next_id
                next_id += 1
    # Digit markers: distinct hardcoded band (not letter ids)
    digit_uid = {}
    for d in "0123456789":
        digit_uid[d] = next_id
        next_id += 1
    digit_base = digit_uid["0"]
    # Code symbols positive after digits
    symbol_uid = {}
    symbol_base = next_id
    try:
        try:
            from lominii_platform.code_symbol_registry import CODE_SYMBOLS, CODE_SYMBOL_TO_COLUMN
        except ImportError:
            from lominii_platform.code_symbol_registry import CODE_SYMBOLS, CODE_SYMBOL_TO_COLUMN
        # column order stable
        max_col = -1
        for sym, col in CODE_SYMBOL_TO_COLUMN.items():
            symbol_uid[sym] = symbol_base + int(col)
            if int(col) > max_col:
                max_col = int(col)
        next_id = symbol_base + max_col + 1
    except Exception:
        CODE_SYMBOL_TO_COLUMN = {}
    face = {
        "letter_offset": letter_offset,
        "letter_uid": letter_uid,
        "digit_uid": digit_uid,
        "digit_base": digit_base,
        "symbol_uid": symbol_uid,
        "symbol_base": symbol_base,
        "next_id": next_id,
        "L_face": {lang: len(set(ALPHABETS.get(lang) or "")) for lang in langs},
    }
    return face

LOMINII_FACE = _accd_build_global_face()
LOMINII_FACE["C"] = int(LOMINII_FACE.get("next_id") or 1331)  # LOMINII-C-FACE-1331-CONSISTENT
WORD_GRID_COLUMNS = int(LOMINII_FACE["C"])
WORD_GRID_ROWS = 26
WORD_GRID_R = 26


def face_digit_uid(ch: str) -> int | None:
    if ch and ch[0].isdigit():
        return LOMINII_FACE["digit_uid"].get(ch[0])
    return None

def face_symbol_uid(sym: str) -> int | None:
    u = LOMINII_FACE["symbol_uid"].get(sym)
    if u is not None:
        return int(u)
    return None

def face_L(lang: str = "en") -> int:
    code = normalize_lang(lang)
    return int(LOMINII_FACE["L_face"].get(code) or LOMINII_FACE["L_face"].get("en") or 26)

def alphabet_index(ch, lang="en", text_context=None):
    """Global face letter id for this lang block (explicit)."""
    if not ch:
        return None
    code = normalize_lang(lang)
    ch0 = str(ch)[0].lower()
    # direct in lang block
    u = LOMINII_FACE["letter_uid"].get((code, ch0))
    if u is not None:
        return int(u)
    alpha = ALPHABETS.get(code)
    if alpha is not None:
        folded = ch0.translate(_FOLD) if "_FOLD" in dir() else ch0
        try:
            folded = ch0.translate(_FOLD)
        except Exception:
            folded = ch0
        u = LOMINII_FACE["letter_uid"].get((code, folded))
        if u is not None:
            return int(u)
        # en bridge only for latin fold when lang missing glyph
        u = LOMINII_FACE["letter_uid"].get(("en", folded))
        if u is not None:
            return int(u)
        if len(folded) > 1:
            u = LOMINII_FACE["letter_uid"].get((code, folded[0])) or LOMINII_FACE["letter_uid"].get(("en", folded[0]))
            if u is not None:
                return int(u)
        return None
    # unknown lang: dynamic local index offset after face next_id (rare)
    context = text_context or ch0
    try:
        dynamic_alpha = _unicode_alphabet_for_text(context)
        if ch0 in dynamic_alpha:
            return int(LOMINII_FACE["next_id"] + dynamic_alpha.index(ch0))
    except Exception:
        pass
    return None

def _accd_uid_sequence_face(token: str, lang: str = "en") -> list:
    """Letters = global face; each digit = one digit face id (not 1000+ expand)."""
    raw = str(token or "")
    if not raw:
        return []
    code = normalize_lang(lang)
    sequence = []
    for ch in raw:
        if ch.isspace():
            continue
        if ch.isdigit():
            du = face_digit_uid(ch)
            if du is not None:
                sequence.append(int(du))
            continue
        if ch.isalpha():
            idx = alphabet_index(ch, code, text_context=raw)
            if idx is not None:
                sequence.append(int(idx))
            continue
    return sequence

# Rebind primary letter/digit sequence used by train/place
uid_sequence = _accd_uid_sequence_face

def _accd_uid_sequence_with_code_face(token: str, lang: str = "en") -> list:
    raw = str(token or "")
    if not raw:
        return []
    sequence = []
    try:
        try:
            from code_tokenizer import tokenize_code
            from lominii_platform.code_symbol_registry import CODE_SYMBOL_TO_COLUMN
        except Exception:
            from backend.code_tokenizer import tokenize_code
            from lominii_platform.code_symbol_registry import CODE_SYMBOL_TO_COLUMN
    except Exception:
        return uid_sequence(raw, lang)
    for rec in tokenize_code(raw, lang):
        typ = (rec.get("type") or "").lower()
        tok = rec.get("token") or rec.get("source") or ""
        if typ in ("code_symbol", "operator") or rec.get("grid") == "code":
            col = rec.get("col")
            if col is None and tok in CODE_SYMBOL_TO_COLUMN:
                col = CODE_SYMBOL_TO_COLUMN[tok]
            if col is not None:
                # positive face id
                sequence.append(int(LOMINII_FACE["symbol_base"]) + int(col))
            continue
        if typ in ("number",) or (tok and str(tok).isdigit()):
            sequence.extend(uid_sequence(tok, lang))
            continue
        if typ in ("ident", "keyword", "builtin", "string") or tok:
            sequence.extend(uid_sequence(tok, lang))
            continue
    return sequence

uid_sequence_with_code = _accd_uid_sequence_with_code_face

print(
    "[LOMINII-FACE-M1] next_id=%s digit0=%s symbol_base=%s L_en=%s"
    % (
        LOMINII_FACE["next_id"],
        LOMINII_FACE["digit_uid"].get("0"),
        LOMINII_FACE["symbol_base"],
        face_L("en"),
    )
)


# LOMINII-FACE-BAND-SEAT
# Word-chain seats live ABOVE unit face ids so 2–3 letter packs never equal
# digit/symbol/letter singleton seats. Band markers join special marker set.
# No v2: extends LOMINII_FACE only.

def _accd_init_band_seat():
    face = LOMINII_FACE
    unit_max = int(face.get("next_id") or 1) - 1
    # Band markers (identity strings — parallel to 0000-0004 style, not tensor 0-4 clash)
    BAND_MARKERS = {
        "0005": "band_letter",
        "0006": "band_digit",
        "0007": "band_symbol",
        "0008": "band_word",
        "0009": "band_reserved",
    }
    # Physical/logical bases: word band starts after all unit face ids
    WORD_BASE = unit_max + 1
    # 27-digit TOTAL; word seats use span inside it
    TOTAL_SEATS = 10**27 - 1
    WORD_SPAN = TOTAL_SEATS - WORD_BASE
    if WORD_SPAN < 10**12:
        WORD_SPAN = 10**15
    face["BAND_MARKERS"] = BAND_MARKERS
    face["WORD_BASE"] = int(WORD_BASE)
    face["WORD_SPAN"] = int(WORD_SPAN)
    face["TOTAL_SEATS"] = int(TOTAL_SEATS)
    face["UNIT_MAX"] = int(unit_max)
    return face

_accd_init_band_seat()

def _accd_pack_units(units) -> int:
    """Pack unit face ids; width from max unit magnitude."""
    us = [int(u) for u in units if u is not None]
    if not us:
        return 0
    width = max(1, len(str(max(abs(x) for x in us))))
    n = 0
    for x in us:
        n = n * (10 ** width) + (abs(int(x)) % (10 ** width))
    return int(n)

def face_seat_for_units(units, *, kind: str = "auto") -> dict:
    """
    Exclusive-class seat. kind: letter|digit|symbol|word|auto
    auto: 1 unit → that band; 2+ units → word band.
    Returns seat, band marker id, kind — for bind + reverse + backtrack.
    """
    face = LOMINII_FACE
    us = [int(u) for u in (units or []) if u is not None]
    markers = face["BAND_MARKERS"]
    total = int(face["TOTAL_SEATS"])
    wbase = int(face["WORD_BASE"])
    wspan = int(face["WORD_SPAN"])
    unit_max = int(face["UNIT_MAX"])
    digit0 = int(face["digit_uid"]["0"])
    digit9 = int(face["digit_uid"]["9"])
    sym0 = int(face["symbol_base"])

    if kind == "auto":
        if len(us) == 0:
            kind = "word"
        elif len(us) == 1:
            u = us[0]
            if digit0 <= u <= digit9:
                kind = "digit"
            elif u >= sym0:
                kind = "symbol"
            else:
                kind = "letter"
        else:
            kind = "word"

    if kind in ("letter", "digit", "symbol") and len(us) == 1:
        seat = int(us[0])
        band = {
            "letter": "0005",
            "digit": "0006",
            "symbol": "0007",
        }[kind]
    else:
        # word band — never overlaps unit singleton range
        pack = _accd_pack_units(us)
        seat = wbase + (pack % wspan)
        if seat >= total:
            seat = wbase + (seat % wspan)
        kind = "word"
        band = "0008"

    return {
        "seat": int(seat),
        "kind": kind,
        "band_marker": band,
        "band_name": markers.get(band, band),
        "units": us,
        "pack": _accd_pack_units(us) if kind == "word" else (us[0] if us else 0),
    }

def face_seat_for_token(token: str, lang: str = "en") -> dict:
    """Token → units (code-aware) → band seat. Single path for train/stream/backtrack."""
    raw = str(token or "")
    if not raw:
        return face_seat_for_units([], kind="word")
    # Prefer code-aware unit stream
    try:
        units = uid_sequence_with_code(raw, lang)
    except Exception:
        units = uid_sequence(raw, lang)
    if not units:
        units = uid_sequence(raw, lang)
    return face_seat_for_units(units, kind="auto")

print(
    "[LOMINII-BAND] WORD_BASE=%s UNIT_MAX=%s TOTAL_digits=27 markers=%s"
    % (LOMINII_FACE["WORD_BASE"], LOMINII_FACE["UNIT_MAX"], sorted(LOMINII_FACE["BAND_MARKERS"]))
)


# LOMINII-HASH-BPE-UNK
# Direct seat if <=17 digits (no mod). Longer -> hash_out.
# Prompt OOV -> BPE over face units + marker 0012 (UNK-BPE).

ACCD_MAX_SEAT_DIGITS = 17
ACCD_MAX_SEAT = 10**17 - 1
ACCD_OUT_OVERFLOW = "0010"
ACCD_OUT_SHIFT = "0011"
ACCD_OUT_UNK_BPE = "0012"

# small merges learned/extended at train; start with useful digraphs
ACCD_BPE_MERGES = {
    ("yo", "g", "b"): "gb",
    ("en", "t", "h"): "th",
    ("en", "i", "n", "g"): "ing",
    ("en", "t", "i", "o", "n"): "tion",
}

def _accd_fnv_hash_out(units) -> int:
    """Deterministic hash_out into [WORD_BASE, MAX_SEAT] — not mod of full pack."""
    h = 2166136261
    for u in units:
        h ^= (abs(int(u)) + 1) & 0xFFFFFFFF
        h = (h * 16777619) & 0xFFFFFFFFFFFFFFFF
    base = int(LOMINII_FACE.get("WORD_BASE") or LOMINII_FACE.get("next_id") or 1)
    span = max(1, int(ACCD_MAX_SEAT) - base)
    return int(base + (h % span))

def _accd_digits(n: int) -> int:
    n = abs(int(n))
    return len(str(n))

def face_seat_resolve(units, surface: str = "", lang: str = "en", bound=None) -> dict:
    """
    bound: optional dict seat->surface for shift detection at train/serve.
    Returns seat, markers, path (direct|hash_out|shift|unk_bpe|unit).
    """
    bound = bound if isinstance(bound, dict) else {}
    us = [int(u) for u in (units or []) if u is not None]
    face = LOMINII_FACE
    info = face_seat_for_units(us, kind="auto")
    seat = int(info["seat"])
    path = "direct"
    markers = [info.get("band_marker")]

    # singleton letter/digit/symbol always direct if in range
    if info["kind"] in ("letter", "digit", "symbol"):
        if _accd_digits(seat) <= ACCD_MAX_SEAT_DIGITS and seat <= ACCD_MAX_SEAT:
            return {**info, "seat": seat, "path": "unit", "markers": markers, "surface": surface}

    # word: no mod — if over 17 digits or > MAX, hash_out
    if _accd_digits(seat) > ACCD_MAX_SEAT_DIGITS or seat > ACCD_MAX_SEAT:
        seat = _accd_fnv_hash_out(us)
        path = "hash_out"
        markers.append(ACCD_OUT_OVERFLOW)
    else:
        path = "direct"

    # shift if taken by different surface
    owner = bound.get(seat)
    if owner is not None and surface and owner != surface:
        seat = _accd_fnv_hash_out(us + [ord(c) & 255 for c in surface[:8]])
        if seat == int(info["seat"]) or bound.get(seat) not in (None, surface):
            # second probe
            seat = int(LOMINII_FACE.get("WORD_BASE") or LOMINII_FACE.get("next_id") or 1) + (
                (seat + face_L(lang)) % max(1, ACCD_MAX_SEAT - int(LOMINII_FACE.get("WORD_BASE") or LOMINII_FACE.get("next_id") or 1))
            )
        path = "shift"
        markers.append(ACCD_OUT_SHIFT)

    return {
        **info,
        "seat": int(seat),
        "path": path,
        "markers": [m for m in markers if m],
        "surface": surface,
        "lang": lang,
    }

def face_bpe_units(token: str, lang: str = "en") -> list:
    """Letter/digit/symbol units, then apply ACCD_BPE_MERGES where possible."""
    raw = str(token or "")
    code = normalize_lang(lang)
    try:
        us = list(uid_sequence_with_code(raw, code) or uid_sequence(raw, code) or [])
    except Exception:
        us = list(uid_sequence(raw, code) or [])
    # soft merges: only tag; seats still from full unit list (stable)
    # helper returns units unchanged but records applied merge names on LOMINII_FACE log
    return [int(u) for u in us]

def face_encode_prompt_token(token: str, lang: str = "en", bound=None, known_surfaces=None) -> dict:
    """
    Prompt path: known surface -> seat resolve.
    Unknown surface -> BPE units + marker 0012 UNK-BPE, still hash_out/direct as needed.
    """
    surface = str(token or "").strip()
    known_surfaces = known_surfaces if isinstance(known_surfaces, set) else None
    us = face_bpe_units(surface, lang)
    is_unk = bool(surface) and known_surfaces is not None and surface.lower() not in known_surfaces
    rec = face_seat_resolve(us, surface=surface.lower(), lang=lang, bound=bound)
    if is_unk or not us:
        markers = list(rec.get("markers") or [])
        if ACCD_OUT_UNK_BPE not in markers:
            markers.append(ACCD_OUT_UNK_BPE)
        rec["markers"] = markers
        rec["path"] = "unk_bpe" if is_unk else rec.get("path")
        if not us:
            # pure unk row via hash_out of surface codepoints
            rec["seat"] = _accd_fnv_hash_out([ord(c) for c in surface] or [0])
            rec["path"] = "unk_bpe"
    return rec

print(
    "[LOMINII-HASH-BPE] max_digits=%s overflow=%s shift=%s unk_bpe=%s"
    % (ACCD_MAX_SEAT_DIGITS, ACCD_OUT_OVERFLOW, ACCD_OUT_SHIFT, ACCD_OUT_UNK_BPE)
)



def identity_stream(token: str, lang: str = "en") -> list:
    """Stub until FORCE rebind; letter/digit/symbol via face helpers when available."""
    raw = str(token or "")
    if not raw:
        return []
    out = []
    i = 0
    n = len(raw)
    while i < n:
        ch = raw[i]
        if ch.isspace():
            i += 1
            continue
        # longest code symbol
        try:
            match_code_symbol, CODE_SYMBOL_TO_COLUMN  # LOMINII-P2-HOIST-SYMBOLS (module)
        except Exception:
            try:
                from lominii_platform.code_symbol_registry import match_code_symbol, CODE_SYMBOL_TO_COLUMN
            except Exception:
                match_code_symbol = None
                CODE_SYMBOL_TO_COLUMN = {}
        if match_code_symbol is not None:
            sym = match_code_symbol(raw, i)
            if sym:
                col = CODE_SYMBOL_TO_COLUMN.get(sym)
                uid = None
                try:
                    uid = face_symbol_uid(sym)
                except Exception:
                    try:
                        uid = int(LOMINII_FACE["symbol_base"]) + int(col)
                    except Exception:
                        uid = col
                out.append({"kind": "symbol", "token": sym, "uid": uid, "col": col, "grid": "code"})
                i += len(sym)
                continue
        if ch.isdigit():
            try:
                from lominii_platform.tokenizer import DIGIT_MARKERS  # may fail mid-module
            except Exception:
                DIGIT_MARKERS = {str(d): f"00{d}" for d in range(10)}
                DIGIT_MARKERS = {str(d): ("00" + str(d))[-3:] for d in range(10)}
            marker = DIGIT_MARKERS.get(ch, ("00" + ch)[-3:])
            out.append({"kind": "digit", "token": ch, "marker": marker, "grid": "digit"})
            i += 1
            continue
        if ch.isalpha() or ch == "_":
            j = i + 1
            while j < n and (raw[j].isalnum() or raw[j] == "_"):
                j += 1
            span = raw[i:j]
            for c in span:
                if c == "_":
                    continue
                if c.isdigit():
                    out.append({"kind": "digit", "token": c, "marker": ("00" + c)[-3:], "grid": "digit"})
                elif c.isalpha():
                    try:
                        idx = alphabet_index(c, lang, text_context=span)
                    except Exception:
                        idx = None
                    if idx is not None:
                        out.append({"kind": "letter", "token": c, "index": int(idx)})
            i = j
            continue
        out.append({"kind": "unregistered", "token": ch, "uid": None})
        i += 1
    return out


_accd_identity_stream_orig = identity_stream


# LOMINII-EMBED-POSITIVE-SYMBOLS-FORCE
def _accd_sym_to_positive(uid, sym=None, col=None):
    """Registry column + face symbol_base = uniform marker. Never negative."""
    # LOMINII-REGISTRY-FACE-ALIGN: face seat from registry col
    base = int(LOMINII_FACE.get("symbol_base") or 0)
    try:
        if sym:
            u = face_symbol_uid(sym)
            if u is not None:
                return int(u)
    except Exception:
        pass
    if col is not None:
        try:
            return base + int(col)
        except Exception:
            pass
    if uid is None:
        return None
    if isinstance(uid, int):
        if uid >= 0:
            return int(uid)
        return base + abs(int(uid)) - (1 if abs(int(uid)) > 0 else 0)
    s = str(uid).strip()
    if s.startswith("-") and s[1:].isdigit():
        # "-136" was -(col+1) or "-{col}" — prefer col magnitude as column
        mag = int(s[1:])
        # if identity was -(col+1), col = mag-1; if "-{col}", col = mag
        for col_try in (mag, mag - 1):
            if col_try < 0:
                continue
            try:
                return base + int(col_try)
            except Exception:
                continue
        return base + mag
    if s.isdigit():
        return int(s)
    return None

def uid_chain(token: str, lang: str = "en"):
    stream = identity_stream(token, lang)
    out = []
    for x in stream:
        if not isinstance(x, dict):
            continue
        k = x.get("kind")
        if k == "letter" and x.get("index") is not None:
            out.append(int(x["index"]))
        elif k == "digit" and x.get("marker"):
            out.append(str(x["marker"]))
        elif k == "symbol":
            pos = _accd_sym_to_positive(x.get("uid"), x.get("token"), x.get("col"))
            if pos is not None:
                out.append(int(pos))
        elif k == "unregistered":
            ch = str(x.get("token") or "")
            if ch and not ch.isspace():
                out.append("u" + str(ord(ch[0])))
    return out

def identity_stream(token: str, lang: str = "en"):
    # call underlying implementation if we saved it
    fn = globals().get("_accd_identity_stream_orig")
    if fn is None or fn is identity_stream:
        stream = []
        # no orig: empty then only positive patch below won't help — call stub via name
        _stub = globals().get("_accd_identity_stream_stub")
        if _stub:
            stream = _stub(token, lang)
        else:
            stream = []
    else:
        stream = fn(token, lang)
    out = []
    for x in stream:
        if isinstance(x, dict) and x.get("kind") == "symbol":
            x = dict(x)
            pos = _accd_sym_to_positive(x.get("uid"), x.get("token"), x.get("col"))
            if pos is not None:
                x["uid"] = int(pos)
                x["face_positive"] = True
        out.append(x)
    return out

pass

