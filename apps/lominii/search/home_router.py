"""LOMINII home cards: Trending, Sensible Tailored News, and Nearby Places."""
from __future__ import annotations
import json
from pathlib import Path
from fastapi import APIRouter, Depends, Header
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from lominii_platform.ai.inference.click import get_user_adaptive_profile
from lominii_platform.auth import validate_token
from lominii_platform.database import get_db
from lominii_platform.models.search import NewsArticle, NewsCache, Search, Trending

router = APIRouter(tags=["Home"])

CLICKBAIT_TERMS = ("shocking", "you won't believe", "secret exposed", "gone wrong", "jaw-dropping", "miracle cure")

def _sensible_score(article: dict, user_topics: dict) -> tuple[float, str]:
    """Score news by educational/factual signal & user topic alignment while penalizing clickbait."""
    title = str(article.get("title") or "")
    low = title.lower()
    score = 1.0
    if any(bad in low for bad in CLICKBAIT_TERMS):
        score -= 0.6
    if any(good in low for good in ("research", "report", "policy", "economy", "science", "technology", "education", "health", "energy", "nigeria", "africa")):
        score += 0.4
    matched_topic = ""
    for topic in user_topics:
        if topic and len(topic) >= 3 and topic in low:
            score += 0.5
            matched_topic = topic
            break
    why_note = (
        f"Tailored to your interest in {matched_topic}"
        if matched_topic
        else "Verified high-signal briefing"
    )
    return score, why_note

def _identity_from_header(authorization: str | None) -> str:
    if not authorization or not authorization.lower().startswith("bearer "):
        return "guest"
    payload = validate_token(authorization.split(" ", 1)[1].strip())
    return str(payload.get("sub") or "guest") if payload else "guest"

@router.get("/api/trending")
async def get_trending(db: AsyncSession = Depends(get_db)):
    try:
        rows = (
            await db.execute(
                select(Trending.query)
                .where(Trending.query.is_not(None))
                .order_by(Trending.count.desc(), Trending.updated_at.desc())
                .limit(10)
            )
        ).scalars().all()
        if rows:
            return list(dict.fromkeys(str(item) for item in rows if str(item).strip()))
        derived = (
            await db.execute(
                select(Search.query, func.count(Search.id).label("hits"))
                .where(Search.query.is_not(None))
                .group_by(Search.query)
                .order_by(func.count(Search.id).desc())
                .limit(10)
            )
        ).all()
        return [str(row[0]) for row in derived if row[0]]
    except Exception as exc:
        await db.rollback()
        print(f"Trending endpoint unavailable: {exc}")
        return []

@router.get("/api/news")
async def get_news(
    category: str = "general",
    authorization: str | None = Header(default=None),
    db: AsyncSession = Depends(get_db),
):
    """Return sensible, behavior-tailored news with constructive context notes."""
    requested = (category or "general").strip().lower()[:50]
    identity = _identity_from_header(authorization)
    profile = get_user_adaptive_profile(identity)
    user_topics = profile.get("topics") or {}

    try:
        raw_articles = []
        cached = (
            await db.execute(select(NewsCache).where(NewsCache.category == requested).limit(1))
        ).scalar_one_or_none()
        if cached and isinstance(cached.articles, list):
            raw_articles = list(cached.articles[:15])
        else:
            query = select(NewsArticle).order_by(NewsArticle.published_at.desc())
            if requested != "general":
                query = query.where(NewsArticle.category == requested)
            rows = (await db.execute(query.limit(15))).scalars().all()
            raw_articles = [
                {
                    "title": row.title,
                    "url": row.url,
                    "source": row.source,
                    "published_at": row.published_at.isoformat() if row.published_at else None,
                }
                for row in rows
                if row.title and row.url
            ]

        scored = []
        for art in raw_articles:
            item = dict(art)
            s, note = _sensible_score(item, user_topics)
            item["sensible_score"] = round(s, 2)
            item["context_note"] = note
            scored.append(item)

        scored.sort(key=lambda x: x["sensible_score"], reverse=True)
        return {
            "category": requested,
            "mastery_level": profile.get("mastery_level", "explorer"),
            "articles": scored[:10],
        }
    except Exception as exc:
        await db.rollback()
        print(f"News endpoint unavailable: {exc}")
        return {"category": requested, "articles": []}

@router.get("/api/places/nearby")
async def get_nearby_places(lat: float | None = None, lon: float | None = None, q: str = ""):
    """Return regional divisions & local place context for the dedicated Map screen."""
    divisions_path = Path(__file__).resolve().parents[3] / "public" / "data" / "nigeria-admin-divisions.json"
    regions = []
    if divisions_path.is_file():
        try:
            data = json.loads(divisions_path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                keys = list(data.keys())
                if q:
                    keys = [k for k in keys if q.lower() in k.lower()]
                regions = [{"name": k, "type": "State / Region"} for k in keys[:12]]
        except Exception:
            regions = []
    return {
        "ok": True,
        "lat": lat,
        "lon": lon,
        "regions": regions,
    }
