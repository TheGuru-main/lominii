"""One word splitter for training and prompts.

token_word reads normalized, then original, then token, then stem. split_words runs the
tokenizer and returns the words in that order. Build and encode paths must both use these.
"""

from __future__ import annotations

from lominii_platform.tokenizer import tokenize as _tokenize


def token_word(token) -> str:
    if not isinstance(token, dict):
        return str(token or "").strip()
    for key in ("normalized", "original", "token", "stem"):
        value = token.get(key)
        if value and str(value).strip():
            return str(value).strip()
    return ""


def split_words(text, lang: str = "en") -> list:
    try:
        tokens = _tokenize(str(text or ""), lang) or []
    except Exception:
        return []
    return [w for w in (token_word(t) for t in tokens) if w]
