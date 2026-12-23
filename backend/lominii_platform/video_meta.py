"""Resolve public video page metadata for grid seeding (no full download)."""
from __future__ import annotations
import re
import httpx

async def fetch_video_metadata(url: str) -> dict | None:
    url = (url or "").strip()
    if not url.startswith(("http://", "https://")):
        return None
    # YouTube oEmbed
    if re.search(r"(youtube\.com|youtu\.be)/", url, re.I):
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                r = await client.get(
                    "https://www.youtube.com/oembed",
                    params={"url": url, "format": "json"},
                )
                if r.status_code == 200:
                    j = r.json()
                    return {
                        "url": url,
                        "title": j.get("title") or "YouTube video",
                        "author": j.get("author_name") or "",
                        "thumbnail": j.get("thumbnail_url") or "",
                        "source": "youtube",
                    }
        except Exception:
            pass
    # Generic: title from HTML <title>
    try:
        async with httpx.AsyncClient(timeout=10.0, follow_redirects=True) as client:
            r = await client.get(url, headers={"User-Agent": "LOMINII-VideoMeta/1.0"})
            if r.status_code != 200:
                return None
            m = re.search(r"<title[^>]*>(.*?)</title>", r.text or "", re.I | re.S)
            title = re.sub(r"\s+", " ", m.group(1)).strip() if m else url
            return {"url": url, "title": title[:300], "author": "", "thumbnail": "", "source": "web"}
    except Exception:
        return None
