"""LOMINII Universal Face (C = 1331, digit0 = 1015, symbol_base = 1025).
Pure deterministic symbol/digit/alphabet index without neural training markers.
"""
from __future__ import annotations
from lominii_platform.alphabets import ALPHABETS, normalize_lang
from lominii_platform.code_symbol_registry import CODE_SYMBOL_TO_COLUMN, match_code_symbol

DIGIT_BASE = 1015
SYMBOL_BASE = 1025
FACE_COLS = 1331

def _build_letter_table() -> dict[tuple[str, str], int]:
    table: dict[tuple[str, str], int] = {}
    cursor = 0
    ordered_langs = ["en"] + [k for k in ALPHABETS.keys() if k not in ("en", "default")]
    for lang in ordered_langs:
        alpha = ALPHABETS.get(lang, "")
        for idx, ch in enumerate(alpha):
            if lang == "en":
                table[(lang, ch)] = idx
                cursor = max(cursor, idx + 1)
            else:
                # Preserve direct 0-based position in language alphabet when within 0..1014,
                # while keeping total character space strictly below DIGIT_BASE (1015).
                table[(lang, ch)] = idx % DIGIT_BASE
    return table

LETTER_UID = _build_letter_table()

def unit_index(ch: str, lang: str = "en") -> int | None:
    if not ch:
        return None
    sym = match_code_symbol(ch, 0)
    if sym is not None and sym in CODE_SYMBOL_TO_COLUMN:
        col = int(CODE_SYMBOL_TO_COLUMN[sym])
        return min(SYMBOL_BASE + col, FACE_COLS - 1)
    c0 = ch[0]
    if c0.isdigit():
        return DIGIT_BASE + int(c0)
    code = normalize_lang(lang)
    low = c0.lower()
    if (code, low) in LETTER_UID:
        return LETTER_UID[(code, low)]
    if ("en", low) in LETTER_UID:
        return LETTER_UID[("en", low)]
    return None

def uid_chain_for(text: str, lang: str = "en") -> list[int]:
    chain: list[int] = []
    s = str(text or "")
    i = 0
    while i < len(s):
        sym = match_code_symbol(s, i)
        if sym is not None and sym in CODE_SYMBOL_TO_COLUMN:
            col = int(CODE_SYMBOL_TO_COLUMN[sym])
            chain.append(min(SYMBOL_BASE + col, FACE_COLS - 1))
            i += len(sym)
            continue
        idx = unit_index(s[i], lang)
        if idx is not None:
            chain.append(idx)
        i += 1
    return chain
