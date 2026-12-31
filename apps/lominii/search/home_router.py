from __future__ import annotations
"""LOMINII Home Feed: 10-Category Breaking Hot News, Tailored Capsules, Social Actions & Prayer Times."""
from datetime import datetime
import hashlib
import os
import re
import time
from xml.etree import ElementTree as ET

import httpx
from fastapi import APIRouter, Depends, Header
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from lominii_platform.ai.inference.click import get_user_adaptive_profile
from lominii_platform.auth import validate_token
from lominii_platform.database import get_db
from lominii_platform.ingest import index_into_memory_grid
from lominii_platform.models.search import NewsArticle, NewsCache, Search, Trending
from apps.lominii.search import router as search_router

router = APIRouter(tags=["Home"])
GNEWS_API_KEY = os.getenv("GNEWS_API_KEY", "").strip()
_NEWS_LAST_FETCH: dict[str, float] = {}
NEWS_PAID_TIER = os.getenv("GNEWS_PAID_TIER", "false").lower() == "true"
NEWS_FREE_COOLDOWN = int(os.getenv("NEWS_FREE_RATE_LIMIT_SECONDS", "180"))

_NEWS_SOCIAL: dict[str, dict] = {}
_USER_SAVED_NEWS: dict[str, list] = {}

_NOISE_RX = re.compile(
    r"(?:NEWSLETTERS?\s+Emailed\s+Daily[^.!?]*[.!?]?|Always\s+Free!|MY\s+FAVORITES|Add\s+Sports/Teams|"
    r"Subscribe\s+now|Sign\s+up\s+for\s+our\s+newsletter|Accept\s+all\s+cookies|Advertisement\s*\|?)",
    flags=re.IGNORECASE,
)

def _clean_text(val: str | None) -> str:
    return re.sub(r"\s+", " ", _NOISE_RX.sub(" ", val or "")).strip()

def _article_id(url: str, title: str) -> str:
    raw = f"{(url or '').strip()}|{(title or '').strip()}".encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:16]

def _identity_from_header(authorization: str | None) -> str:
    if not authorization or not authorization.lower().startswith("bearer "):
        return "guest"
    payload = validate_token(authorization.split(" ", 1)[1].strip())
    return str(payload.get("sub") or "guest") if payload else "guest"

_CATEGORY_RSS_AND_QUERY = {
    "hot":       (["https://bbci.co.uk", "https://bbci.co.uk"], "breaking world news"),
    "general":   (["https://bbci.co.uk", "https://bbci.co.uk"], "top headlines today"),
    "sports":    (["https://bbci.co.uk"], "sports headlines"),
    "soccer":    (["https://bbci.co.uk"], "football soccer transfer match news"),
    "movies":    (["https://bbci.co.uk"], "movies cinema film releases"),
    "music":     (["https://bbci.co.uk"], "music afrobeats album charts"),
    "nollywood": (["https://bbci.co.uk"], "Nollywood Nigerian movies cinema actors"),
    "hollywood": (["https://bbci.co.uk"], "Hollywood movies box office film"),
    "bollywood": (["https://bbci.co.uk"], "Bollywood Indian cinema movies"),
    "action":    (["https://bbci.co.uk"], "action movies blockbuster stunts thriller"),
    "growth":    (["https://bbci.co.uk"], "economic growth startups innovation productivity"),
    "health":    (["https://bbci.co.uk"], "health medicine wellness public health"),
    "crisis":    (["https://bbci.co.uk"], "humanitarian crisis emergency conflict relief"),
    "africa":    (["https://bbci.co.uk"], "Africa Nigeria economy politics innovation"),
    "diaspora":  (["https://bbci.co.uk"], "African diaspora Nigerians abroad global community"),
    "islam":     (["https://aljazeera.com"], "Islam Muslim Ummah Ramadan Hajj Islamic world"),
}

_NON_ISLAM_RELIGION_RX = re.compile(
    r"\b(church|bishop|pope|vatican|christian|christians|pastor|cathedral|hindu|temple|buddhist|synagogue|rabbi)\b",
    flags=re.IGNORECASE,
)

def _filter_islamic_only(articles: list) -> list:
    return [a for a in articles if not _NON_ISLAM_RELIGION_RX.search(str(a.get("title") or ""))]

