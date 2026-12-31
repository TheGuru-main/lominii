"""
LOMINII Lexical-Semantic & Consensus Matching Engine.

Implements three complementary mathematical matching & consensus formulas:
  1. Cosine Vector Similarity (damped TF + character trigrams)
  2. IDF-Weighted Jaccard Token Consensus (suppresses stop-words, boosts core entities)
  3. Multi-Signal Reciprocal Rank Consensus (fuses title, body, subject anchor & rank)
"""
from __future__ import annotations

import math
import re
import unicodedata
from collections import Counter

_TOKEN_RE = re.compile(r"[^\W_]+", flags=re.UNICODE)
_MAX_TEXT_CHARS = 24000

_STOP_WORDS = {
    "the", "is", "are", "was", "were", "be", "been", "being", "a", "an", "and",
    "or", "but", "in", "on", "at", "to", "for", "of", "with", "by", "from",
    "where", "what", "who", "whom", "whose", "which", "when", "why", "how",
    "located", "define", "definition", "meaning", "explain", "tell", "me",
    "about", "today", "now", "does", "do", "did", "can", "could", "would",
}


def _normalise(value: str) -> str:
    return unicodedata.normalize("NFC", value or "").casefold().strip()


def _tokens(value: str) -> list[str]:
    return _TOKEN_RE.findall(_normalise(value))


def core_subject_tokens(value: str) -> list[str]:
    """Extract high-signal non-stopword tokens representing the core entity/topic."""
    toks = [t for t in _tokens(value) if len(t) >= 2 and t not in _STOP_WORDS]
    return toks if toks else [t for t in _tokens(value) if len(t) >= 2]


def _features(value: str) -> Counter:
    text = _normalise(value)
    tokens = _tokens(text)
    features = Counter()

    for token in tokens:
        if len(token) < 2:
            continue
        weight = 0.25 if token in _STOP_WORDS else 1.25
        features[f"w:{token}"] += weight

    for token in tokens:
        if len(token) < 3 or token in _STOP_WORDS:
            continue
        padded = f"  {token}  "
        grams = {padded[i:i + 3] for i in range(len(padded) - 2)}
        for gram in grams:
            features[f"c:{gram}"] += 0.25

    return features


def cosine_vector_score(left: Counter, right: Counter) -> float:
    """Formula 1: L2-normalized sparse vector cosine similarity."""
    if not left or not right:
        return 0.0
    left_norm = math.sqrt(sum(v * v for v in left.values()))
    right_norm = math.sqrt(sum(v * v for v in right.values()))
    if not left_norm or not right_norm:
        return 0.0
    dot = sum(v * right.get(k, 0.0) for k, v in left.items())
    return max(0.0, min(1.0, dot / (left_norm * right_norm)))


def jaccard_idf_consensus(query: str, target_text: str) -> float:
    """Formula 2: IDF-weighted Jaccard overlap prioritizing rare core entity terms."""
    q_core = set(core_subject_tokens(query))
    d_core = set(core_subject_tokens(target_text))
    if not q_core or not d_core:
        return 0.0

    def _term_idf(tok: str) -> float:
        # Longer, specific entity tokens carry higher self-information weight
        return 1.0 + math.log1p(max(0, len(tok) - 2))

    inter = q_core.intersection(d_core)
    union = q_core.union(d_core)
    num = sum(_term_idf(t) for t in inter)
    den = sum(_term_idf(t) for t in union)
    return max(0.0, min(1.0, num / den)) if den > 0 else 0.0


def consensus_rank_score(
    *,
    cosine_sim: float,
    jaccard_sim: float,
    title_sim: float,
    rank_position: int = 1,
    exact_subject_hit: bool = False,
) -> float:
    """Formula 3: Multi-signal Reciprocal Rank & Field Consensus score."""
    rrf = 1.0 / (1.0 + max(0, rank_position - 1) * 0.35)
    anchor_bonus = 0.15 if exact_subject_hit else 0.0
    raw = (
        (0.35 * cosine_sim)
        + (0.30 * jaccard_sim)
        + (0.20 * title_sim)
        + (0.15 * rrf)
        + anchor_bonus
    )
    return round(max(0.0, min(1.0, raw)), 6)


def relevance(
    query: str,
    title: str | None,
    content: str | None,
    language: str = "en",
    rank_position: int = 1,
) -> dict:
    """Unified semantic + consensus relevance score across all LOMINII retrieval lanes."""
    del language
    query_features = _features(query)
    if not query_features:
        return {
            "score": 0.0,
            "body_score": 0.0,
            "title_score": 0.0,
            "jaccard_score": 0.0,
            "consensus_score": 0.0,
            "matched_terms": [],
        }

    title_text = (title or "")[:4000]
    body_text = (content or "")[:_MAX_TEXT_CHARS]

    title_features = _features(title_text)
    body_features = _features(body_text)

    body_score = cosine_vector_score(query_features, body_features)
    title_score = cosine_vector_score(query_features, title_features)
    cosine_sim = (body_score * 0.60) + (title_score * 0.40) if title_features else body_score

    jaccard_sim = jaccard_idf_consensus(query, f"{title_text} {body_text[:2000]}")
    subject_phrase = " ".join(core_subject_tokens(query))
    exact_hit = bool(subject_phrase and subject_phrase in _normalise(title_text))

    final_score = consensus_rank_score(
        cosine_sim=cosine_sim,
        jaccard_sim=jaccard_sim,
        title_sim=title_score,
        rank_position=rank_position,
        exact_subject_hit=exact_hit,
    )

    q_terms = set(core_subject_tokens(query))
    d_terms = set(_tokens(f"{title_text} {body_text}"))
    matched_terms = sorted(q_terms.intersection(d_terms))

    return {
        "score": final_score,
        "body_score": round(body_score, 6),
        "title_score": round(title_score, 6),
        "jaccard_score": round(jaccard_sim, 6),
        "consensus_score": final_score,
        "matched_terms": matched_terms[:20],
    }
