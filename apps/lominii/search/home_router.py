from datetime import datetime, timedelta
"""LOMINII Home Feed: Hot News, Tailored News, Video Highlights & Career/Do-You-Know Insights."""
from __future__ import annotations
import os
import httpx
from fastapi import APIRouter, Depends, Header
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
import time
_NEWS_LAST_FETCH: dict[str, float] = {}
NEWS_PAID_TIER = os.getenv("GNEWS_PAID_TIER", "false").lower() == "true"
NEWS_FREE_COOLDOWN = int(os.getenv("NEWS_FREE_RATE_LIMIT_SECONDS", "300"))


def _identity_from_header(authorization: str | None) -> str:
    if not authorization or not authorization.lower().startswith("bearer "):
        return "guest"
    payload = validate_token(authorization.split(" ", 1)[1].strip())
    return str(payload.get("sub") or "guest") if payload else "guest"


async def _live_news_fallback(query_topic: str) -> list[dict]:
    """Live news: GNews first, then free RSS. Cooldown only after a SUCCESSFUL fetch."""
    import re
    from xml.etree import ElementTree as ET

    key = (query_topic or "general").strip().lower()[:80] or "general"
    now = time.monotonic()
    # Do not block retries after failures — only after we actually got articles
    last_ok = _NEWS_LAST_FETCH.get(f"ok:{key}", 0.0)
    if not NEWS_PAID_TIER and (now - last_ok) < NEWS_FREE_COOLDOWN and last_ok > 0:
        return []

    articles: list[dict] = []
    topic_map = {
        "hot": "breaking-news",
        "general": "nation",
        "technology": "technology",
        "science": "science",
        "business": "business",
        "sports": "sports",
        "world": "world",
        "entertainment": "entertainment",
        "health": "health",
    }
    g_topic = topic_map.get(key)

    async with httpx.AsyncClient(timeout=httpx.Timeout(12.0, connect=4.0), follow_redirects=True) as client:
        if GNEWS_API_KEY:
            try:
                if g_topic:
                    r = await client.get(
                        "https://gnews.io/api/v4/top-headlines",
                        params={
                            "topic": g_topic,
                            "lang": "en",
                            "country": "ng",
                            "max": 10,
                            "apikey": GNEWS_API_KEY,
                        },
                    )
                    # country+topic sometimes 400 — retry without country
                    if r.status_code >= 400:
                        r = await client.get(
                            "https://gnews.io/api/v4/top-headlines",
                            params={
                                "topic": g_topic,
                                "lang": "en",
                                "max": 10,
                                "apikey": GNEWS_API_KEY,
                            },
                        )
                else:
                    r = await client.get(
                        "https://gnews.io/api/v4/search",
                        params={
                            "q": re.sub(r"[^\w\s-]", " ", key)[:120].strip() or "news",
                            "lang": "en",
                            "max": 10,
                            "apikey": GNEWS_API_KEY,
                        },
                    )
                if r.status_code == 200:
                    for a in r.json().get("articles", [])[:10]:
                        if a.get("title") and a.get("url"):
                            src = a.get("source") or {}
                            articles.append({
                                "title": a["title"],
                                "url": a["url"],
                                "source": src.get("name", "GNews") if isinstance(src, dict) else str(src),
                                "published_at": a.get("publishedAt"),
                                "image": a.get("image"),
                            })
                else:
                    print(f"GNews home HTTP {r.status_code}: {r.text[:160]!r}")
            except Exception as exc:
                print(f"GNews home failed: {type(exc).__name__}: {exc}")

        # Key-free RSS fallback so home/news never stay empty
        if not articles:
            feeds = [
                "https://feeds.bbci.co.uk/news/rss.xml",
                "https://feeds.bbci.co.uk/news/technology/rss.xml",
                "https://www.theguardian.com/world/rss",
            ]
            if key in ("science",):
                feeds.insert(0, "https://feeds.bbci.co.uk/news/science_and_environment/rss.xml")
            if key in ("business",):
                feeds.insert(0, "https://feeds.bbci.co.uk/news/business/rss.xml")
            if key in ("sports", "sport"):
                feeds.insert(0, "https://feeds.bbci.co.uk/sport/rss.xml")
            if key in ("africa", "local", "nigeria", "nation", "general", "hot"):
                feeds.insert(0, "https://feeds.bbci.co.uk/news/world/africa/rss.xml")

            for feed_url in feeds:
                if len(articles) >= 12:
                    break
                try:
                    r = await client.get(feed_url)
                    if r.status_code != 200:
                        continue
                    root = ET.fromstring(r.text)
                    for item in root.findall(".//item"):
                        title_el = item.find("title")
                        link_el = item.find("link")
                        title = (title_el.text or "").strip() if title_el is not None else ""
                        link = (link_el.text or "").strip() if link_el is not None else ""
                        if not title or not link:
                            continue
                        articles.append({
                            "title": title[:300],
                            "url": link,
                            "source": "RSS",
                            "published_at": None,
                            "image": None,
                        })
                        if len(articles) >= 12:
                            break
                except Exception as exc:
                    print(f"RSS fallback failed {feed_url}: {type(exc).__name__}: {exc}")

        if not articles:
            try:
                web = await search_router._scrapingbee_search(client, f"{key} latest news")
                for w in web[:8]:
                    articles.append({
                        "title": w["title"],
                        "url": w["url"],
                        "source": w.get("source", "Live Web"),
                    })
            except Exception as exc:
                print(f"news web fallback failed: {exc}")

    if articles:
        _NEWS_LAST_FETCH[f"ok:{key}"] = time.monotonic()
        for art in articles[:5]:
            try:
                index_into_memory_grid(
                    url=art["url"],
                    title=art["title"],
                    content=art["title"],
                    language="en",
                    metadata={"source": "live_news"},
                )
            except Exception:
                pass
    return articles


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