async def _live_news_fallback(query_topic: str) -> list:
    key = (query_topic or "general").strip().lower()[:60] or "general"
    now = time.monotonic()
    last_ok = _NEWS_LAST_FETCH.get(f"ok:{key}", 0.0)
    if not NEWS_PAID_TIER and (now - last_ok) < NEWS_FREE_COOLDOWN and last_ok > 0:
        return []

    articles = []
    feeds, search_q = _CATEGORY_RSS_AND_QUERY.get(key, (["https://bbci.co.uk"], f"{key} latest news"))

    async with httpx.AsyncClient(timeout=httpx.Timeout(10.0, connect=4.0), follow_redirects=True) as client:
        if GNEWS_API_KEY:
            try:
                r = await client.get(
                    "https://gnews.io",
                    params={"q": search_q[:100], "lang": "en", "max": 12, "apikey": GNEWS_API_KEY},
                )
                if r.status_code == 200:
                    for a in r.json().get("articles", [])[:12]:
                        if a.get("title") and a.get("url"):
                            src = a.get("source") or {}
                            articles.append({
                                "title": _clean_text(a["title"]),
                                "url": a["url"],
                                "source": src.get("name", "GNews") if isinstance(src, dict) else str(src),
                                "published_at": a.get("publishedAt"),
                                "image": a.get("image"),
                            })
            except Exception:
                pass

        if not articles:
            for feed_url in feeds:
                if len(articles) >= 14:
                    break
                try:
                    r = await client.get(feed_url)
                    if r.status_code != 200:
                        continue
                    root = ET.fromstring(r.text)
                    for item in root.findall(".//item"):
                        title_el = item.find("title")
                        link_el = item.find("link")
                        pub_el = item.find("pubDate")
                        title = _clean_text(title_el.text if title_el is not None else "")
                        link = (link_el.text or "").strip() if link_el is not None else ""
                        if not title or not link:
                            continue
                        thumb = ""
                        for child in item:
                            if child.tag.endswith("thumbnail") or child.tag.endswith("content"):
                                thumb = child.attrib.get("url") or thumb
                        articles.append({
                            "title": title[:280],
                            "url": link,
                            "source": "Al Jazeera" if "aljazeera" in feed_url else "BBC News",
                            "published_at": (pub_el.text or "").strip() if pub_el is not None else None,
                            "image": thumb or None,
                        })
                        if len(articles) >= 14:
                            break
                except Exception:
                    pass

        if not articles or key in ("nollywood", "bollywood", "action", "diaspora", "islam", "growth", "crisis"):
            try:
                web = await search_router._scrapingbee_search(client, search_q)
                for w in web[:8]:
                    articles.append({
                        "title": _clean_text(w.get("title") or ""),
                        "url": w.get("url") or "",
                        "source": w.get("source", "Live Web"),
                        "published_at": None,
                        "image": None,
                    })
            except Exception:
                pass

    if key == "islam":
        articles = _filter_islamic_only(articles)

    deduped = []
    seen = set()
    for a in articles:
        u = a.get("url") or ""
        t = (a.get("title") or "").lower()
        if not u or not t or t in seen:
            continue
        seen.add(t)
        a["article_id"] = _article_id(u, a["title"])
        deduped.append(a)

    if deduped:
        _NEWS_LAST_FETCH[f"ok:{key}"] = time.monotonic()
        for art in deduped[:4]:
            try:
                index_into_memory_grid(url=art["url"], title=art["title"], content=art["title"], language="en", metadata={"source": "live_news", "category": key})
            except Exception:
                pass
    return deduped

@router.get("/api/trending")
async def get_trending(db: AsyncSession = Depends(get_db)):
    try:
        rows = (await db.execute(select(Trending.query).where(Trending.query.is_not(None)).order_by(Trending.count.desc(), Trending.updated_at.desc()).limit(10))).scalars().all()
        if rows:
            return list(dict.fromkeys(str(i) for i in rows if str(i).strip()))
        derived = (await db.execute(select(Search.query, func.count(Search.id)).where(Search.query.is_not(None)).group_by(Search.query).order_by(func.count(Search.id).desc()).limit(10))).all()
        return [str(r[0]) for r in derived if r[0]]
    except Exception:
        await db.rollback()
        return []

