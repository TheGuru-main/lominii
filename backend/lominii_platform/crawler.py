"""
Web Crawler Service (Platform Layer)

Deterministic URL placement + graph construction.
Enabled only when CRAWLER_ENABLED=true.
"""

import os
import hashlib
import ipaddress
import socket
import re

import httpx

from urllib.parse import (
    urljoin,
    urlparse,
    urldefrag,
)

from .gsp import gsp_place


CRAWLER_ENABLED = (
    os.getenv("CRAWLER_ENABLED", "false").lower() == "true"
)

CRAWLER_DEPTH = int(os.getenv("CRAWLER_DEPTH", "2"))
CRAWLER_MAX_PAGES = int(os.getenv("CRAWLER_MAX_PAGES", "500"))
# Stop expanding crawl when stored page text reaches this budget (\~250MB default).
CRAWLER_TEXT_BUDGET_BYTES = int(os.getenv("CRAWLER_TEXT_BUDGET_BYTES", str(250 * 1024 * 1024)))

HTTP_FETCH_TIMEOUT_SECONDS = float(os.getenv("HTTP_FETCH_TIMEOUT_SECONDS", "10"))
HTTP_FETCH_MAX_REDIRECTS = int(os.getenv("HTTP_FETCH_MAX_REDIRECTS", "5"))
HTTP_FETCH_MAX_BYTES = int(os.getenv("HTTP_FETCH_MAX_BYTES", "2000000"))
HTTP_FETCH_MAX_LINKS = int(os.getenv("HTTP_FETCH_MAX_LINKS", "100"))
HTTP_FETCH_USER_AGENT = os.getenv("HTTP_FETCH_USER_AGENT", "LOMINII-Crawler/1.0")

CRAWLER_K = 250
CRAWLER_D = 8
CRAWLER_C = 26
CRAWLER_R = 64


# ==========================================================
# URL NORMALIZATION
# ==========================================================

def normalize_url(url: str) -> str:
    """
    Normalize a URL before storing.
    """

    url, _ = urldefrag(url)

    parsed = urlparse(url)

    if parsed.scheme not in ("http", "https"):
        return ""

    normalized = parsed._replace(fragment="").geturl()

    return normalized.rstrip("/")


# ==========================================================
# PAGE PLACEMENT
# ==========================================================

async def crawl_url(url: str, depth: int = 0) -> dict:
    """
    Build crawler metadata for a page.
    """

    if not CRAWLER_ENABLED:
        return None

    url = normalize_url(url)

    if not url:
        return None

    domain = urlparse(url).netloc

    first_letter = domain[0].lower() if domain else "a"

    c = (
        ord(first_letter) - 97
        if "a" <= first_letter <= "z"
        else 0
    )

    L = len(url)

    S = (
        int(
            hashlib.sha256(url.encode()).hexdigest()[:8],
            16,
        )
        % 1_000_000
    )

    placement = gsp_place(
        L,
        S,
        c,
        K=CRAWLER_K,
        D=CRAWLER_D,
        C=CRAWLER_C,
        R=CRAWLER_R,
    )

    primary = placement["primary_cell"]

    return {
        "url": url,
        "domain": domain,
        "cell": primary,
        "cell_key": f"{primary['col']},{primary['row']}",
        "L": L,
        "S": S,
        "c": c,

        # Graph metadata
        "hash": hashlib.sha256(url.encode()).hexdigest(),
        "pagerank": 0.0,
        "outgoing_links": [],
        "incoming_links": [],
        "crawl_depth": depth,
    }


# ==========================================================
# FETCH + LINK EXTRACTION
# ==========================================================


