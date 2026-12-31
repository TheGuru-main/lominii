"""Language-aware Wikipedia search with coordinates, entity descriptions, and summaries."""
from __future__ import annotations

import asyncio
from urllib.parse import quote
import httpx

SUPPORTED_WIKI_LANGUAGES = {"en", "fr", "de", "es", "ar", "yo", "sw", "ha", "ig"}


async def search_wikipedia(query: str, lang: str = "en", limit: int = 4) -> list[dict]:
    """Search Wikipedia and enrich summaries with coordinates and entity descriptions."""
    query = (query or "").strip()
    if not query:
        return []
    language = (lang or "en").lower().split("-", 1)[0]
    if language not in SUPPORTED_WIKI_LANGUAGES:
        language = "en"
    limit = max(1, min(int(limit), 6))
    base = f"https://{language}.wikipedia.org"
    params = {
        "action": "query",
        "list": "search",
        "srsearch": query,
        "format": "json",
        "srlimit": limit,
        "srprop": "",
    }
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(8.0, connect=3.0)) as client:
            response = await client.get(f"{base}/w/api.php", params=params)
            if response.status_code != 200:
                return []
            payload = response.json()
            titles = [
                item.get("title")
                for item in payload.get("query", {}).get("search", [])
                if isinstance(item, dict) and item.get("title")
            ]
            if not titles:
                return []

            async def fetch_summary(title: str):
                try:
                    sr = await client.get(f"{base}/api/rest_v1/page/summary/{quote(title, safe='')}")
                    if sr.status_code != 200:
                        return None
                    summary = sr.json()
                    urls = summary.get("content_urls", {}).get("desktop", {})
                    thumb = ""
                    t = summary.get("thumbnail") or {}
                    if isinstance(t, dict):
                        thumb = t.get("source") or ""
                    coords = summary.get("coordinates") if isinstance(summary.get("coordinates"), dict) else None
                    return {
                        "title": summary.get("title") or title,
                        "description": (summary.get("description") or "")[:240],
                        "extract": (summary.get("extract") or "")[:1200],
                        "url": urls.get("page") or "",
                        "source": "Wikipedia",
                        "image": thumb,
                        "thumbnail": thumb,
                        "coordinates": coords,
                    }
                except Exception:
                    return None

            summaries = await asyncio.gather(*(fetch_summary(t) for t in titles), return_exceptions=True)
            return [
                item for item in summaries
                if isinstance(item, dict) and item.get("title") and item.get("url")
            ]
    except Exception:
        return []
