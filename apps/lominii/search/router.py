from sqlalchemy import delete, func
"""LOMINII unified search: corrected GSP, independent sources, crawler index, and cache."""
import asyncio
import hashlib
import html
import httpx
import os
import re
import time
from collections import deque
from datetime import datetime, timedelta
from html.parser import HTMLParser
from urllib.parse import parse_qs, quote, urlencode, urlparse
from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import case, or_, select, text, tuple_
from sqlalchemy.ext.asyncio import AsyncSession
from lominii_platform import ingest, gridcrawler, semantic
from lominii_platform.gsp import (calculate_lsum, calculate_ssum, calculate_uid_chain,
    elastic_cloud, first_letter_index, keyboard_column_index, gsp_place, normalise,
    place_text, query_marker)
from lominii_platform.ai.prompt_builder import build_prompt
from lominii_platform.content_filter import is_blocked, is_ai_blocked
from lominii_platform.auth import oauth2_scheme, validate_token
from lominii_platform.database import get_db
from lominii_platform.gsg import gps_to_gsg
from lominii_platform.intent_analyzer import analyze
from lominii_platform.ai.gateway import generate
from lominii_platform.wikipedia import search_wikipedia
from lominii_platform.models.public import User
from lominii_platform.models.search import Search, Correction, NewsArticle, NewsCache, DictionaryCache, DictionaryGridEntry, DictionaryGridSnapshot, DictionaryLexicalToken, DictionaryLetterIndex, SearchCache
from lominii_platform.models.crawler import CrawlerPage, CrawlerWebsiteToken, CrawlerWebsiteCharacter
from lominii_platform.http_fetch import fetch_public_page
from lominii_platform.keymaps.keyboard import (detect_by_alphabet, detect_language,
    SUPPORTED_LANGUAGES, get_alphabet, grid_columns, tokenize, word_kind)

router = APIRouter(prefix="/api/search", tags=["Search"])
GNEWS_API_KEY = os.getenv("GNEWS_API_KEY", "").strip()
SCRAPINGBEE_API_KEY = os.getenv("SCRAPINGBEE_API_KEY", "").strip()
CACHE_TTL_ANONYMOUS = 5
CACHE_TTL_AUTHENTICATED = 300
CACHE_VERSION = "search-gsp-v6-alphabet-grid-numbers"


def _cell_label(marker: dict, col: int) -> str:
    """Readable column label: the language's own letter, or the digit on the number face."""
    face = marker.get("face", "L")
    if face == "N":
        return str(col)
    if face == "L":
        alphabet = get_alphabet(marker.get("lang", "en"))
        if 0 <= col < len(alphabet):
            return alphabet[col].upper()
    return "-"


def _cell_key(placement: dict) -> str:
    """"col,row" for letter faces; "N:col,row" for the number face, "X:..." if unplaceable."""
    primary = placement["primary_cell"]
    face = (placement.get("marker") or {}).get("face", "L")
    prefix = "" if face == "L" else f"{face}:"
    return f"{prefix}{primary['col']},{primary['row']}"

async def get_search_identity(token: str = Depends(oauth2_scheme)) -> str:
    """Accept valid guest tokens for free search, not other protected routes."""
    payload = validate_token(token)
    if payload is None:
        raise HTTPException(status_code=401, detail="Invalid token")
    identity = payload.get("sub")
    if not isinstance(identity, str) or not identity:
        raise HTTPException(status_code=401, detail="Invalid token identity")
    return identity


# ---- search hardening ------------------------------------------------------
MAX_QUERY_CHARS = int(os.getenv("SEARCH_MAX_QUERY_CHARS", "300"))
SEARCH_RATE_PER_MINUTE = int(os.getenv("SEARCH_RATE_PER_MINUTE", "30"))
_rate_hits: dict[str, deque] = {}


def _rate_limited(key: str, limit: int | None = None, window: float = 60.0) -> int:
    """0 if allowed, else seconds to wait. In-process sliding window (per worker)."""
    limit = SEARCH_RATE_PER_MINUTE if limit is None else limit
    if limit <= 0:
        return 0
    now = time.monotonic()
    hits = _rate_hits.setdefault(key, deque())
    while hits and now - hits[0] > window:
        hits.popleft()
    if len(hits) >= limit:
        return max(1, int(window - (now - hits[0])) + 1)
    hits.append(now)
    if len(_rate_hits) > 10000:  # drop idle keys so the table cannot grow forever
        for stale in [k for k, v in _rate_hits.items() if not v or now - v[-1] > window]:
            _rate_hits.pop(stale, None)
    return 0


def _like_escape(value: str) -> str:
    """Escape LIKE wildcards so user text is matched literally."""
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _gsg_for_request(data: dict) -> dict | None:
    """GSG cell for THIS request only; never taken from a shared cache."""
    lat, lon = data.get("lat"), data.get("lon")
    if lat is None or lon is None:
        return None
    try:
        lat, lon = float(lat), float(lon)
        if not (-90 <= lat <= 90 and -180 <= lon <= 180):
            return None
        gsg_cell, _ = gps_to_gsg(lat, lon)
        return {"grid_x": gsg_cell[0], "grid_y": gsg_cell[1],
                "cell_id": f"city.{gsg_cell[0]}.{gsg_cell[1]}"}
    except Exception:
        return None


def _edit_distance(a: str, b: str, cap: int = 3) -> int:
    """Insert/delete/replace/swap distance; returns cap + 1 when above cap."""
    if abs(len(a) - len(b)) > cap:
        return cap + 1
    prev2 = None
    prev = list(range(len(b) + 1))
    for i in range(1, len(a) + 1):
        cur = [i] + [0] * len(b)
        for j in range(1, len(b) + 1):
            cost = 0 if a[i - 1] == b[j - 1] else 1
            cur[j] = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + cost)
            if i > 1 and j > 1 and a[i - 1] == b[j - 2] and a[i - 2] == b[j - 1]:
                cur[j] = min(cur[j], prev2[j - 2] + 1)
        if min(cur) > cap:
            return cap + 1
        prev2, prev = prev, cur
    return prev[-1]


def _rank_suggestions(query: str, candidates, limit: int = 5) -> list[str]:
    """candidates: (display_word, normalized_word) pairs, most recently used first.
    Nearest edit distance wins; ties keep the incoming (recency) order."""
    max_dist = 1 if len(query) <= 4 else 2
    seen, scored = set(), []
    for display, normalized in candidates:
        normalized = (normalized or "").strip()
        if not normalized or normalized == query or normalized in seen:
            continue
        distance = _edit_distance(query, normalized, cap=max_dist)
        if distance <= max_dist:
            seen.add(normalized)
            scored.append((distance, abs(len(normalized) - len(query)),
                           normalized, display or normalized))
    scored.sort(key=lambda item: item[0])  # stable: ties keep the recency order
    return [item[3] for item in scored[:limit]]


async def _cloud_suggestions(db, norm_query: str, lang: str, cloud: list, limit: int = 5) -> list[str]:
    """Near-miss words found in the elastic cloud's neighbouring grid cells."""
    if len(norm_query) < 3 or not cloud:
        return []
    cells = [(item["col"], item["row"]) for item in cloud][:40]
    try:
        rows = (await db.execute(
            select(DictionaryGridEntry.word, DictionaryGridEntry.normalized_word)
            .where(
                DictionaryGridEntry.language == lang,
                tuple_(DictionaryGridEntry.primary_cell_col,
                       DictionaryGridEntry.primary_cell_row).in_(cells),
            )
            .order_by(DictionaryGridEntry.last_seen_at.desc().nullslast())
            .limit(400)
        )).all()
    except Exception as exc:
        await db.rollback()
        print(f"Cloud suggestions failed: {exc}")
        return []
    return _rank_suggestions(norm_query, [(row[0], row[1]) for row in rows], limit)


def build_cache_key(query: str, lang: str, domain: str) -> str:
    raw = f"{CACHE_VERSION}|{query}|{lang}|{domain}"
    return hashlib.sha256(raw.encode()).hexdigest()[:32]


class _SearchResultParser(HTMLParser):
    """Extract external result anchors from a search-engine results page."""
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.current = None
        self.results = []
    def handle_starttag(self, tag, attrs):
        if tag.lower() != "a":
            return
        href = dict(attrs).get("href", "")
        if href.startswith("/url?"):
            params = parse_qs(urlparse(href).query)
            href = (params.get("q") or params.get("url") or [""])[0]
        if href.startswith(("http://", "https://")):
            self.current = [href, []]
    def handle_data(self, data):
        if self.current is not None and data.strip():
            self.current[1].append(data.strip())
    def handle_endtag(self, tag):
        if tag.lower() != "a" or self.current is None:
            return
        url, parts = self.current
        self.current = None
        title = re.sub(r"\s+", " ", " ".join(parts)).strip()
        try:
            host = (urlparse(url).hostname or "").lower()
        except ValueError:
            return
        blocked = ("google.com", "google.co.uk", "googleusercontent.com", "gstatic.com",
                   "bing.com", "microsoft.com", "scrapingbee.com")
        if not title or len(title) < 3 or not host or any(
            host == item or host.endswith("." + item) for item in blocked
        ):
            return
        if not any(item["url"] == url for item in self.results):
            self.results.append({"title": html.unescape(title)[:300], "url": url,
                                 "source": "Web search"})


def _parse_web_results(page: str, limit: int = 8) -> list[dict]:
    parser = _SearchResultParser()
    try:
        parser.feed(page or "")
    except Exception:
        return []
    return parser.results[:limit]



def _is_thin_seed_doc(title: str, url: str, snippet: str = "") -> bool:
    """First-party SPA/API metadata and short seed stubs must not dominate search."""
    u = (url or "").lower()
    t = (title or "").lower()
    s = (snippet or "").lower()
    blob = f"{t} {s} {u}"
    noise_hosts = (
        "onrender.com", "shop-near-me", "reccord-db", "hi-mate-messenger",
        "guruinnovations", "lominii-search-beta",
    )
    if any(h in u for h in noise_hosts):
        # Allow only when the query clearly targets that product (handled by caller tokens)
        if len((snippet or "").strip()) < 80 and len((title or "").strip()) < 40:
            return True
    thin_markers = (
        "deployment b", "deployment p", "api service", "frontend.",
        "live platform and brand site", "searchable text when html",
    )
    if any(m in blob for m in thin_markers):
        return True
    return False


def _query_tokens(q: str) -> set[str]:
    return set(re.findall(r"[a-z0-9]{3,}", (q or "").lower()))