def is_safe_public_url(url: str) -> bool:
    """Reject unsupported URLs and hosts resolving to non-public IPs."""
    try:
        parsed = urlparse(url)
        if parsed.scheme not in ("http", "https"):
            return False
        if not parsed.hostname or parsed.username or parsed.password:
            return False
        if parsed.port is not None:
            expected_port = 443 if parsed.scheme == "https" else 80
            if parsed.port != expected_port:
                return False

        host = parsed.hostname.rstrip(".").lower()
        if host == "localhost" or host.endswith(".localhost"):
            return False
        if host.endswith(".local"):
            return False

        try:
            addresses = [ipaddress.ip_address(host)]
        except ValueError:
            addresses = [
                ipaddress.ip_address(item[4][0])
                for item in socket.getaddrinfo(
                    host, parsed.port or (443 if parsed.scheme == "https" else 80),
                    type=socket.SOCK_STREAM,
                )
            ]

        return bool(addresses) and all(ip.is_global for ip in addresses)
    except (ValueError, OSError, socket.gaierror):
        return False


async def fetch_and_parse(url: str):
    """Fetch bounded HTML, checking each redirect before following it."""
    url = normalize_url(url)
    if not url or not is_safe_public_url(url):
        return None, []

    original_host = urlparse(url).hostname.lower()
    current = url

    try:
        async with httpx.AsyncClient(
            follow_redirects=False,
            timeout=HTTP_FETCH_TIMEOUT_SECONDS,
            headers={"User-Agent": HTTP_FETCH_USER_AGENT},
        ) as client:
            for _ in range(max(0, HTTP_FETCH_MAX_REDIRECTS) + 1):
                if not is_safe_public_url(current):
                    return None, []

                parsed_current = urlparse(current)
                if parsed_current.hostname.lower() != original_host:
                    return None, []

                async with client.stream("GET", current) as response:
                    if response.status_code in (301, 302, 303, 307, 308):
                        location = response.headers.get("location")
                        if not location:
                            return None, []
                        target = normalize_url(urljoin(current, location))
                        if not target:
                            return None, []
                        if urlparse(target).hostname.lower() != original_host:
                            return None, []
                        if not is_safe_public_url(target):
                            return None, []
                        current = target
                        continue

                    response.raise_for_status()

                    content_type = response.headers.get(
                        "content-type", ""
                    ).lower()
                    if content_type and not (
                        "text/html" in content_type
                        or "application/xhtml+xml" in content_type
                    ):
                        return None, []

                    length = response.headers.get("content-length")
                    if length:
                        try:
                            if int(length) > HTTP_FETCH_MAX_BYTES:
                                return None, []
                        except ValueError:
                            pass

                    chunks = []
                    total = 0
                    async for chunk in response.aiter_bytes():
                        total += len(chunk)
                        if total > HTTP_FETCH_MAX_BYTES:
                            return None, []
                        chunks.append(chunk)

                    encoding = response.encoding or "utf-8"
                    html = b"".join(chunks).decode(
                        encoding, errors="replace"
                    )
                    break
            else:
                return None, []

        hrefs = re.findall(
            r"""href\s*=\s*["']?([^"' >]+)""",
            html,
            flags=re.IGNORECASE,
        )

        links = []
        for href in hrefs:
            if href.lower().startswith(
                ("mailto:", "javascript:", "tel:", "data:")
            ):
                continue
            absolute = normalize_url(urljoin(current, href))
            if absolute:
                links.append(absolute)

        links = list(dict.fromkeys(links))
        return html, links[:max(0, HTTP_FETCH_MAX_LINKS)]

    except Exception:
        return None, []


# ==========================================================
# GRAPH BUILDER
# ==========================================================

def build_graph(crawled_pages: list[dict]) -> dict:
    """
    Build PageRank graph.

    Returns:

    {
        page_url: [linked_page1, linked_page2]
    }
    """

    graph = {}

    for page in crawled_pages:

        graph[page["url"]] = page.get(
            "outgoing_links",
            [],
        )

    return graph

import asyncio
from collections import deque
from datetime import datetime, timedelta

DAILY_RECRAWL_HOURS = 24
CACHE_PURGE_DAYS = 14