HOT_TOPIC_SET = ("africa", "world", "sports", "soccer", "health", "growth", "crisis", "movies", "music", "islam")

@router.get("/api/news")
async def get_news(category: str = "general", authorization: str | None = Header(default=None), db: AsyncSession = Depends(get_db)):
    requested = (category or "general").strip().lower()[:50]
    identity = _identity_from_header(authorization)
    profile = get_user_adaptive_profile(identity)
    topics = list((profile.get("topics") or {}).keys())
    articles = []

    try:
        cached = (await db.execute(select(NewsCache).where(NewsCache.category == requested).limit(1))).scalar_one_or_none()
        if cached and isinstance(cached.articles, list) and cached.articles and cached.cached_at is not None:
            naive = cached.cached_at.replace(tzinfo=None) if getattr(cached.cached_at, "tzinfo", None) else cached.cached_at
            if (datetime.utcnow() - naive).total_seconds() < 120:
                articles = list(cached.articles[:20])
    except Exception:
        await db.rollback()

    if not articles:
        if requested in ("hot", "breaking"):
            seen_titles = set()
            for topic in HOT_TOPIC_SET:
                batch = await _live_news_fallback(topic)
                for art in batch[:3]:
                    t = (art.get("title") or "").strip().lower()
                    if not t or t in seen_titles:
                        continue
                    seen_titles.add(t)
                    item = dict(art)
                    item["category_slide"] = topic.upper()
                    articles.append(item)
                    break
            articles = articles[:10]
        else:
            articles = await _live_news_fallback(requested or "general")

    if requested == "islam":
        articles = _filter_islamic_only(articles)

    for art in articles:
        art["title"] = _clean_text(art.get("title") or "")
        art.setdefault("article_id", _article_id(art.get("url") or "", art["title"]))
        social = _NEWS_SOCIAL.get(art["article_id"], {"likes": 0, "fires": 0, "comments": []})
        art["reactions"] = {"like": social.get("likes", 0), "fire": social.get("fires", 0)}
        art["comments"] = list(social.get("comments", []))
        low = art["title"].lower()
        hit = next((t for t in topics if len(t) >= 3 and t in low), "")
        art["context_note"] = (
            f"Breaking · {art['category_slide']}"
            if art.get("category_slide")
            else (f"Matched to {hit}" if hit else f"{requested.title()} briefing")
        )

    if articles:
        try:
            row = (await db.execute(select(NewsCache).where(NewsCache.category == requested).limit(1))).scalar_one_or_none()
            if row is None:
                db.add(NewsCache(category=requested, articles=articles[:20]))
            else:
                row.articles = articles[:20]
                row.cached_at = datetime.utcnow()
            await db.commit()
        except Exception:
            await db.rollback()
    return {"category": requested, "mastery_level": profile.get("mastery_level", "explorer"), "articles": articles[:20]}

class NewsReactReq(BaseModel):
    article_id: str = Field(min_length=4, max_length=64)
    kind: str = Field(default="like")

class NewsCommentReq(BaseModel):
    article_id: str = Field(min_length=4, max_length=64)
    text: str = Field(min_length=1, max_length=400)
    author: str = Field(default="Reader", max_length=60)

class NewsReplyReq(BaseModel):
    article_id: str = Field(min_length=4, max_length=64)
    comment_id: str = Field(min_length=4, max_length=64)
    text: str = Field(min_length=1, max_length=400)
    author: str = Field(default="Reader", max_length=60)

class NewsSaveReq(BaseModel):
    article_id: str = Field(min_length=4, max_length=64)
    title: str = Field(min_length=1, max_length=300)
    url: str = Field(min_length=4, max_length=600)

@router.post("/api/news/react")
async def react_to_news(body: NewsReactReq):
    bucket = _NEWS_SOCIAL.setdefault(body.article_id, {"likes": 0, "fires": 0, "comments": []})
    if body.kind == "fire":
        bucket["fires"] += 1
    else:
        bucket["likes"] += 1
    return {"ok": True, "article_id": body.article_id, "reactions": {"like": bucket["likes"], "fire": bucket["fires"]}}

