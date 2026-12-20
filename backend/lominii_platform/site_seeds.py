"""First-party live architectures — priority seeds for LOMINII crawl + search."""
from __future__ import annotations

SITE_SEEDS: list[dict] = [
    {
        "url": "https://guruinnovations.onrender.com",
        "title": "Guru Innovations",
        "product": "guruinnovations",
        "role": "web",
        "keywords": ["guru innovations", "theguruinnovation", "gurutech", "guru innovation"],
        "description": "Guru Innovations live platform and brand site.",
    },
    {
        "url": "https://hi-mate-messenger-apiv1-0-0-1frontr.onrender.com",
        "title": "Hi-Mate Messenger",
        "product": "hi-mate",
        "role": "front",
        "keywords": ["hi-mate", "himate", "hi mate", "messenger"],
        "description": "Hi-Mate messenger frontend.",
    },
    {
        "url": "https://hi-mate-messenger-apiv1-0-0-1r.onrender.com",
        "title": "Hi-Mate Messenger API",
        "product": "hi-mate",
        "role": "api",
        "keywords": ["hi-mate api", "himate api", "messenger api"],
        "description": "Hi-Mate messenger API service.",
    },
    {
        "url": "https://lominii-search-beta.onrender.com",
        "title": "LOMINII Search",
        "product": "lominii",
        "role": "web",
        "keywords": ["lominii", "lomiverse", "lominii search", "search engine"],
        "description": "LOMINII educational search, news, video, and discovery.",
    },
    {
        "url": "https://reccord-db-apiv1-0-0-1q.onrender.com",
        "title": "RECCORD DB API",
        "product": "reccord-db",
        "role": "api",
        "keywords": ["reccord", "reccord db", "record db", "reccord-db"],
        "description": "RECCORD DB API service.",
    },
    {
        "url": "https://shop-near-me-apiv1-0-0-1b.onrender.com",
        "title": "Shop Near Me API",
        "product": "shop-near-me",
        "role": "api",
        "keywords": ["shop near me", "shop-near-me", "shop near me api"],
        "description": "Shop Near Me API (deployment b).",
    },
    {
        "url": "https://shop-near-me-apiv1-0-0-1p.onrender.com",
        "title": "Shop Near Me API",
        "product": "shop-near-me",
        "role": "api",
        "keywords": ["shop near me", "shop-near-me", "shop near me api"],
        "description": "Shop Near Me API (deployment p).",
    },
]


def seed_urls() -> list[str]:
    return [s["url"] for s in SITE_SEEDS if s.get("url")]


def metadata_document(seed: dict) -> str:
    """Searchable text when HTML fetch is empty (SPA/API)."""
    parts = [
        seed.get("title") or "",
        seed.get("description") or "",
        " ".join(seed.get("keywords") or []),
        seed.get("product") or "",
        seed.get("role") or "",
        seed.get("url") or "",
    ]
    return "\n".join(p for p in parts if p).strip()