HOT_TOPIC_SET = ("breaking-news", "nation", "world", "business", "technology", "sports", "science")
HOT_REFRESH_SECONDS = 180

@router.get("/api/news")
async def get_news(category: str = "general", authorization: str | None = Header(default=None), db: AsyncSession = Depends(get_db)):
    requested = (category or "general").strip().lower()[:50]
    identity = _identity_from_header(authorization)
    profile = get_user_adaptive_profile(identity)
    topics = list((profile.get("topics") or {}).keys())
    articles: list[dict] = []
    try:
        cached = (await db.execute(select(NewsCache).where(NewsCache.category == requested).limit(1))).scalar_one_or_none()
        # Production rule: news cache max 2 minutes — then live refresh
        cache_fresh = False
        if cached and isinstance(cached.articles, list) and cached.articles:
            ts = cached.cached_at
            if ts is not None:
                try:
                    naive = ts.replace(tzinfo=None) if getattr(ts, "tzinfo", None) else ts
                    age = datetime.utcnow() - naive
                    cache_fresh = age.total_seconds() < 120
                except Exception:
                    cache_fresh = False
            if cache_fresh:
                articles = list(cached.articles[:20])
            else:
                articles = []
                print(f"NewsCache stale for {requested!r} — live refresh")
        if not articles:
            q = select(NewsArticle).order_by(NewsArticle.published_at.desc())
            if requested not in ("general", "hot"):
                q = q.where(NewsArticle.category == requested)
            rows = (await db.execute(q.limit(20))).scalars().all()
            articles = [{"title": r.title, "url": r.url, "source": r.source, "published_at": r.published_at.isoformat() if r.published_at else None} for r in rows if r.title and r.url]
    except Exception:
        await db.rollback()

    if not articles:
        if requested in ("hot", "breaking"):
            # One headline per domain — not the same list as general
            seen_titles = set()
            for topic in HOT_TOPIC_SET:
                batch = await _live_news_fallback(topic if topic != "breaking-news" else "hot")
                for art in batch[:2]:
                    t = (art.get("title") or "").strip().lower()
                    if not t or t in seen_titles:
                        continue
                    seen_titles.add(t)
                    art = dict(art)
                    art["category_slide"] = topic
                    articles.append(art)
                    break  # 1 per category
            articles = articles[:20]
        else:
            topic_hint = requested if requested else "general"
            articles = await _live_news_fallback(topic_hint)

    for art in articles:
        low = str(art.get("title") or "").lower()
        hit = next((t for t in topics if len(t) >= 3 and t in low), "")
        art["context_note"] = f"Matched to your activity in {hit}" if hit else ("Trending headline" if requested == "hot" else "Verified briefing")

    if articles:
        try:
            row = (await db.execute(select(NewsCache).where(NewsCache.category == requested).limit(1))).scalar_one_or_none()
            if row is None:
                row = NewsCache(category=requested, articles=articles[:20])
                db.add(row)
            else:
                row.articles = articles[:20]
                row.cached_at = datetime.utcnow()
            await db.commit()
        except Exception:
            await db.rollback()
    return {"category": requested, "mastery_level": profile.get("mastery_level", "explorer"), "articles": articles[:20]}

@router.get("/api/home/insights")
async def get_home_insights(authorization: str | None = Header(default=None)):
    """Return tailored Career Insights, Do-You-Know facts, and Video topics from user searches/taps/media."""
    identity = _identity_from_header(authorization)
    profile = get_user_adaptive_profile(identity)
    topics = list((profile.get("topics") or {}).keys())
    focus = topics[0].title() if topics else "Technology & Research"
    secondary = topics[1].title() if len(topics) > 1 else "Digital Innovation"

    career_cards = [
        {"title": f"Career Path: {focus} Specialist", "summary": f"Build deep portfolio projects and research briefs around {focus} to unlock high-growth roles.", "query": f"{focus} career roadmap and skills"},
        {"title": f"Emerging Opportunity in {secondary}", "summary": f"Combine domain expertise with AI research workflows in {secondary} for global remote and local markets.", "query": f"high demand skills in {secondary} 2026"},
    ]
    do_you_know = [
        {"fact": f"Lominii indexes full documents, individual words, and character/symbol units across a 1,331-column universal grid for instant retrieval.", "query": "How search engine indexing works"},
        {"fact": f"Active research around '{focus}' compounds retention—exploring primary sources and counter-perspectives boosts mastery faster than passive headlines.", "query": f"Deep research overview of {focus}"},
    ]
    video_topics = [
        {"title": f"Deep Dive: {focus}", "tag": "Tailored Video", "query": f"{focus} explained documentary"},
        {"title": f"Breakthroughs in {secondary}", "tag": "Research & Tech", "query": f"{secondary} latest innovations"},
        {"title": "Global & Civic Briefings", "tag": "News Video", "query": "Nigeria and global tech economy analysis"},
    ]
    return {"ok": True, "mastery_level": profile.get("mastery_level", "explorer"), "career": career_cards, "do_you_know": do_you_know, "videos": video_topics}