def _extract_title_and_text(html_doc: str) -> tuple[str, str]:
    title_m = re.search(r"<title[^>]*>(.*?)</title>", html_doc or "", flags=re.IGNORECASE | re.DOTALL)
    title = re.sub(r"\s+", " ", title_m.group(1)).strip() if title_m else ""
    cleaned = re.sub(r"<(script|style|nav|footer|header|noscript)[^>]*>.*?</\1>", " ", html_doc or "", flags=re.IGNORECASE | re.DOTALL)
    text_only = re.sub(r"<[^>]+>", " ", cleaned)
    text_only = re.sub(r"\s+", " ", text_only).strip()
    return title[:300], text_only[:40000]

async def _collect_external_urls_and_prune_cache(db) -> list[str]:
    from sqlalchemy import delete, select
    from lominii_platform.models.crawler import CrawlerPage
    from lominii_platform.models.search import NewsArticle, NewsCache, SearchCache

    urls: list[str] = []
    daily_cutoff = datetime.utcnow() - timedelta(hours=DAILY_RECRAWL_HOURS)
    cache_cutoff = datetime.utcnow() - timedelta(days=CACHE_PURGE_DAYS)

    # 1. Delete stale cache entries older than 2 weeks (14 days) so fresh data replaces them
    await db.execute(delete(SearchCache).where(SearchCache.cached_at < cache_cutoff))
    await db.execute(delete(NewsCache).where(NewsCache.cached_at < cache_cutoff))

    # 2. Daily recrawl of already-indexed pages older than 24h
    for u in (await db.execute(select(CrawlerPage.url).where(CrawlerPage.last_crawled < daily_cutoff).order_by(CrawlerPage.last_crawled.asc()).limit(25))).scalars().all():
        if u:
            urls.append(u)

    # 3. All external links from NewsArticle, NewsCache, SearchCache, and outbound links
    for u in (await db.execute(select(NewsArticle.url).order_by(NewsArticle.id.desc()).limit(50))).scalars().all():
        if u:
            urls.append(u)
    for arts in (await db.execute(select(NewsCache.articles).limit(20))).scalars().all():
        for a in (arts or []):
            if isinstance(a, dict) and a.get("url"):
                urls.append(a["url"])
    for res in (await db.execute(select(SearchCache.result).order_by(SearchCache.cached_at.desc()).limit(30))).scalars().all():
        if isinstance(res, dict):
            for bucket in ("web_results", "news", "wikipedia", "crawler_results"):
                for item in (res.get(bucket) or []):
                    if isinstance(item, dict) and item.get("url"):
                        urls.append(item["url"])
    for links in (await db.execute(select(CrawlerPage.out_links).order_by(CrawlerPage.last_crawled.desc()).limit(30))).scalars().all():
        for lk in (links or [])[:8]:
            if lk:
                urls.append(lk)

    return list(dict.fromkeys(urls))


async def _stored_crawl_text_bytes(db) -> int:
    """Approximate total stored crawl text size (Postgres content lengths)."""
    from sqlalchemy import func, select
    from lominii_platform.models.crawler import CrawlerPage
    try:
        total = (
            await db.execute(
                select(func.coalesce(func.sum(func.length(CrawlerPage.content)), 0))
            )
        ).scalar()
        return int(total or 0)
    except Exception:
        return 0


