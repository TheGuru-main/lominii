from __future__ import annotations
from lominii_platform.code_symbol_registry import CODE_SYMBOL_TO_COLUMN, match_code_symbol
from lominii_platform.keymaps.keyboard import DEFAULT_LANGUAGE, get_keyboard, normalise_text, tokenize
from lominii_platform.tokenizer.tokenizer import ALPHABETS, normalize_lang

GRID_ROWS = 64
REPLICA_COUNT = 5
REPLICA_ROW_STEP = 8

# Pure Lominii 3-Tier Face (No neural training markers):
#   0..999     -> Language alphabet indices (0-based per language)
#   1000..1009 -> Direct digits 0..9
#   1010+      -> Direct punctuation & code symbols
DIGIT_BASE = 1000
SYMBOL_BASE = 1010
UNIVERSAL_FACE_COLS = SYMBOL_BASE + max(len(CODE_SYMBOL_TO_COLUMN), 64)
GRID_COLUMNS = UNIVERSAL_FACE_COLS

def grid_cols() -> int:
    return UNIVERSAL_FACE_COLS

def normalise(text: str, lang: str = "en") -> str:
    return normalise_text(text)

def _alphabet_for(lang: str) -> str:
    code = normalize_lang(lang or DEFAULT_LANGUAGE)
    return ALPHABETS.get(code, ALPHABETS["en"])

def unit_index(ch: str, lang: str = "en") -> int | None:
    if not ch:
        return None
    sym = match_code_symbol(ch, 0)
    if sym is not None and sym in CODE_SYMBOL_TO_COLUMN:
        return SYMBOL_BASE + int(CODE_SYMBOL_TO_COLUMN[sym])
    c0 = ch[0]
    if c0.isdigit():
        return DIGIT_BASE + int(c0)
    alpha = _alphabet_for(lang)
    low = c0.lower()
    pos = alpha.find(low)
    if pos >= 0:
        return pos
    if "a" <= low <= "z":
        return ord(low) - 97
    return None

def calculate_uid_chain(word: str, lang: str = "en") -> list[int]:
    chain: list[int] = []
    i = 0
    s = str(word or "")
    while i < len(s):
        sym = match_code_symbol(s, i)
        if sym is not None and sym in CODE_SYMBOL_TO_COLUMN:
            chain.append(SYMBOL_BASE + int(CODE_SYMBOL_TO_COLUMN[sym]))
            i += len(sym)
            continue
        idx = unit_index(s[i], lang)
        if idx is not None:
            chain.append(idx)
        i += 1
    return chain

def calculate_lsum(word: str, lang: str = "en") -> int:
    return len(calculate_uid_chain(word, lang))

def calculate_ssum(word: str, lang: str = "en") -> int:
    return sum(calculate_uid_chain(word, lang))

def first_letter_index(word: str, lang: str = "en") -> int:
    chain = calculate_uid_chain(word, lang)
    return chain[0] if chain else 0

def keyboard_column_index(word: str, lang: str = "en") -> int:
    tokens = [t for t in tokenize(word, lang) if t.kind == "L"]
    if not tokens:
        return 0
    first = tokens[0]
    for row in get_keyboard(lang):
        position = row.find(first.value[0])
        if position >= 0:
            return position
    return first.index % UNIVERSAL_FACE_COLS

def query_marker(word: str, lang: str = "en") -> dict:
    text = str(word or "").strip()
    resolved = normalize_lang(lang or DEFAULT_LANGUAGE)
    if not text:
        return {"lang": resolved, "face": "X", "columns": UNIVERSAL_FACE_COLS, "L": 0, "S": 0, "c": 0, "uid": [], "numbers": []}
    chain = calculate_uid_chain(text, resolved)
    letters = [idx for idx in chain if idx < DIGIT_BASE]
    numbers = [idx - DIGIT_BASE for idx in chain if DIGIT_BASE <= idx < SYMBOL_BASE]
    if chain:
        face = "N" if (numbers and not letters and all(idx < SYMBOL_BASE for idx in chain)) else "L"
        L, S, c = len(chain), sum(chain), chain[0]
    else:
        face = "X"
        L = S = c = 0
    return {"lang": resolved, "face": face, "columns": UNIVERSAL_FACE_COLS, "L": L, "S": S, "c": c, "uid": chain, "numbers": numbers}

def gsp_place(Lsum: int, Ssum: int, c: int, K: int = REPLICA_COUNT, D: int = REPLICA_ROW_STEP, C: int | None = None, R: int = GRID_ROWS) -> dict:
    if C is None:
        C = UNIVERSAL_FACE_COLS
    start_row = ((int(Lsum) + int(Ssum) - 1) % R) + 1
    start_column = int(c) % C
    cells = []
    for k in range(K):
        row = ((start_row - 1 + k * D) % R) + 1
        column = (start_column + k) % C
        cells.append({"col": column, "row": row, "k": k})
    return {"start_row": start_row, "primary_cell": cells[0], "cells": cells, "columns": C}

def place_text(word: str, lang: str = "en", K: int = REPLICA_COUNT, D: int = REPLICA_ROW_STEP, R: int = GRID_ROWS) -> dict:
    marker = query_marker(word, lang)
    placement = gsp_place(marker["L"], marker["S"], marker["c"], K=K, D=D, C=marker["columns"], R=R)
    placement["marker"] = marker
    return placement

def elastic_cloud(L: int, S: int, c: int, radius: int = 1, first_letter_radius: int = 1, C: int | None = None, R: int = GRID_ROWS) -> list:
    if C is None:
        C = UNIVERSAL_FACE_COLS
    cloud = set()
    for dc in range(-first_letter_radius, first_letter_radius + 1):
        column = (int(c) + dc) % C
        for dL in range(-radius, radius + 1):
            for dS in range(-radius, radius + 1):
                row = ((int(L) + dL + int(S) + dS - 1) % R) + 1
                cloud.add((column, row))
    return [{"col": col, "row": row} for col, row in sorted(cloud)]