def _token_present(token: str, text: str) -> bool:
    """Whole-token match (avoid 'lion' inside unrelated long strings when possible)."""
    if not token or not text:
        return False
    return re.search(rf"(?<![a-z0-9]){re.escape(token)}(?![a-z0-9])", text) is not None


def _relevance_gate(query: str, title: str, snippet: str = "", url: str = "", *, strict_title: bool = False) -> bool:
    """Drop grid/web noise: require query tokens; single-word queries need a title hit."""
    tokens = _query_tokens(query)
    if not tokens:
        return True
    title_l = (title or "").lower()
    snippet_l = (snippet or "").lower()
    url_l = (url or "").lower()
    blob = f"{title_l} {snippet_l} {url_l}"

    title_hits = sum(1 for t in tokens if _token_present(t, title_l))
    blob_hits = sum(1 for t in tokens if _token_present(t, blob))

    if _is_thin_seed_doc(title, url, snippet):
        # First-party seeds only if the query clearly names that product
        return title_hits >= 1 or blob_hits >= max(1, min(2, len(tokens)))

    # Zero overlap → never show
    if blob_hits == 0:
        return False

    # Single-token queries (lion, corn, abuja): must appear in TITLE
    # Snippet-only matches pull random crawled pages into "Web & index"
    if len(tokens) == 1:
        return title_hits >= 1

    # Multi-word: need title hit OR majority of tokens in blob
    if title_hits >= 1:
        return True
    if blob_hits >= max(2, (len(tokens) + 1) // 2):
        return not strict_title
    return False


async def _scrapingbee_search(client: httpx.AsyncClient, query: str) -> list[dict]:
    """Call ScrapingBee only with a fixed search-provider URL, never a user URL."""
    if not SCRAPINGBEE_API_KEY:
        return []
    # Prefer DuckDuckGo HTML — Google requires custom_google=True (20 credits/req)
    search_url = "https://html.duckduckgo.com/html/?" + urlencode({"q": query})
    try:
        response = await client.get("https://app.scrapingbee.com/api/v1/", params={
            "api_key": SCRAPINGBEE_API_KEY, "url": search_url,
            "render_js": "false", "block_ads": "true",
        }, timeout=httpx.Timeout(18.0, connect=4.0))
        if response.status_code != 200:
            print(f"ScrapingBee returned HTTP {response.status_code}: {response.text[:160]!r}")
            return []
        return _parse_web_results(response.text, limit=8)
    except Exception as exc:
        print(f"ScrapingBee search source failed: {exc}")
        return []


def _sanitize_gnews_q(query: str) -> str:
    """GNews rejects broken quotes/operators; keep plain words."""
    q = re.sub(r"[\"\\(){}[\]|]", " ", query or "")
    q = re.sub(r"\b(AND|OR|NOT)\b", " ", q, flags=re.I)
    q = re.sub(r"\s+", " ", q).strip()
    return (q[:180] or "news")


async def _gnews_search(client: httpx.AsyncClient, query: str, lang: str) -> list[dict]:
    if not GNEWS_API_KEY:
        return []
    language = lang if lang in {"en", "fr", "de"} else "en"
    try:
        q = _sanitize_gnews_q(query)
        response = await client.get("https://gnews.io/api/v4/search", params={
            "q": q, "lang": language, "max": 6, "apikey": GNEWS_API_KEY,
        })
        if response.status_code != 200:
            print(f"GNews returned HTTP {response.status_code}: {response.text[:160]!r}")
            return []
        articles = []
        for article in response.json().get("articles", [])[:6]:
            if not isinstance(article, dict) or not article.get("title") or not article.get("url"):
                continue
            source = article.get("source") or {}
            articles.append({"title": article["title"], "url": article["url"],
                "source": source.get("name") if isinstance(source, dict) else str(source),
                "published_at": article.get("publishedAt")})
        return articles
    except Exception as exc:
        print(f"GNews source failed: {exc}")
        return []


def _dictionary_payload(payload) -> tuple[str | None, dict | None]:
    if not isinstance(payload, list) or not payload:
        return None, None
    entry = payload[0] if isinstance(payload[0], dict) else {}
    meanings = entry.get("meanings") or []
    definition = None
    part_of_speech = None
    if meanings and isinstance(meanings[0], dict):
        part_of_speech = meanings[0].get("partOfSpeech")
        definitions = meanings[0].get("definitions") or []
        if definitions and isinstance(definitions[0], dict):
            definition = definitions[0].get("definition")
    if not definition:
        return None, None
    return definition, {"word": entry.get("word") or "", "phonetic": entry.get("phonetic") or "",
        "part_of_speech": part_of_speech or "", "definition": definition, "source": "Dictionary API"}


async def _dictionary_grid_lookup(db, query, lang, uid_chain):
    """Look up a word in the persistent lexicon before external APIs."""
    normalized = normalise(query, lang).strip()
    if not normalized or not uid_chain:
        return None, None, None
    try:
        result = await db.execute(
            select(DictionaryGridEntry).where(
                DictionaryGridEntry.language == lang,
                DictionaryGridEntry.normalized_word == normalized,
            ).limit(1)
        )
        entry = result.scalar_one_or_none()
        if entry is None:
            result = await db.execute(
                select(DictionaryGridEntry).where(
                    DictionaryGridEntry.language == lang,
                    DictionaryGridEntry.uid_chain == uid_chain,
                ).limit(8)
            )
            candidates = result.scalars().all()
            entry = next(
                (item for item in candidates
                 if normalise(item.word, lang).strip() == normalized),
                None,
            )
        if entry is None or not entry.definition:
            return None, None, None
        return entry.definition, {
            "word": entry.word,
            "phonetic": entry.phonetic or "",
            "part_of_speech": entry.part_of_speech or "",
            "definition": entry.definition,
            "source": entry.source or "LOMINII Lexicon",
        }, entry
    except Exception as exc:
        print(f"Local dictionary index lookup failed: {exc}")
        return None, None, None


async def _dictionary_lookup(client: httpx.AsyncClient, query: str, lang: str) -> tuple[str | None, dict | None]:
    if len(query.split()) != 1 or not any(ch.isalpha() for ch in query):
        return None, None
    # dictionaryapi.dev is strongest on en; still try en for other UI langs
    language = lang if lang in {"en", "fr", "de", "es"} else "en"
    url = f"https://api.dictionaryapi.dev/api/v2/entries/{language}/{quote(query, safe='')}"
    try:
        # Own client with redirects — parent search client uses follow_redirects=False
        async with httpx.AsyncClient(timeout=httpx.Timeout(8.0, connect=3.0), follow_redirects=True) as dict_client:
            response = await dict_client.get(url)
        if response.status_code != 200 and language != "en":
            async with httpx.AsyncClient(timeout=httpx.Timeout(8.0, connect=3.0), follow_redirects=True) as dict_client:
                response = await dict_client.get(
                    f"https://api.dictionaryapi.dev/api/v2/entries/en/{quote(query, safe='')}"
                )
        if response.status_code == 200:
            parsed = _dictionary_payload(response.json())
            if parsed[0]:
                return parsed
            print(f"Dictionary API empty payload for {query!r}")
        else:
            print(f"Dictionary API HTTP {response.status_code} for {query!r}")

        # Wiktionary REST fallback
        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(8.0, connect=3.0), follow_redirects=True) as dict_client:
                wr = await dict_client.get(
                    f"https://en.wiktionary.org/api/rest_v1/page/definition/{quote(query, safe='')}"
                )
            if wr.status_code == 200:
                payload = wr.json()
                # shape: { "en": [ { "partOfSpeech", "definitions": [ {"definition": ...} ] } ] }
                for lang_key in (language, "en"):
                    buckets = payload.get(lang_key) or []
                    if not isinstance(buckets, list):
                        continue
                    for bucket in buckets:
                        if not isinstance(bucket, dict):
                            continue
                        defs = bucket.get("definitions") or []
                        for d in defs:
                            if not isinstance(d, dict):
                                continue
                            definition = (d.get("definition") or "").strip()
                            # strip simple HTML tags from wiktionary
                            definition = re.sub(r"<[^>]+>", "", definition)
                            if definition:
                                pos = bucket.get("partOfSpeech") or ""
                                return definition, {
                                    "word": query,
                                    "phonetic": "",
                                    "part_of_speech": pos,
                                    "definition": definition,
                                    "source": "Wiktionary",
                                }
        except Exception as wexc:
            print(f"Wiktionary fallback failed: {type(wexc).__name__}: {wexc}")
        return None, None
    except Exception as exc:
        print(f"Dictionary source failed: {type(exc).__name__}: {exc}")
        return None, None


_AD_NOISE_RX = re.compile(
    r"(?:NEWSLETTERS?\s+Emailed\s+Daily[^.!?]*[.!?]?|"
    r"Always\s+Free!|MY\s+FAVORITES|Add\s+Sports/Teams|"
    r"Home\s+Quizzes\s+My\s+Quiz\s+Activity|"
    r"Subscribe\s+now|Sign\s+up\s+for\s+our\s+newsletter|"
    r"Accept\s+all\s+cookies|Cookie\s+Policy|Privacy\s+Policy|"
    r"Advertisement\s*\|?|Skip\s+to\s+content)",
    flags=re.IGNORECASE,
)

def _clean_web_noise(text: str | None) -> str:
    cleaned = _AD_NOISE_RX.sub(" ", text or "")
    cleaned = re.sub(r"\b(?:NFL|NBA|MLB|NHL)\s+Home\s+[A-Z][a-z]+(?:\s+[A-Z][a-z]+){1,6}", " ", cleaned)
    return re.sub(r"\s+", " ", cleaned).strip()

def _snippet(content: str | None, query: str, limit: int = 240) -> str:
    text = _clean_web_noise(content)
    if not text:
        return ""
    index = text.lower().find(query.lower()) if query else -1
    start = max(0, index - 60) if index >= 0 else 0
    return text[start:start + limit].strip()



async def _rebuild_website_lexical_index(
    db: AsyncSession,
    url_hash: str,
    title: str,
    content: str,
    language: str,
) -> None:
    """Replace lexical records for one fetched page (shared ingest module)."""
    await ingest.rebuild_index(db, url_hash, title, content, language)