@router.post("/api/news/comment")
async def comment_on_news(body: NewsCommentReq):
    bucket = _NEWS_SOCIAL.setdefault(body.article_id, {"likes": 0, "fires": 0, "comments": []})
    cid = hashlib.sha256(f"{body.article_id}:{time.time()}".encode()).hexdigest()[:10]
    entry = {"id": cid, "author": body.author.strip() or "Reader", "text": body.text.strip(), "replies": []}
    bucket["comments"].append(entry)
    return {"ok": True, "article_id": body.article_id, "comments": bucket["comments"]}

@router.post("/api/news/reply")
async def reply_to_news_comment(body: NewsReplyReq):
    bucket = _NEWS_SOCIAL.setdefault(body.article_id, {"likes": 0, "fires": 0, "comments": []})
    for c in bucket["comments"]:
        if c["id"] == body.comment_id:
            c.setdefault("replies", []).append({"author": body.author.strip() or "Reader", "text": body.text.strip()})
            break
    return {"ok": True, "article_id": body.article_id, "comments": bucket["comments"]}

@router.post("/api/news/save")
async def save_news_article(body: NewsSaveReq, authorization: str | None = Header(default=None)):
    uid = _identity_from_header(authorization)
    saved = _USER_SAVED_NEWS.setdefault(uid, [])
    if not any(s["article_id"] == body.article_id for s in saved):
        saved.append({"article_id": body.article_id, "title": body.title, "url": body.url})
    try:
        index_into_memory_grid(url=body.url, title=body.title, content=body.title, language="en", metadata={"source": "saved_news", "user": uid})
    except Exception:
        pass
    return {"ok": True, "saved_count": len(saved), "saved": saved}

@router.get("/api/home/prayer-times")
async def get_home_prayer_times(city: str = "Port Harcourt", country: str = "Nigeria"):
    """Fetch daily Islamic prayer times for the user's location with reliable fallback."""
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(5.0, connect=2.5)) as c:
            r = await c.get(
                "https://aladhan.com",
                params={"city": city, "country": country, "method": 3},
            )
            if r.status_code == 200:
                timings = ((r.json().get("data") or {}).get("timings") or {})
                if timings.get("Fajr"):
                    return {
                        "ok": True,
                        "city": city,
                        "country": country,
                        "timings": {
                            "Fajr": timings.get("Fajr"),
                            "Dhuhr": timings.get("Dhuhr"),
                            "Asr": timings.get("Asr"),
                            "Maghrib": timings.get("Maghrib"),
                            "Isha": timings.get("Isha"),
                        },
                    }
    except Exception:
        pass
    return {
        "ok": True,
        "city": city,
        "country": country,
        "timings": {"Fajr": "05:24", "Dhuhr": "12:38", "Asr": "15:56", "Maghrib": "18:36", "Isha": "19:46"},
    }

@router.get("/api/home/insights")
async def get_home_insights(authorization: str | None = Header(default=None)):
    identity = _identity_from_header(authorization)
    profile = get_user_adaptive_profile(identity)
    topics = list((profile.get("topics") or {}).keys())
    focus = topics[0].title() if topics else "Technology & Research"
    secondary = topics[1].title() if len(topics) > 1 else "Digital Innovation"

    return {
        "ok": True,
        "mastery_level": profile.get("mastery_level", "explorer"),
        "career": [
            {"title": f"Career Path: {focus} Specialist", "summary": f"Build deep portfolio projects around {focus} to unlock high-growth roles.", "query": f"{focus} career roadmap and skills"},
            {"title": f"Emerging Opportunity in {secondary}", "summary": f"Combine domain expertise with AI research workflows in {secondary}.", "query": f"high demand skills in {secondary} 2026"},
        ],
        "do_you_know": [
            {"fact": "Lominii indexes full documents, words, and character units across a 1,331-column universal grid for instant retrieval.", "query": "How search engine indexing works"},
            {"fact": f"Active research around '{focus}' compounds retention faster than passive headlines.", "query": f"Deep research overview of {focus}"},
        ],
        "videos": [
            {"title": f"Deep Dive: {focus}", "tag": "Tailored Video", "query": f"{focus} explained documentary"},
            {"title": f"Breakthroughs in {secondary}", "tag": "Research & Tech", "query": f"{secondary} latest innovations"},
            {"title": "Global & Civic Briefings", "tag": "News Video", "query": "Nigeria and global tech economy analysis"},
        ],
    }