async def seed_first_party_pages(db) -> int:
    """Ingest first-party live URLs with metadata (works for API/SPA shells)."""
    from lominii_platform.site_seeds import SITE_SEEDS, metadata_document
    from lominii_platform.ingest import ingest_page
    n = 0
    for seed in SITE_SEEDS:
        url = normalize_url(seed.get("url") or "")
        # First-party list is trusted; skip public-IP DNS gate (fails on some hosts)
        if not url or not url.startswith(("http://", "https://")):
            print(f"seed skip bad url: {url!r}")
            continue
        title = (seed.get("title") or url)[:300]
        meta_text = metadata_document(seed)
        html_doc, links = await fetch_and_parse(url)
        plain = ""
        out_links = links or []
        if html_doc:
            t2, plain = _extract_title_and_text(html_doc)
            if t2:
                title = t2
        # Always keep metadata so API hosts are searchable even without HTML body
        content = (plain + "\n\n" + meta_text).strip() if plain else meta_text
        if len(content) < 40:
            continue
        await ingest_page(
            db,
            url=url,
            title=title,
            content=content[:40000],
            out_links=out_links[:20],
            payload={
                "source": "first_party",
                "product": seed.get("product"),
                "role": seed.get("role"),
                "keywords": seed.get("keywords") or [],
            },
            media_type="site",
        )
        n += 1
        await asyncio.sleep(1.0)
    return n

async def run_autonomous_web_crawler() -> None:
    if os.getenv("AUTONOMOUS_CRAWLER_ENABLED", "1").strip().lower() in {"0", "false", "no", "off"}:
        return
    from sqlalchemy import text
    from lominii_platform.database import async_session, engine
    from lominii_platform.ingest import ingest_page, persist_memory_grid_to_b2

    await asyncio.sleep(20)
    try:
        conn = await engine.connect()
        got = (await conn.execute(text("SELECT pg_try_advisory_lock(7740011999)"))).scalar()
        await conn.commit()
        if not got:
            print("Autonomous crawler: advisory lock not acquired; another runner holds it")
            await conn.close()
            return
        print("Autonomous crawler: lock acquired, loop starting")
    except Exception as exc:
        print(f"Autonomous crawler: lock/setup failed: {type(exc).__name__}: {exc}")
        return

    frontier: deque[str] = deque()
    visited_today: set[str] = set()
    try:
        while True:
            async with async_session() as db:
                # Priority: first-party architectures (always ahead of open web)
                try:
                    from lominii_platform.site_seeds import seed_urls
                    for u in reversed(seed_urls()):
                        nu = normalize_url(u)
                        if nu and nu not in visited_today:
                            frontier.appendleft(nu)
                except Exception as exc:
                    print(f"site seed frontier skip: {exc}")
                # Re-ingest metadata/docs for own sites every cycle while under budget
                stored = await _stored_crawl_text_bytes(db)
                if stored < CRAWLER_TEXT_BUDGET_BYTES:
                    try:
                        seeded = await seed_first_party_pages(db)
                        if seeded:
                            print(f"First-party seeds ingested: {seeded}")
                            await db.commit()
                    except Exception as exc:
                        print(f"First-party seed ingest error: {exc}")
                for u in await _collect_external_urls_and_prune_cache(db):
                    if u not in visited_today:
                        frontier.append(u)
                stored = await _stored_crawl_text_bytes(db)
                if stored >= CRAWLER_TEXT_BUDGET_BYTES:
                    print(f"Crawler text budget reached: {stored} bytes; skip batch")
                batch = 0
                while frontier and batch < 10 and stored < CRAWLER_TEXT_BUDGET_BYTES:
                    target = normalize_url(frontier.popleft())
                    if not target or target in visited_today or not is_safe_public_url(target):
                        continue
                    visited_today.add(target)
                    html_doc, links = await fetch_and_parse(target)
                    if not html_doc:
                        continue
                    title, plain_text = _extract_title_and_text(html_doc)
                    if len(plain_text) < 120:
                        continue
                    await ingest_page(db, url=target, title=title or target, content=plain_text, out_links=links)
                    for lk in links[:10]:
                        if lk not in visited_today:
                            frontier.append(lk)
                    batch += 1
                    await asyncio.sleep(2.0)
                await db.commit()
                if batch > 0:
                    persist_memory_grid_to_b2()
            if len(visited_today) > 15000:
                visited_today.clear()
            await asyncio.sleep(45 if batch else 180)
    finally:
        try:
            await conn.close()
        except Exception:
            pass