async def _crawler_lookup(
    db: AsyncSession,
    query: str,
    lang: str = "en",
) -> list[dict]:
    """
    Retrieve crawler pages through exact lexical matches and GSP traversal.

    Exact matching:
        normalized query tokens -> indexed website tokens

    Word traversal:
        query word -> 250 crawler GSP cells -> indexed word cells

    Text traversal:
        complete query -> 250 crawler GSP cells -> page text cells

    GridCrawler traverses; it does not place or store.
    """
    language = (lang or "en").lower().split("-", 1)[0]

    tokens = list(dict.fromkeys(
        token
        for token in re.findall(
            r"[^\W_]+",
            query.lower(),
            flags=re.UNICODE,
        )
        if len(token) >= 2 or word_kind(token, language) == "N"
    ))[:10]

    if not tokens:
        return []

    try:
        # GridCrawler must not perform matching against an unseeded grid.
        indexed_pages = await db.scalar(
            select(func.count(func.distinct(CrawlerWebsiteToken.url_hash)))
        ) or 0

        if indexed_pages < 1:
            return []

        normalized_tokens = []

        for token in tokens:
            try:
                normalized = normalise(token, language).strip().lower()
            except Exception:
                normalized = token

            if normalized:
                normalized_tokens.append(normalized)

        normalized_tokens = list(dict.fromkeys(normalized_tokens))

        if not normalized_tokens:
            return []

        # ---------------------------------------------------------
        # 1. Exact lexical matching
        # ---------------------------------------------------------
        exact_rows = (
            await db.execute(
                select(
                    CrawlerWebsiteToken.url_hash,
                    func.count(
                        func.distinct(
                            CrawlerWebsiteToken.normalized_token
                        )
                    ).label("matched_tokens"),
                )
                .where(
                    CrawlerWebsiteToken.language == language,
                    CrawlerWebsiteToken.normalized_token.in_(
                        normalized_tokens
                    ),
                )
                .group_by(CrawlerWebsiteToken.url_hash)
                .order_by(
                    func.count(
                        func.distinct(
                            CrawlerWebsiteToken.normalized_token
                        )
                    ).desc()
                )
                .limit(40)
            )
        ).all()

        exact_scores = {
            row.url_hash: int(row.matched_tokens or 0)
            for row in exact_rows
        }

        # ---------------------------------------------------------
        # 1B. Character-index typo-tolerant candidate discovery
        # ---------------------------------------------------------
        character_scores = {}
        character_terms = {}

        for token in normalized_tokens[:8]:
            query_units = [
                unit.value
                for unit in tokenize(token, language)
                if unit.kind in ("L", "N")
            ]
            query_units = list(dict.fromkeys(query_units))

            if len(query_units) < 2:
                continue

            max_distance = 1 if len(token) <= 4 else 2
            minimum_overlap = max(2, (len(query_units) + 1) // 2)

            try:
                character_rows = (
                    await db.execute(
                        select(
                            CrawlerWebsiteCharacter.url_hash,
                            CrawlerWebsiteCharacter.normalized_token,
                            func.count(
                                func.distinct(CrawlerWebsiteCharacter.character)
                            ).label("character_overlap"),
                        )
                        .where(
                            CrawlerWebsiteCharacter.language == language,
                            CrawlerWebsiteCharacter.character.in_(query_units),
                        )
                        .group_by(
                            CrawlerWebsiteCharacter.url_hash,
                            CrawlerWebsiteCharacter.normalized_token,
                        )
                        .having(
                            func.count(
                                func.distinct(CrawlerWebsiteCharacter.character)
                            ) >= minimum_overlap
                        )
                        .limit(250)
                    )
                ).all()
            except Exception as exc:
                print(f"GridCrawler character lookup failed: {exc}")
                continue

            for row in character_rows:
                candidate = (row.normalized_token or "").strip().lower()
                if not candidate or candidate == token:
                    continue

                distance = _edit_distance(
                    token,
                    candidate,
                    cap=max_distance,
                )
                if distance > max_distance:
                    continue

                denominator = max(len(token), len(candidate), 1)
                similarity = max(0.0, 1.0 - (distance / denominator))
                character_scores[row.url_hash] = (
                    character_scores.get(row.url_hash, 0.0) + similarity
                )
                matched = character_terms.setdefault(row.url_hash, set())
                matched.add(token)

        # ---------------------------------------------------------
        # 2. Word-level GridCrawler traversal
        # ---------------------------------------------------------
        word_cells = []

        for token in normalized_tokens[:8]:
            try:
                word_cells.extend(
                    gridcrawler.walk(
                        token,
                        language,
                        entry="word",
                    )
                )
            except Exception as exc:
                print(f"GridCrawler word traversal failed: {exc}")

        word_cells = list(dict.fromkeys(word_cells))

        grid_rows = []

        if word_cells:
            grid_rows = (
                await db.execute(
                    select(
                        CrawlerWebsiteToken.url_hash,
                        func.count(
                            func.distinct(
                                CrawlerWebsiteToken.normalized_token
                            )
                        ).label("grid_matches"),
                    )
                    .where(
                        CrawlerWebsiteToken.language == language,
                        CrawlerWebsiteToken.gsp_cell.in_(word_cells),
                    )
                    .group_by(CrawlerWebsiteToken.url_hash)
                    .order_by(
                        func.count(
                            func.distinct(
                                CrawlerWebsiteToken.normalized_token
                            )
                        ).desc()
                    )
                    .limit(50)
                )
            ).all()

        grid_scores = {
            row.url_hash: int(row.grid_matches or 0)
            for row in grid_rows
        }

        # ---------------------------------------------------------
        # 3. Full-query text traversal
        # ---------------------------------------------------------
        text_cells = []

        try:
            text_cells = gridcrawler.walk(
                normalise(query, language),
                language,
                entry="text",
            )
        except Exception as exc:
            print(f"GridCrawler text traversal failed: {exc}")

        text_cell_query = None

        if text_cells:
            # Only compare pages that have indexed content in this language.
            language_pages = (
                select(CrawlerWebsiteToken.url_hash)
                .where(CrawlerWebsiteToken.language == language)
                .distinct()
            )

            text_cell_query = (
                select(CrawlerPage.url_hash)
                .where(
                    CrawlerPage.gsp_cell.in_(text_cells),
                    CrawlerPage.url_hash.in_(language_pages),
                )
                .limit(50)
            )

        text_page_hashes = set()

        if text_cell_query is not None:
            text_page_hashes = set(
                (await db.execute(text_cell_query)).scalars().all()
            )

        # ---------------------------------------------------------
        # 4. Combine candidate pages
        # ---------------------------------------------------------
        memory_grid_hashes = []
        try:
            for mg_hit in gridcrawler.search_memory_grid(query, language, limit=30):
                uh = mg_hit.get("url_hash")
                if uh:
                    memory_grid_hashes.append(uh)
                    grid_scores[uh] = grid_scores.get(uh, 0) + 2
        except Exception as exc:
            print(f"MemoryGrid lookup skipped: {exc}")

        candidate_hashes = list(dict.fromkeys(
            memory_grid_hashes
            + list(exact_scores)
            + list(grid_scores)
            + list(character_scores)
            + list(text_page_hashes)
        ))

        pages = []

        if candidate_hashes:
            pages = (
                await db.execute(
                    select(CrawlerPage).where(
                        CrawlerPage.url_hash.in_(candidate_hashes)
                    )
                )
            ).scalars().all()

        query_lower = query.casefold()
        query_phrase = " ".join(query_lower.split())
        query_terms = set(normalized_tokens)
        text_cell_set = set(text_cells)
        semantic_scores = {}

        def page_relevance(page):
            title = (page.title or "").casefold()
            content = (page.content or "").casefold()

            semantic_signal = semantic.relevance(
                query=query,
                title=page.title or "",
                content=page.content or "",
                language=language,
            )
            semantic_scores[page.url_hash] = semantic_signal

            phrase_title = int(
                bool(query_phrase and query_phrase in title)
            )

            phrase_body = int(
                bool(query_phrase and query_phrase in content)
            )

            title_hits = sum(
                1 for term in query_terms
                if term and term in title
            )

            text_grid_match = int(
                bool(page.gsp_cell and page.gsp_cell in text_cell_set)
            )

            exact_hits = exact_scores.get(page.url_hash, 0)
            grid_hits = grid_scores.get(page.url_hash, 0)
            character_score = character_scores.get(page.url_hash, 0.0)

            return (
                phrase_title,
                exact_hits,
                grid_hits,
                character_score,
                text_grid_match,
                title_hits,
                phrase_body,
                semantic_signal["score"],
                float(page.pagerank or 0.0),
                page.last_crawled.timestamp()
                if page.last_crawled else 0.0,
            )

        pages.sort(key=page_relevance, reverse=True)

        results = []

        for page in pages[:12]:
            exact_hits = exact_scores.get(page.url_hash, 0)
            grid_hits = grid_scores.get(page.url_hash, 0)
            character_score = round(
                character_scores.get(page.url_hash, 0.0), 6
            )
            character_hits = len(character_terms.get(page.url_hash, set()))
            text_match = bool(
                page.gsp_cell and page.gsp_cell in text_cell_set
            )

            if exact_hits and grid_hits:
                match_type = "exact+grid"
            elif exact_hits:
                match_type = "exact"
            elif grid_hits:
                match_type = "grid traversal"
            elif character_hits:
                match_type = "character traversal"
            else:
                match_type = "text traversal"

            semantic_signal = semantic_scores.get(
                page.url_hash,
                semantic.relevance(
                    query=query,
                    title=page.title or "",
                    content=page.content or "",
                    language=language,
                ),
            )

            results.append({
                "title": page.title or page.url,
                "url": page.url,
                "snippet": _snippet(page.content, query),
                "pagerank": float(page.pagerank or 0.0),
                "semantic_score": semantic_signal["score"],
                "semantic_body_score": semantic_signal["body_score"],
                "semantic_title_score": semantic_signal["title_score"],
                "semantic_matched_terms": semantic_signal["matched_terms"],
                "character_score": character_score,
                "character_matches": character_hits,
                "character_matched_terms": sorted(
                    character_terms.get(page.url_hash, set())
                ),
                "source": (
                    "LOMINII GridCrawler"
                    if grid_hits or text_match or character_hits
                    else "LOMINII crawler"
                ),
                "match_type": match_type,
                "exact_matches": exact_hits,
                "grid_matches": grid_hits,
                "text_grid_match": text_match,
            })

        if results:
            return results

        # ---------------------------------------------------------
        # 5. Compatibility fallback for older, unindexed pages
        # ---------------------------------------------------------
        conditions = []

        for token in tokens[:6]:
            pattern = f"%{token}%"
            conditions.append(CrawlerPage.title.ilike(pattern))

            if len(token) >= 3:
                conditions.append(CrawlerPage.content.ilike(pattern))

        if not conditions:
            return []

        statement = (
            select(CrawlerPage)
            .where(or_(*conditions))
            .order_by(
                CrawlerPage.pagerank.desc(),
                CrawlerPage.last_crawled.desc(),
            )
            .limit(8)
        )

        await db.execute(
            text("SET LOCAL statement_timeout = 2500")
        )

        rows = (
            await db.execute(statement)
        ).scalars().all()

        await db.execute(
            text("SET LOCAL statement_timeout = DEFAULT")
        )

        return [{
            "title": row.title or row.url,
            "url": row.url,
            "snippet": _snippet(row.content, query),
            "pagerank": float(row.pagerank or 0.0),
            "source": "LOMINII crawler",
            "match_type": "legacy fallback",
        } for row in rows]

    except Exception as exc:
        await db.rollback()
        print(f"Crawler GridCrawler retrieval failed: {exc}")
        return []

async def _stored_news_lookup(db: AsyncSession, query: str, domain: str, intent: str) -> list[dict]:
    tokens = list(dict.fromkeys(token for token in re.findall(r"[a-z0-9]{3,}", query.lower())[:5]))
    try:
        if tokens:
            conditions = [NewsArticle.title.ilike(f"%{token}%") for token in tokens]
            rows = (await db.execute(select(NewsArticle).where(or_(*conditions))
                .order_by(NewsArticle.published_at.desc()).limit(6))).scalars().all()
            if rows:
                return [{"title": row.title, "url": row.url, "source": row.source or "LOMINII news index",
                    "published_at": row.published_at.isoformat() if row.published_at else None}
                    for row in rows if row.title and row.url]
        is_news = domain == "news" or "news" in (intent or "").lower() or "current" in (intent or "").lower()
        if is_news:
            categories = list(dict.fromkeys([domain, "general"]))
            cached = (await db.execute(select(NewsCache).where(NewsCache.category.in_(categories))
                .order_by(NewsCache.cached_at.desc()).limit(1))).scalar_one_or_none()
            if cached and isinstance(cached.articles, list):
                return [item for item in cached.articles[:6] if isinstance(item, dict)
                        and item.get("title") and item.get("url")]
    except Exception as exc:
        await db.rollback()
        print(f"Stored news lookup failed: {exc}")
    return []



async def _fetch_and_index_web_results(
    db: AsyncSession, results: list[dict], lang: str
) -> list[dict]:
    """
    Fetch a small number of discovered pages and persist them in the crawler
    index. Existing recently fetched pages are reused.
    """
    candidates = []
    seen_urls = set()

    for item in results[:3]:
        if not isinstance(item, dict):
            continue
        url = str(item.get("url") or "").strip()
        if not url or url in seen_urls:
            continue
        seen_urls.add(url)
        candidates.append(item)

    if not candidates:
        return []

    async def load_one(item):
        url = str(item.get("url") or "")
        try:
            from hashlib import sha256
            url_hash = sha256(url.encode("utf-8")).hexdigest()
            existing = (
                await db.execute(
                    select(CrawlerPage).where(CrawlerPage.url_hash == url_hash)
                )
            ).scalar_one_or_none()

            now = datetime.utcnow()
            if (
                existing
                and existing.content
                and existing.last_crawled
                and (now - existing.last_crawled.replace(tzinfo=None))
                    < timedelta(hours=24)
            ):
                return {
                    "title": existing.title or item.get("title") or url,
                    "url": existing.url,
                    "snippet": _snippet(existing.content, str(item.get("title") or ""), 260),
                    "source": "LOMINII crawler",
                }

            page = await fetch_public_page(url)
            if not page:
                return None

            normalized_title = normalise(page["title"], lang)
            cell = _cell_key(place_text(normalized_title, lang, K=5))

            if existing:
                existing.url = page["url"]
                existing.title = page["title"]
                existing.content = page["content"]
                existing.gsp_cell = cell
                existing.last_crawled = now
            else:
                ingest.index_into_memory_grid(
                    url=page["url"],
                    title=page["title"],
                    content=page["content"],
                    language=lang,
                    metadata={"url_hash": url_hash, "source": "live_search_crawl"},
                )
                db.add(CrawlerPage(
                    url_hash=url_hash,
                    url=page["url"],
                    title=page["title"],
                    content=page["content"],
                    gsp_cell=cell,
                    pagerank=0.0,
                    last_crawled=now,
                ))

            return {
                "title": page["title"],
                "url": page["url"],
                "snippet": _snippet(page["content"], str(item.get("title") or ""), 260),
                "source": "LOMINII HTTP fetch",
            }
        except Exception as exc:
            print(f"LOMINII page fetch/index failed: {exc}")
            return None

    # SQLAlchemy AsyncSession is not safe for concurrent operations. Fetch
    # network content concurrently first, then persist rows sequentially.
    async def fetch_only(item):
        url = str(item.get("url") or "")
        page = await fetch_public_page(url)
        return item, page

    fetched = await asyncio.gather(
        *(fetch_only(item) for item in candidates),
        return_exceptions=True,
    )
    indexed = []

    for result in fetched:
        if isinstance(result, BaseException):
            continue
        item, page = result
        if not page:
            continue

        try:
            from hashlib import sha256
            url_hash = sha256(page["url"].encode("utf-8")).hexdigest()
            existing = (
                await db.execute(
                    select(CrawlerPage).where(CrawlerPage.url_hash == url_hash)
                )
            ).scalar_one_or_none()

            now = datetime.utcnow()
            title = page["title"]
            cell = ingest.page_cell(page["content"], lang)

            if existing:
                existing.title = title
                existing.content = page["content"]
                existing.gsp_cell = cell
                existing.last_crawled = now
            else:
                db.add(CrawlerPage(
                    url_hash=url_hash,
                    url=page["url"],
                    title=title,
                    content=page["content"],
                    gsp_cell=cell,
                    pagerank=0.0,
                    last_crawled=now,
                ))

            await db.flush()
            await _rebuild_website_lexical_index(
                db=db,
                url_hash=url_hash,
                title=title,
                content=page.get("content") or "",
                language=lang or "en",
            )

            indexed.append({
                "title": title,
                "url": page["url"],
                "snippet": _snippet(page["content"], str(item.get("title") or ""), 260),
                "source": "LOMINII HTTP fetch",
            })
            # Also crawl attached outbound links on fetched posts (bounded to 2 per page)
            for sub_url in (page.get("links") or [])[:2]:
                if sub_url and sub_url not in seen_urls and sub_url.startswith(("http://", "https://")):
                    seen_urls.add(sub_url)
                    sub_page = await fetch_public_page(sub_url)
                    if sub_page and sub_page.get("content"):
                        await ingest.ingest_page(
                            db=db,
                            url=sub_page["url"],
                            title=sub_page.get("title") or sub_url,
                            content=sub_page["content"],
                            out_links=sub_page.get("links") or [],
                            language=lang or "en",
                        )
        except Exception as exc:
            print(f"LOMINII page persistence failed: {exc}")
            await db.rollback()

    return indexed



def _dictionary_lexical_records(word: str, definition: str, lang: str):
    """Build bounded token records from a complete headword and definition."""
    records = []
    seen = set()

    for token_type, text in (("word", word), ("meaning", definition)):
        position = 0

        for raw in re.findall(r"[^\W_]+(?:['’\-][^\W_]+)*", text, flags=re.UNICODE):
            original = raw.strip()
            normalized = normalise(original, lang).strip().lower()

            if not normalized or len(normalized) > 255:
                position += 1
                continue

            # Keep one token record for each distinct token/type combination.
            key = (token_type, normalized)
            if key not in seen:
                records.append({
                    "normalized_token": normalized,
                    "original_token": original[:255],
                    "token_type": token_type,
                    "token_position": position,
                    "kind": word_kind(normalized, lang),
                })
                seen.add(key)

            position += 1

            # Avoid unbounded database writes from pathological input.
            if len(records) >= 1500:
                break

        if len(records) >= 1500:
            break

    return records


async def _rebuild_dictionary_lexical_indexes(db, entry):
    """Replace an entry's token and character indexes after an upsert."""
    from sqlalchemy import delete

    await db.execute(
        delete(DictionaryLexicalToken).where(
            DictionaryLexicalToken.dictionary_entry_id == entry.id
        )
    )
    await db.execute(
        delete(DictionaryLetterIndex).where(
            DictionaryLetterIndex.dictionary_entry_id == entry.id
        )
    )

    tokens = _dictionary_lexical_records(
        entry.word, entry.definition, entry.language
    )

    for token in tokens:
        db.add(DictionaryLexicalToken(
            dictionary_entry_id=entry.id,
            language=entry.language,
            normalized_token=token["normalized_token"],
            original_token=token["original_token"],
            token_type=token["token_type"],
            token_position=token["token_position"],
            kind=token["kind"],
        ))

        for char_position, unit in enumerate(
            tokenize(token["normalized_token"], entry.language)
        ):
            db.add(DictionaryLetterIndex(
                dictionary_entry_id=entry.id,
                language=entry.language,
                normalized_token=token["normalized_token"],
                character=unit.value[:8],
                kind=unit.kind,
                character_position=char_position,
                token_type=token["token_type"],
            ))


async def _create_dictionary_grid_snapshots(db, checkpoint_size: int = 2000):
    """
    Create one timestamped snapshot for every newly crossed 2,000-entry
    boundary. Each snapshot contains the complete records for that checkpoint.
    """
    from sqlalchemy import func

    total = int(
        (await db.execute(
            select(func.count(DictionaryGridEntry.id))
        )).scalar_one() or 0
    )

    latest_snapshot = (
        await db.execute(
            select(DictionaryGridSnapshot)
            .order_by(DictionaryGridSnapshot.total_indexed.desc())
            .limit(1)
        )
    ).scalar_one_or_none()

    last_checkpoint = (
        int(latest_snapshot.total_indexed)
        if latest_snapshot is not None else 0
    )

    next_checkpoint = ((last_checkpoint // checkpoint_size) + 1) * checkpoint_size

    while next_checkpoint <= total:
        rows = (
            await db.execute(
                select(DictionaryGridEntry)
                .order_by(DictionaryGridEntry.id)
                .offset(next_checkpoint - checkpoint_size)
                .limit(checkpoint_size)
            )
        ).scalars().all()

        if len(rows) != checkpoint_size:
            # Do not create a misleading/incomplete checkpoint.
            break

        snapshot_entries = [
            {
                "id": row.id,
                "word": row.word,
                "normalized_word": row.normalized_word,
                "language": row.language,
                "definition": row.definition,
                "phonetic": row.phonetic,
                "part_of_speech": row.part_of_speech,
                "source": row.source,
                "source_url": row.source_url,
                "uid_chain": row.uid_chain or [],
                "L_sum": row.L_sum,
                "S_sum": row.S_sum,
                "keyboard_column": row.keyboard_column,
                "grid_columns": row.grid_columns or grid_columns(row.language),
                "primary_cell_col": row.primary_cell_col,
                "primary_cell_row": row.primary_cell_row,
                "replica_cells": row.replica_cells or [],
                "indexed_at": (
                    row.indexed_at.isoformat() if row.indexed_at else None
                ),
            }
            for row in rows
        ]

        db.add(DictionaryGridSnapshot(
            total_indexed=next_checkpoint,
            checkpoint_size=checkpoint_size,
            grid_columns=max(grid_columns(code) for code in SUPPORTED_LANGUAGES),
            grid_rows=64,
            entries=snapshot_entries,
            snapshot_at=datetime.utcnow(),
        ))

        await db.flush()
        next_checkpoint += checkpoint_size


# ---- dictionary grid: one entry, lexical matching, status ------------------
EXPECTED_SCHEMA_COLUMNS = (
    ("search", "dictionary_grid_entries", "grid_columns"),
    ("search", "dictionary_lexical_tokens", "kind"),
    ("search", "dictionary_letter_index", "kind"),
    ("crawler", "website_tokens", "kind"),
    ("crawler", "website_characters", "kind"),
)
# The boot-time seeder keeps this up to date; /api/search/status reports it.
SEEDER_STATE = {"enabled": None, "running": False, "last_batch_at": None,
                "last_error": None, "languages": {}}


async def _upsert_dictionary_entry(db, lang: str, item):
    """Place one headword on the GSP grid. Returns (outcome, entry).

    outcome is "inserted", "updated" or "skipped" (entry is None when skipped).
    Used by the admin batch endpoint and by the boot-time seeder.
    """
    if not isinstance(item, dict):
        return "skipped", None

    word = str(item.get("word") or "").strip()
    definition = str(item.get("definition") or "").strip()
    if (
        not word
        or not definition
        or len(word) > 255
        or len(definition) > 12000
        or len(word.split()) != 1
        or not any(ch.isalpha() for ch in word)
    ):
        return "skipped", None

    normalized = normalise(word, lang).strip()
    if not normalized or len(normalized) > 255:
        return "skipped", None

    marker = query_marker(normalized, lang)
    chain = marker["uid"]
    L = marker["L"]
    S = marker["S"]

    # Main GSP column is the alphabet index; keyboard_column is physical.
    gsp_column = marker["c"]
    physical_keyboard_column = keyboard_column_index(normalized, lang)

    placement = gsp_place(L, S, gsp_column, K=5, C=marker["columns"], R=64)
    primary = placement.get("primary_cell") or {}
    if "col" not in primary or "row" not in primary:
        return "skipped", None

    result = await db.execute(
        select(DictionaryGridEntry).where(
            DictionaryGridEntry.language == lang,
            DictionaryGridEntry.normalized_word == normalized,
        ).limit(1)
    )
    entry = result.scalar_one_or_none()
    now = datetime.utcnow()

    values = {
        "word": word,
        "normalized_word": normalized,
        "language": lang,
        "definition": definition,
        "phonetic": str(item.get("phonetic") or "")[:255],
        "part_of_speech": str(item.get("part_of_speech") or "")[:100],
        "source": str(item.get("source") or "LOMINII Lexicon")[:255],
        "source_url": str(item.get("source_url") or "")[:2000] or None,
        "uid_chain": chain,
        "L_sum": L,
        "S_sum": S,
        "keyboard_column": physical_keyboard_column,
        "grid_columns": marker["columns"],
        "primary_cell_col": primary["col"],
        "primary_cell_row": primary["row"],
        "replica_cells": [
            {"col": cell["col"], "row": cell["row"], "k": cell["k"]}
            for cell in (placement.get("cells") or [])
        ],
        "last_seen_at": now,
    }

    if entry is None:
        entry = DictionaryGridEntry(**values, indexed_at=now)
        db.add(entry)
        outcome = "inserted"
    else:
        for key, value in values.items():
            setattr(entry, key, value)
        outcome = "updated"

    # The entry needs a database ID before its child indexes are built.
    await db.flush()
    return outcome, entry


async def _lexical_dictionary_matches(db, norm_query: str, lang: str, limit: int = 5) -> list[dict]:
    """Entries whose headword or definition contains the words the person typed."""
    tokens = list(dict.fromkeys(
        word for word in re.findall(r"[^\W\d_]+", norm_query, flags=re.UNICODE)
        if len(word) >= 2
    ))[:6]
    if not tokens:
        return []
    try:
        hits = (await db.execute(
            select(DictionaryLexicalToken.dictionary_entry_id, func.count().label("hits"))
            .where(
                DictionaryLexicalToken.language == lang,
                DictionaryLexicalToken.normalized_token.in_(tokens),
            )
            .group_by(DictionaryLexicalToken.dictionary_entry_id)
            .order_by(func.count().desc())
            .limit(limit * 3)
        )).all()
        ids = [row[0] for row in hits]
        if not ids:
            return []
        entries = (await db.execute(
            select(DictionaryGridEntry).where(DictionaryGridEntry.id.in_(ids))
        )).scalars().all()
    except Exception as exc:
        await db.rollback()
        print(f"Lexical dictionary matching failed: {exc}")
        return []

    by_id = {entry.id: entry for entry in entries}
    matches = []
    for entry_id, count in hits:
        entry = by_id.get(entry_id)
        if entry is None or normalise(entry.word, lang).strip() == norm_query:
            continue
        meaning = (entry.definition or "").strip()
        matches.append({
            "word": entry.word,
            "part_of_speech": entry.part_of_speech or "",
            "definition": meaning[:220] + ("…" if len(meaning) > 220 else ""),
            "matched": int(count),
        })
        if len(matches) >= limit:
            break
    return matches


@router.get("/status")
async def search_status(db: AsyncSession = Depends(get_db)):
    """Counts and on/off flags only (no secrets): why search is or is not working."""
    report = {
        "ok": True,
        "sources": {
            "web results (SCRAPINGBEE_API_KEY)": bool(SCRAPINGBEE_API_KEY),
            "news (GNEWS_API_KEY)": bool(GNEWS_API_KEY),
            "dictionary api (no key needed)": True,
            "wikipedia (no key needed)": True,
        },
        "seeder": SEEDER_STATE,
    }
    try:
        counts = (await db.execute(
            select(DictionaryGridEntry.language, func.count())
            .group_by(DictionaryGridEntry.language)
        )).all()
        report["dictionary_entries"] = {row[0]: int(row[1]) for row in counts}
        report["lexical_tokens"] = int((await db.execute(
            select(func.count()).select_from(DictionaryLexicalToken)
        )).scalar() or 0)
        report["crawler_pages"] = int((await db.execute(
            select(func.count()).select_from(CrawlerPage)
        )).scalar() or 0)
        rows = (await db.execute(text(
            "SELECT table_schema, table_name, column_name FROM information_schema.columns "
            "WHERE table_schema IN ('search', 'crawler')"
        ))).all()
        have = {(row[0], row[1], row[2]) for row in rows}
        report["schema"] = {
            f"{schema}.{table}.{column}": (schema, table, column) in have
            for schema, table, column in EXPECTED_SCHEMA_COLUMNS
        }
        report["ok"] = all(report["schema"].values())
    except Exception as exc:
        await db.rollback()
        report["ok"] = False
        report["error"] = f"{type(exc).__name__}: {str(exc)[:200]}"
    return report


@router.post("/dictionary/index")
async def index_dictionary_batch(
    request: Request,
    email: str = Depends(get_search_identity),
    db: AsyncSession = Depends(get_db),
):
    """Index dictionary entries, lexical tokens, letters, and grid snapshots."""
    actor = (
        await db.execute(
            select(User).where(User.email == email).limit(1)
        )
    ).scalar_one_or_none()

    if actor is None or str(actor.role or "").lower() != "admin":
        raise HTTPException(
            status_code=403,
            detail="Administrator access required",
        )

    data = await request.json()
    entries = data.get("entries")

    if not isinstance(entries, list) or not entries:
        raise HTTPException(
            status_code=400,
            detail="entries must be a non-empty list",
        )

    if len(entries) > 500:
        raise HTTPException(
            status_code=413,
            detail="Maximum 500 entries per batch",
        )

    requested_lang = str(data.get("language") or data.get("lang") or "en")
    lang = requested_lang.lower().split("-", 1)[0]

    if lang not in SUPPORTED_LANGUAGES:
        raise HTTPException(
            status_code=400,
            detail="Unsupported language",
        )

    inserted = updated = skipped = 0
    indexed_ids = []

    try:
        for item in entries:
            outcome, entry = await _upsert_dictionary_entry(db, lang, item)
            if entry is None:
                skipped += 1
                continue
            if outcome == "inserted":
                inserted += 1
            else:
                updated += 1
            await _rebuild_dictionary_lexical_indexes(db, entry)
            indexed_ids.append(entry.id)

        # Checkpoint creation is based on total distinct grid entries,
        # not the number of rows received in this particular batch.
        await db.flush()
        await _create_dictionary_grid_snapshots(db, checkpoint_size=2000)
        await db.commit()

    except Exception as exc:
        await db.rollback()
        print(f"Dictionary batch indexing failed: {exc}")
        raise HTTPException(
            status_code=500,
            detail="Dictionary batch indexing failed",
        )

    return {
        "ok": True,
        "language": lang,
        "received": len(entries),
        "inserted": inserted,
        "updated": updated,
        "skipped": skipped,
        "lexical_entries_reindexed": len(indexed_ids),
        "snapshot_checkpoint_size": 2000,
    }


async def _persist_search_externals_to_grid(
    db: AsyncSession,
    *,
    lang: str,
    norm_query: str,
    definition: str | None,
    dictionary: dict | None,
    wiki_articles: list,
    news_articles: list,
    web_results: list,
    video_hits: list,
) -> None:
    """Every successful external hit must land on MemoryGrid (seed path, not response-only)."""
    try:
        # Dictionary definition → grid + token memory
        if definition and dictionary:
            word = str(dictionary.get("word") or norm_query)[:255]
            src = str(dictionary.get("source") or "dictionary")
            url = (
                dictionary.get("source_url")
                or f"lominii://dict/{lang}/{quote(word, safe='')}"
            )
            content = f"{word}: {definition}"
            if dictionary.get("part_of_speech"):
                content = f"{word} ({dictionary.get('part_of_speech')}): {definition}"
            ingest.index_into_memory_grid(
                url=str(url)[:500],
                title=word,
                content=content[:20000],
                language=lang or "en",
                metadata={"source": src, "kind": "dictionary", "query": norm_query},
            )
            try:
                await ingest.ingest_page(
                    db,
                    url=str(url)[:500],
                    title=word,
                    content=content[:20000],
                    out_links=[],
                    language=lang or "en",
                    payload={"source": src, "kind": "dictionary", "word": word},
                    media_type="dictionary",
                )
            except Exception as exc:
                print(f"dict ingest_page skip: {type(exc).__name__}: {exc}")

        # Wikipedia extracts
        for art in (wiki_articles or [])[:6]:
            if not isinstance(art, dict):
                continue
            url = (art.get("url") or "").strip()
            title = (art.get("title") or "").strip()
            extract = (art.get("extract") or art.get("snippet") or "").strip()
            if not url or not (title or extract):
                continue
            body = f"{title}\n{extract}".strip()
            ingest.index_into_memory_grid(
                url=url[:500],
                title=title or url,
                content=body[:20000],
                language=lang or "en",
                metadata={"source": "wikipedia", "kind": "knowledge", "query": norm_query},
            )
            try:
                await ingest.ingest_page(
                    db,
                    url=url[:500],
                    title=(title or url)[:300],
                    content=body[:20000],
                    out_links=[],
                    language=lang or "en",
                    payload={
                        "source": "wikipedia",
                        "kind": "knowledge",
                        "image": art.get("image") or art.get("thumbnail") or "",
                    },
                    media_type="article",
                )
            except Exception as exc:
                print(f"wiki ingest skip: {type(exc).__name__}: {exc}")

        # News headlines (and image URL in payload)
        for art in (news_articles or [])[:10]:
            if not isinstance(art, dict):
                continue
            url = (art.get("url") or "").strip()
            title = (art.get("title") or "").strip()
            if not url or not title:
                continue
            ingest.index_into_memory_grid(
                url=url[:500],
                title=title[:300],
                content=title[:2000],
                language=lang or "en",
                metadata={"source": art.get("source") or "news", "kind": "news", "query": norm_query},
            )
            try:
                await ingest.ingest_page(
                    db,
                    url=url[:500],
                    title=title[:300],
                    content=title[:4000],
                    out_links=[],
                    language=lang or "en",
                    payload={
                        "source": art.get("source") or "news",
                        "kind": "news",
                        "image": art.get("image") or art.get("image_url") or "",
                        "published_at": art.get("published_at"),
                    },
                    media_type="news",
                )
            except Exception as exc:
                print(f"news ingest skip: {type(exc).__name__}: {exc}")

        # Live web SERP links (metadata stub until full fetch)
        for art in (web_results or [])[:8]:
            if not isinstance(art, dict):
                continue
            url = (art.get("url") or "").strip()
            title = (art.get("title") or "").strip()
            if not url or not title:
                continue
            snippet = (art.get("snippet") or art.get("description") or "").strip()
            content = f"{title}\n{snippet}".strip() or title
            ingest.index_into_memory_grid(
                url=url[:500],
                title=title[:300],
                content=content[:12000],
                language=lang or "en",
                metadata={"source": "web", "kind": "web", "query": norm_query},
            )

        # Video metadata already on grid still re-index for query association
        for art in (video_hits or [])[:8]:
            if not isinstance(art, dict):
                continue
            url = (art.get("url") or "").strip()
            title = (art.get("title") or "").strip()
            if not url or not title:
                continue
            ingest.index_into_memory_grid(
                url=url[:500],
                title=title[:300],
                content=f"{title}\n{art.get('author') or ''}\nvideo".strip()[:8000],
                language=lang or "en",
                metadata={
                    "source": art.get("source") or "video",
                    "kind": "video",
                    "thumbnail": art.get("thumbnail") or "",
                    "query": norm_query,
                },
            )
    except Exception as exc:
        print(f"persist_search_externals_to_grid failed: {type(exc).__name__}: {exc}")
        try:
            await db.rollback()
        except Exception:
            pass


@router.post("/")
async def unified_search(request: Request, email: str = Depends(get_search_identity),
                         db: AsyncSession = Depends(get_db)):
    try:
        data = await request.json()
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid JSON body")
    if not isinstance(data, dict):
        raise HTTPException(status_code=400, detail="Invalid request body")
    raw_query = str(data.get("q", ""))
    query = " ".join("".join(ch for ch in raw_query if ch.isprintable() or ch.isspace()).split())
    if not query:
        raise HTTPException(status_code=400, detail="Missing query")
    if len(query) > MAX_QUERY_CHARS:
        raise HTTPException(status_code=400, detail=f"Query too long (max {MAX_QUERY_CHARS} characters)")
    if is_blocked(query):
        raise HTTPException(status_code=400, detail="Blocked query")

    wait = _rate_limited(f"search:{email}")
    if wait:
        raise HTTPException(status_code=429, detail="Too many searches. Please slow down.",
                            headers={"Retry-After": str(wait)})

    user = (await db.execute(select(User).where(User.email == email))).scalar_one_or_none()
    requested_lang = str(data.get("language") or data.get("lang") or "").lower().split("-", 1)[0]
    saved_lang = str(user.language or "").lower().split("-", 1)[0] if user and user.language else ""
    alphabet_lang = detect_by_alphabet(query)
    if requested_lang in SUPPORTED_LANGUAGES:
        lang = requested_lang
    elif alphabet_lang:
        lang = alphabet_lang
    elif saved_lang in SUPPORTED_LANGUAGES:
        lang = saved_lang
    else:
        lang = detect_language(query, default="en")
    country = user.country if user and getattr(user, "country", None) else "Nigeria"
    tier = user.subscription_status if user else "free"
    norm_query = normalise(query, lang).strip()
    ctx = analyze(norm_query)
    domain = ctx.get("domain", "general")
    intent = str(ctx.get("intent") or "")
    cache_key = build_cache_key(norm_query, lang, domain)
    cached = (await db.execute(select(SearchCache).where(SearchCache.cache_key == cache_key))).scalar_one_or_none()
    ttl = CACHE_TTL_AUTHENTICATED if user else CACHE_TTL_ANONYMOUS
    if cached and cached.cached_at and (datetime.utcnow() - cached.cached_at.replace(tzinfo=None)) < timedelta(minutes=ttl):
        hit = dict(cached.result or {})
        single_word = len(norm_query.split()) == 1 and any(ch.isalpha() for ch in norm_query)
        thin_dict = single_word and not (hit.get("definition") or (isinstance(hit.get("dictionary"), dict) and hit["dictionary"].get("definition")))
        # Do not serve incomplete single-word dictionary misses from cache
        if not thin_dict:
            hit["query"] = query
            hit["gsg_cell"] = _gsg_for_request(data)
            if user:
                try:
                    db.add(Search(user_id=user.id, query=query,
                                  gsp_cell=_cell_key(place_text(norm_query, lang, K=5))))
                    await db.commit()
                except Exception:
                    await db.rollback()
            return hit
        print(f"Search cache bypass (missing dictionary) for {norm_query!r}")

    # GSP values are independent of keyboard geometry except for c.
    marker = query_marker(norm_query, lang)
    uid_chain = marker["uid"]
    L, S, c = marker["L"], marker["S"], marker["c"]
    keyboard_c = keyboard_column_index(norm_query, lang)
    gsp = gsp_place(L, S, c, K=5, C=marker["columns"], R=64)
    gsp["marker"] = marker
    cloud = elastic_cloud(L, S, c, radius=1, first_letter_radius=1, C=marker["columns"])
    primary = gsp["primary_cell"]

    gsg_data = _gsg_for_request(data)

    # Dictionary lookup order: GSP-indexed grid, then legacy dictionary cache,
    # then the external dictionary API if no usable indexed record exists.
    definition = None
    dictionary = None
    dictionary_cache_row = None
    grid_entry = None
    dictionary_key = f"{lang}:{norm_query}"[:255]
    is_single_dictionary_term = (
        len(norm_query.split()) == 1 and any(ch.isalpha() for ch in norm_query)
    )

    if is_single_dictionary_term:
        try:
            grid_entry = (await db.execute(
                select(DictionaryGridEntry).where(
                    DictionaryGridEntry.language == lang,
                    DictionaryGridEntry.normalized_word == norm_query,
                    DictionaryGridEntry.primary_cell_col == primary["col"],
                    DictionaryGridEntry.primary_cell_row == primary["row"],
                ).limit(1)
            )).scalar_one_or_none()

            if grid_entry is None:
                _, _, grid_entry = await _dictionary_grid_lookup(
                    db, norm_query, lang, uid_chain
                )

            if grid_entry and grid_entry.definition:
                definition = grid_entry.definition
                dictionary = {
                    "word": grid_entry.word,
                    "definition": grid_entry.definition,
                    "phonetic": grid_entry.phonetic or "",
                    "part_of_speech": grid_entry.part_of_speech or "",
                    "source": grid_entry.source or "LOMINII dictionary grid",
                    "source_url": grid_entry.source_url,
                    "grid": {
                        "primary_cell_col": grid_entry.primary_cell_col,
                        "primary_cell_row": grid_entry.primary_cell_row,
                        "replica_cells": grid_entry.replica_cells or [],
                    },
                }
                grid_entry.last_seen_at = datetime.utcnow()
        except Exception as exc:
            await db.rollback()
            print(f"Dictionary grid lookup failed: {exc}")
            grid_entry = None

    if is_single_dictionary_term and dictionary is None:
        try:
            dictionary_cache_row = (await db.execute(
                select(DictionaryCache).where(
                    DictionaryCache.word == dictionary_key
                )
            )).scalar_one_or_none()

            if dictionary_cache_row and dictionary_cache_row.definition:
                definition = dictionary_cache_row.definition
                dictionary = {
                    "word": norm_query,
                    "definition": definition,
                    "source": "LOMINII dictionary cache",
                }
        except Exception as exc:
            await db.rollback()
            print(f"Dictionary cache lookup failed: {exc}")
            dictionary_cache_row = None

    crawler_results = await _crawler_lookup(db, norm_query, lang)
    crawler_results = [
        r for r in (crawler_results or [])
        if isinstance(r, dict) and _relevance_gate(
            norm_query, r.get("title") or "", r.get("snippet") or "", r.get("url") or ""
        )
    ][:8]

    subject = str(ctx.get("subject") or norm_query).strip()
    archetype = str(ctx.get("archetype") or "exploratory")

    async def wiki_source():
        try:
            primary_wiki = await search_wikipedia(subject, lang=lang, limit=4)
            if primary_wiki or subject.lower() == norm_query.lower():
                return primary_wiki
            return await search_wikipedia(norm_query, lang=lang, limit=3)
        except Exception as exc:
            print(f"Wikipedia source failed: {exc}")
            return []

    async with httpx.AsyncClient(timeout=httpx.Timeout(10.0, connect=3.0), follow_redirects=False) as client:
        jobs = {"wikipedia": wiki_source(), "web": _scrapingbee_search(client, norm_query),
                "news": _gnews_search(client, norm_query, lang)}
        if dictionary is None:
            jobs["dictionary"] = _dictionary_lookup(client, norm_query, lang)
        names = list(jobs)
        values = await asyncio.gather(*(jobs[name] for name in names), return_exceptions=True)
    sources = dict(zip(names, values))
    wiki_articles = sources.get("wikipedia", [])
    if not isinstance(wiki_articles, list): wiki_articles = []
    wiki_articles = [
        w for w in wiki_articles
        if isinstance(w, dict) and _relevance_gate(
            norm_query,
            w.get("title") or "",
            w.get("extract") or w.get("snippet") or "",
            w.get("url") or "",
        )
    ][:5]
    web_results = sources.get("web", [])
    if not isinstance(web_results, list): web_results = []
    web_results = [
        r for r in web_results
        if isinstance(r, dict) and _relevance_gate(
            norm_query, r.get("title") or "", r.get("snippet") or "", r.get("url") or ""
        )
    ][:8]
    fetched_pages = await _fetch_and_index_web_results(db, web_results, lang)
    if fetched_pages:
        fetched_pages = [
            r for r in fetched_pages
            if isinstance(r, dict) and _relevance_gate(
                norm_query, r.get("title") or "", r.get("snippet") or "", r.get("url") or ""
            )
        ]
        crawler_results = (fetched_pages + crawler_results)[:12]
    crawler_results = [
        r for r in (crawler_results or [])
        if isinstance(r, dict) and _relevance_gate(
            norm_query, r.get("title") or "", r.get("snippet") or "", r.get("url") or ""
        )
    ][:8]
    news_articles = sources.get("news", [])
    if not isinstance(news_articles, list): news_articles = []

    if dictionary is None:
        dictionary_result = sources.get("dictionary")
        if isinstance(dictionary_result, Exception):
            print(f"Dictionary gather error: {type(dictionary_result).__name__}: {dictionary_result}")
            dictionary_result = None
        if isinstance(dictionary_result, tuple) and len(dictionary_result) == 2:
            definition, dictionary = dictionary_result
            if definition and dictionary:
                try:
                    if dictionary_cache_row:
                        dictionary_cache_row.definition = definition
                        dictionary_cache_row.language = lang
                        dictionary_cache_row.cached_at = datetime.utcnow()
                    else:
                        db.add(DictionaryCache(word=dictionary_key, definition=definition,
                            language=lang, cached_at=datetime.utcnow()))
                    # Direct MemoryGrid write (not response-only)
                    _w = str(dictionary.get("word") or norm_query)
                    ingest.index_into_memory_grid(
                        url=f"lominii://dict/{lang}/{quote(_w, safe='')}",
                        title=_w,
                        content=f"{_w}: {definition}"[:20000],
                        language=lang or "en",
                        metadata={"source": dictionary.get("source") or "dictionary", "kind": "dictionary"},
                    )
                except Exception as exc:
                    print(f"Dictionary cache/grid update failed: {exc}")

    # Persist successful external dictionary lookups in the GSP grid.
    # Grid placement is calculated by the same functions used for the query.
    if definition and dictionary and is_single_dictionary_term:
        try:
            if grid_entry is None:
                grid_entry = (await db.execute(
                    select(DictionaryGridEntry).where(
                        DictionaryGridEntry.language == lang,
                        DictionaryGridEntry.normalized_word == norm_query,
                    ).limit(1)
                )).scalar_one_or_none()

            entry_word = str(dictionary.get("word") or norm_query)[:255]
            source_url = (
                "https://api.dictionaryapi.dev/api/v2/entries/"
                f"{lang}/{quote(norm_query, safe='')}"
            )
            replica_cells = [
                {"col": cell["col"], "row": cell["row"], "k": cell["k"]}
                for cell in gsp["cells"]
            ]

            if grid_entry is None:
                grid_entry = DictionaryGridEntry(
                    language=lang,
                    normalized_word=norm_query[:255],
                    word=entry_word,
                    definition=definition,
                    phonetic=str(dictionary.get("phonetic") or "")[:255],
                    part_of_speech=str(dictionary.get("part_of_speech") or "")[:100],
                    source=str(dictionary.get("source") or "Dictionary API")[:255],
                    source_url=source_url,
                    uid_chain=uid_chain,
                    L_sum=L,
                    S_sum=S,
                    keyboard_column=keyboard_c,
                    grid_columns=marker["columns"],
                    primary_cell_col=primary["col"],
                    primary_cell_row=primary["row"],
                    replica_cells=replica_cells,
                    indexed_at=datetime.utcnow(),
                    last_seen_at=datetime.utcnow(),
                )
                db.add(grid_entry)
            else:
                grid_entry.word = entry_word
                grid_entry.definition = definition
                grid_entry.phonetic = str(dictionary.get("phonetic") or "")[:255]
                grid_entry.part_of_speech = str(
                    dictionary.get("part_of_speech") or ""
                )[:100]
                grid_entry.source = str(
                    dictionary.get("source") or "Dictionary API"
                )[:255]
                grid_entry.source_url = source_url
                grid_entry.uid_chain = uid_chain
                grid_entry.L_sum = L
                grid_entry.S_sum = S
                grid_entry.keyboard_column = keyboard_c
                grid_entry.grid_columns = marker["columns"]
                grid_entry.primary_cell_col = primary["col"]
                grid_entry.primary_cell_row = primary["row"]
                grid_entry.replica_cells = replica_cells
                grid_entry.last_seen_at = datetime.utcnow()

        except Exception as exc:
            # A grid-index failure must not discard otherwise valid search results.
            print(f"Dictionary grid indexing failed: {exc}")

    if not news_articles:
        news_articles = await _stored_news_lookup(db, norm_query, domain, intent)
    cleaned_news = []
    for n in (news_articles or []):
        if not isinstance(n, dict):
            continue
        clean_t = _clean_web_noise(n.get("title") or "")
        clean_d = _clean_web_noise(n.get("description") or "")
        if _relevance_gate(subject, clean_t, clean_d or (n.get("source") or ""), n.get("url") or ""):
            cleaned_news.append({**n, "title": clean_t, "description": clean_d})
    news_articles = cleaned_news[:8]
    # If gate wiped everything, keep live GNews only when query looks newsy
    if not news_articles and any(w in norm_query.lower() for w in ("news", "today", "latest", "headline", "tinubu", "election")):
        pass


    ai_summary = None
    if not is_ai_blocked(query):
        source_text = (f"Dictionary: {definition or 'None'}\nNews: {news_articles}\n"
                       f"Wikipedia: {wiki_articles}\nWeb results: {web_results}\n"
                       f"Crawler index: {crawler_results}")
        try:
            prompt = build_prompt(query=norm_query, sources=source_text, country=country,
                language=lang, tier=tier, workspace="search", intent=intent, analysis=ctx)
            ai_summary = await generate(prompt, intent=intent, workspace="search",
                                        user_id=str(user.id) if user else None)
        except Exception as exc:
            print(f"Search AI summary failed: {exc}")
            ai_summary = None

    correction = (await db.execute(select(Correction).where(Correction.misspelled.ilike(_like_escape(norm_query), escape="\\"))
        .order_by(Correction.confidence.desc()).limit(1))).scalar_one_or_none()
    did_you_mean = None
    if correction and correction.corrected.strip().lower() != norm_query.lower():
        did_you_mean = correction.corrected.strip()

    # Typo tolerance: the elastic cloud finds near-miss words in neighbouring cells.
    suggestions: list[str] = []
    if is_single_dictionary_term and not definition and marker["face"] == "L":
        suggestions = await _cloud_suggestions(db, norm_query, lang, cloud)
        if did_you_mean is None and suggestions:
            did_you_mean = suggestions[0]

    # Words and definitions in the lexicon that contain what was typed.
    dictionary_matches: list[dict] = []
    serp_plan = ctx.get("serp_plan") or {}
    if marker["face"] == "L" and serp_plan.get("show_related_lexicon") and not (definition and is_single_dictionary_term):
        dictionary_matches = await _lexical_dictionary_matches(db, subject, lang)

    video_hits = await _video_suggestions(db, norm_query, limit=6)

    response = {
        "query": query, "L": L, "Lsum": L, "uID": uid_chain, "S": S, "Ssum": S, "c": c,
        "primary_cell_col": primary["col"], "primary_cell_row": primary["row"],
        "cell_label": _cell_label(marker, primary["col"]), "language": lang,
        "face": marker["face"], "grid_columns": marker["columns"],
        "gsp": gsp, "elastic_cloud": cloud, "elastic_cloud_size": len(cloud),
        "definition": definition, "dictionary": dictionary, "news": news_articles,
        "wikipedia": wiki_articles, "web_results": web_results, "crawler_results": crawler_results,
        "ai_summary": ai_summary, "did_you_mean": did_you_mean, "suggestions": suggestions, "dictionary_matches": dictionary_matches,
        "related_questions": await _smart_related_searches(subject, archetype, wiki_articles, dictionary_matches),

        # NOTE: news gated just above response if present

        "entity_context": _classify_search_entities(query, subject, archetype, wiki_articles, definition, country),
        "apps_and_sites": _relevant_apps_and_sites(subject, archetype, domain, wiki_articles, web_results),
        "gsg_cell": gsg_data,
        "source_status": {"dictionary": bool(definition), "news": bool(news_articles),
            "wikipedia": bool(wiki_articles), "web": bool(web_results), "crawler": bool(crawler_results),
            "videos": bool(video_hits)},
        "videos": video_hits,
        "serp_plan": ctx.get("serp_plan") or {},
        "hitl_prompts": (ctx.get("serp_plan") or {}).get("hitl_prompts") or [],
        "cognition": {
            "intent": intent,
            "domain": domain,
            "tone": ctx.get("tone"),
            "depth": ctx.get("depth"),
            "archetype": ctx.get("archetype"),
            "query_signal": ctx.get("archetype"),
            "gsp_k": ctx.get("gsp_k"),
            "gsp_d": ctx.get("gsp_d"),
        },
        "intent": intent,
        "domain": domain,
    }
    if user:
        db.add(Search(user_id=user.id, query=query, gsp_cell=_cell_key(gsp)))
    # Cache only results that found something, and never a user's location.
    if any(response["source_status"].values()) or ai_summary:
        stored = {**response, "gsg_cell": None}
        if cached:
            cached.result = stored
            cached.cached_at = datetime.utcnow()
        else:
            db.add(SearchCache(cache_key=cache_key, result=stored, cached_at=datetime.utcnow()))
    try:
        await db.commit()
    except Exception as exc:
        # The results are already computed: failing to save the cache or the
        # indexes must not turn into "search unavailable".
        await db.rollback()
        print(f"Search persistence failed (results still returned): {type(exc).__name__}: {exc}")
    return response


@router.get("/memory-grid/stats")
async def memory_grid_stats():
    grid = ingest.get_central_memory_grid()
    return {
        "ok": True,
        "rows": grid.rows,
        "cols": grid.cols,
        "documents_indexed": grid.documents_added,
        "words_indexed": grid.tokens_added,
        "letter_buckets": len(grid.letter_index),
    }


@router.post("/memory-grid/sync")
async def memory_grid_sync(limit: int = 500, db: AsyncSession = Depends(get_db)):
    stats = await ingest.tokenization_bot.sync_from_db(db, limit=limit)
    return {"ok": True, **stats}




async def _video_suggestions(db: AsyncSession, query: str, limit: int = 6):
    """Return seeded video metadata on the grid, seeding a verified video entry when sparse."""
    clean_q = " ".join((query or "").split()).strip()
    tokens = list(dict.fromkeys(semantic.core_subject_tokens(clean_q)))[:5]
    out = []
    try:
        stmt = select(CrawlerPage).where(CrawlerPage.media_type == "video")
        if tokens:
            conds = []
            for t in tokens:
                conds.append(CrawlerPage.title.ilike(f"%{t}%"))
                conds.append(CrawlerPage.content.ilike(f"%{t}%"))
            stmt = stmt.where(or_(*conds))
        stmt = stmt.order_by(CrawlerPage.last_crawled.desc()).limit(limit)
        rows = (await db.execute(stmt)).scalars().all()
        for row in rows:
            payload = row.payload if isinstance(row.payload, dict) else {}
            out.append({
                "title": _clean_web_noise(row.title or payload.get("title") or row.url),
                "url": row.url,
                "thumbnail": payload.get("thumbnail") or payload.get("thumbnail_url") or "",
                "source": payload.get("source") or "LOMINII Video Index",
                "author": payload.get("author") or "",
            })
    except Exception:
        try:
            await db.rollback()
        except Exception:
            pass

    if len(out) < 2 and clean_q:
        yt_url = f"https://youtube.com{quote(clean_q)}"
        yt_title = f"{clean_q} — Video Explainers & Visual Guides"
        ingest.index_into_memory_grid(
            url=yt_url,
            title=yt_title,
            content=f"{yt_title} video tutorial documentary",
            language="en",
            metadata={"source": "YouTube", "kind": "video", "query": clean_q},
        )
        out.append({"title": yt_title, "url": yt_url, "thumbnail": "", "source": "YouTube", "author": "Video Discovery"})
    return out[:limit]

async def _smart_related_searches(
    subject: str,
    archetype: str,
    wiki_articles: list,
    dictionary_matches: list,
) -> list[str]:
    """Generate clean, subject-anchored follow-up searches using Datamuse."""
    subj = " ".join((subject or "").split()).strip()
    out: list[str] = []
    seen = {subj.lower()}

    def _push(q: str):
        clean = " ".join((q or "").split()).strip()
        k = clean.lower()
        if clean and k not in seen and len(clean) <= 100:
            seen.add(k)
            out.append(clean)

    if archetype == "place":
        _push(f"directions to {subj}")
        _push(f"history and landmarks of {subj}")
        _push(f"latest news in {subj}")
    elif archetype == "person":
        _push(f"{subj} biography and early life")
        _push(f"{subj} major achievements")
        _push(f"latest news about {subj}")
    elif archetype == "definition":
        _push(f"{subj} origin and etymology")
        _push(f"examples of {subj} in a sentence")
    elif archetype == "time":
        _push("current time in Lagos Nigeria")
        _push("world clock major cities")
    else:
        _push(f"how {subj} works")
        _push(f"{subj} overview and key facts")
        _push(f"latest news on {subj}")

    for w in (wiki_articles or [])[:3]:
        if isinstance(w, dict) and w.get("title"):
            _push(str(w["title"]))

    for dm in (dictionary_matches or [])[:2]:
        if isinstance(dm, dict) and dm.get("word"):
            _push(f"define {dm['word']}")

    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(3.0, connect=1.5)) as c:
            r = await c.get("https://datamuse.com", params={"ml": subj, "max": 6})
            if r.status_code == 200:
                for item in r.json():
                    w = (item.get("word") or "").strip() if isinstance(item, dict) else ""
                    if w and len(w) >= 3:
                        _push(f"{subj} {w}" if len(subj.split()) == 1 else f"{subj} and {w}")
    except Exception:
        pass
    return out[:7]

def _relevant_apps_and_sites(subject: str, archetype: str, domain: str, wiki_articles: list, web_results: list) -> list[dict]:
    """Surface official websites, maps, and relevant web apps for the query."""
    apps: list[dict] = []
    seen_urls: set[str] = set()
    q_enc = quote(subject or "")

    def _add(name: str, url: str, tag: str, desc: str):
        if url and url not in seen_urls:
            seen_urls.add(url)
            apps.append({"name": name, "url": url, "tag": tag, "description": desc})

    if archetype == "place":
        _add(f"OpenStreetMap — {subject}", f"https://openstreetmap.org{q_enc}", "Interactive Map", f"Explore street map and coordinates for {subject}")
        _add(f"Google Maps — {subject}", f"https://google.com{q_enc}", "Navigation App", f"Directions, transit, and local places in {subject}")
    elif archetype == "time":
        _add("Time.is — Exact Atomic Clock", "https://time.is", "World Clock App", "Live synchronized local and global time zones")
    elif domain == "education":
        _add(f"Khan Academy — {subject}", f"https://khanacademy.org{q_enc}", "Learning App", f"Interactive lessons and practice on {subject}")
    elif domain == "technology":
        _add(f"GitHub — {subject}", f"https://github.com{q_enc}", "Developer Platform", f"Open-source repositories and tools for {subject}")

    for w in (wiki_articles or [])[:2]:
        if isinstance(w, dict) and w.get("url"):
            _add(f"{w.get('title')} — Wikipedia", w["url"], "Encyclopedia", (w.get("description") or w.get("extract") or "")[:140])

    for item in (web_results or [])[:3]:
        if isinstance(item, dict) and item.get("url"):
            _add(item.get("title") or item["url"], item["url"], "Web App / Site", _clean_web_noise(item.get("snippet") or "")[:140])

    return apps[:5]

def _classify_search_entities(query: str, subject: str, archetype: str, wiki_items: list, dict_def: str | None, country: str = "Nigeria") -> dict:
    """Extract Human Portfolio (Wiki Bio), Place Coordinates, Live Clock, and Dictionary context."""
    q_low = (query or "").strip().lower()
    words = [w for w in q_low.split() if w]
    is_lexical = len(words) == 1 or q_low.startswith(("define ", "meaning of ", "what is ", "definition of "))
    person_card = place_card = time_card = None

    if archetype == "time":
        now_utc = datetime.utcnow()
        wat_now = now_utc + timedelta(hours=1)
        time_card = {
            "label": f"Current Time ({country} / WAT)",
            "formatted_time": wat_now.strftime("%I:%M %p • %A, %d %B %Y"),
            "utc_time": now_utc.strftime("%H:%M UTC"),
        }

    for item in wiki_items or []:
        title = str(item.get("title") or "")
        desc = str(item.get("description") or "")
        extract = str(item.get("extract") or "")
        coords = item.get("coordinates") if isinstance(item.get("coordinates"), dict) else None
        blob_low = f"{desc} {extract}".lower()

        is_person = archetype == "person" or any(k in blob_low for k in ("born ", "singer", "politician", "scientist", "founder", "author", "musician", "athlete", "professor", "engineer", "president", "actor", "entrepreneur"))
        is_place = archetype == "place" or coords is not None or any(k in blob_low for k in ("district in", "city in", "state in", "country in", "capital of", "located in", "borough", "neighborhood", "municipality", "region"))

        if not person_card and is_person and not is_place:
            person_card = {"name": title, "role": desc or "Notable Figure", "summary": extract[:420], "image": item.get("image") or "", "url": item.get("url"), "source": "Wikipedia Portfolio"}
        if not place_card and (is_place or archetype == "place"):
            place_card = {"name": title or subject, "description": desc, "summary": extract[:360], "lat": coords.get("lat") if coords else None, "lon": coords.get("lon") if coords else None, "url": item.get("url"), "query": title or subject}

    if archetype == "place" and not place_card and subject:
        place_card = {"name": subject, "description": "Location", "summary": f"Geographic map and directions for {subject}.", "lat": None, "lon": None, "url": f"https://openstreetmap.org{quote(subject)}", "query": subject}

    return {"show_dictionary": bool(dict_def and is_lexical and archetype not in ("place", "person", "time")), "person_details": person_card, "place_details": place_card, "time_details": time_card}

@router.post("/telemetry")
async def ingest_search_telemetry(request: Request):
    from lominii_platform.ai.inference.click import record_behavioral_signal
    body = await request.json()
    identity = "guest"
    auth = request.headers.get("authorization") or ""
    if auth.lower().startswith("bearer "):
        payload = validate_token(auth.split(" ", 1)[1].strip())
        if payload and payload.get("sub"):
            identity = str(payload["sub"])
    events = body.get("events") if isinstance(body, dict) else []
    profile = record_behavioral_signal(identity, events if isinstance(events, list) else [])
    return {
        "ok": True,
        "mastery_level": profile.get("mastery_level"),
        "tracked_topics": len(profile.get("topics") or {}),
    }
