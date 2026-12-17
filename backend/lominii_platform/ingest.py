from __future__ import annotations
import re
from datetime import datetime
from hashlib import sha256
from typing import Any, Dict, Optional
from lominii_platform.crawler import normalize_url
from lominii_platform.gsp import DIGIT_BASE, SYMBOL_BASE, calculate_uid_chain, gsp_place, grid_cols, normalise, place_text
from lominii_platform.keymaps.keyboard import detect_language, word_kind
from lominii_platform.memory.memory_cache import MemoryCache
from lominii_platform.memory.memory_grid import MemoryGrid
from lominii_platform.placement import CrawlerPlacement

ROWS = 64
MAX_TOKENS = 50000
MAX_CHARACTERS = 250000
TOKEN_RE = re.compile(r"[^\W_]+(?:['’\-][^\W_]+)*", re.UNICODE)

CENTRAL_MEMORY_GRID = MemoryGrid(rows=ROWS, cols=grid_cols())
CENTRAL_MEMORY_CACHE = MemoryCache(user_id="lominii_central_grid")

def get_central_memory_grid() -> MemoryGrid:
    return CENTRAL_MEMORY_GRID

def get_central_memory_cache() -> MemoryCache:
    return CENTRAL_MEMORY_CACHE

def _key(face: str, cell: dict) -> str:
    base = f"{cell['col']},{cell['row']}"
    return base if face == "L" else f"N:{base}"

def place_cell(text: str, lang: str, phase: str = "word") -> Optional[str]:
    params = CrawlerPlacement(text, lang, phase).parameters()
    face = params.get("face")
    if face not in ("L", "N"):
        return None
    cell = gsp_place(params["L"], params["S"], params["c"], K=1, D=params["D"], C=params["C"], R=ROWS)["primary_cell"]
    return _key(face, cell)

def page_cell(content: str, lang: str) -> Optional[str]:
    return place_cell(normalise(content or "", lang), lang, "text")

def detect_lang(text: str, default: str = "en") -> str:
    try:
        return detect_language((text or "")[:2000], default=default) or default
    except Exception:
        return default

def index_into_memory_grid(*, url: str, title: str, content: str, language: str = "en", metadata: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Pure 3-Tier Lominii MemoryGrid Indexing: Full-Text + Word + Letter/Symbol/Digit."""
    full_text = f"{title or ''}\n{content or ''}".strip()
    if not full_text:
        return {"indexed": False, "reason": "empty_text"}
    cache_key = f"grid_doc:{sha256(url.encode('utf-8')).hexdigest()}"
    cached = CENTRAL_MEMORY_CACHE.get_ltm(cache_key)
    if isinstance(cached, dict):
        return {"indexed": True, "cached": True, **cached}

    # Tier 1: Full-Text Placement
    ft_placed = place_text(full_text[:4000], language, K=1)
    ft_cell = ft_placed["primary_cell"]
    ft_row, ft_col = int(ft_cell["row"]), int(ft_cell["col"])

    doc_id = CENTRAL_MEMORY_GRID._next_document_id
    CENTRAL_MEMORY_GRID._next_document_id += 1
    doc_entry = {
        "doc_id": doc_id,
        "url": url,
        "title": title or url,
        "row": ft_row,
        "col": ft_col,
        "uid": ft_placed["marker"]["uid"][:64],
        "lang": language,
        **(metadata or {}),
    }
    CENTRAL_MEMORY_GRID.documents[doc_id] = {**doc_entry, "content": full_text[:16000]}
    CENTRAL_MEMORY_GRID.storage_index.setdefault(ft_row, []).append(doc_entry)

    # Tier 2: Word Indexing + Tier 3: Letter/Symbol/Digit Index
    seen_words = set()
    letters_indexed = 0
    for match in TOKEN_RE.finditer(full_text[:16000]):
        w_norm = normalise(match.group(0), language).strip().lower()
        if not w_norm or w_norm in seen_words:
            continue
        seen_words.add(w_norm)
        w_placed = place_text(w_norm, language, K=1)
        w_cell = w_placed["primary_cell"]
        w_row, w_col = int(w_cell["row"]), int(w_cell["col"])
        CENTRAL_MEMORY_GRID.word_index.setdefault((w_row, w_col), []).append({
            "doc_id": doc_id,
            "word": w_norm,
            "url": url,
            "title": title or url,
            "row": w_row,
            "col": w_col,
        })
        CENTRAL_MEMORY_GRID.tokens_added += 1
        for unit_id in w_placed["marker"]["uid"]:
            CENTRAL_MEMORY_GRID.letter_index.setdefault(int(unit_id), []).append({
                "doc_id": doc_id,
                "word": w_norm,
                "unit_id": int(unit_id),
            })
            letters_indexed += 1

    CENTRAL_MEMORY_GRID.documents_added += 1
    grid_res = {
        "doc_id": doc_id,
        "full_text_cell": f"{ft_col},{ft_row}",
        "words_indexed": len(seen_words),
        "letters_indexed": letters_indexed,
    }
    CENTRAL_MEMORY_CACHE.set_ltm(cache_key, grid_res)
    return {"indexed": True, "cached": False, **grid_res}

def build_index_rows(url_hash: str, title: str, content: str, language: str):
    language = (language or "en")[:16]
    tokens, chars, word_cells = [], [], {}
    for section, text in (("title", title or ""), ("body", content or "")):
        for position, match in enumerate(TOKEN_RE.finditer(text)):
            if len(tokens) >= MAX_TOKENS and len(chars) >= MAX_CHARACTERS:
                break
            original = match.group(0)
            normalized = normalise(original, language).strip().lower()
            if not normalized or len(normalized) > 255:
                continue
            if len(tokens) < MAX_TOKENS:
                if normalized not in word_cells:
                    word_cells[normalized] = place_cell(normalized, language, "word")
                tokens.append({"url_hash": url_hash, "normalized_token": normalized, "original_token": original, "language": language, "section": section, "token_position": position, "char_start": match.start(), "kind": word_kind(normalized, language), "gsp_cell": word_cells[normalized]})
            if len(chars) < MAX_CHARACTERS:
                uid_seq = calculate_uid_chain(normalized, language)
                for char_position, ch in enumerate(normalized):
                    face_id = uid_seq[char_position] if char_position < len(uid_seq) else None
                    unit_kind = "N" if (isinstance(face_id, int) and DIGIT_BASE <= face_id < SYMBOL_BASE) else ("S" if (isinstance(face_id, int) and face_id >= SYMBOL_BASE) else "L")
                    chars.append({"url_hash": url_hash, "character": ch[:8], "token_id": int(face_id) if isinstance(face_id, int) and face_id < 32767 else None, "kind": unit_kind, "character_position": char_position, "normalized_token": normalized, "language": language, "section": section, "token_position": position})
    return tokens, chars[:MAX_CHARACTERS]

async def rebuild_index(db, url_hash: str, title: str, content: str, language: str):
    from sqlalchemy import delete
    from lominii_platform.models.crawler import CrawlerWebsiteCharacter, CrawlerWebsiteToken
    await db.execute(delete(CrawlerWebsiteToken).where(CrawlerWebsiteToken.url_hash == url_hash))
    await db.execute(delete(CrawlerWebsiteCharacter).where(CrawlerWebsiteCharacter.url_hash == url_hash))
    tokens, chars = build_index_rows(url_hash, title, content, language)
    if tokens:
        await db.execute(CrawlerWebsiteToken.__table__.insert(), tokens)
    if chars:
        await db.execute(CrawlerWebsiteCharacter.__table__.insert(), chars)

async def ingest_page(db, url, title, content, out_links=None, language=None, payload=None, media_type=None):
    from lominii_platform.models.crawler import CrawlerPage
    url = normalize_url(url)
    if not url or not content:
        return None
    lang = language or detect_lang(content)
    url_hash = sha256(url.encode("utf-8")).hexdigest()
    page = await db.get(CrawlerPage, url_hash)
    if page is None:
        page = CrawlerPage(url_hash=url_hash, url=url, pagerank=0.0)
        db.add(page)
    page.url, page.title, page.content, page.out_links = url, title, content, out_links or []
    if payload is not None:
        page.payload, page.media_type = payload, media_type
    page.gsp_cell = page_cell(content, lang)
    page.last_crawled = datetime.utcnow()
    await db.flush()
    await rebuild_index(db, url_hash, title, content, lang)
    index_into_memory_grid(url=url, title=title or "", content=content, language=lang, metadata={"url_hash": url_hash, "media_type": media_type})
    return page

class TokenizationBot:
    def __init__(self, grid: MemoryGrid = CENTRAL_MEMORY_GRID, cache: MemoryCache = CENTRAL_MEMORY_CACHE):
        self.grid = grid
        self.cache = cache

    async def sync_from_db(self, db, limit: int = 500) -> Dict[str, int]:
        from sqlalchemy import select
        from lominii_platform.models.crawler import CrawlerPage
        from lominii_platform.models.search import SearchCache
        pages_indexed = caches_indexed = 0
        for p in (await db.execute(select(CrawlerPage).limit(limit))).scalars().all():
            res = index_into_memory_grid(url=p.url, title=p.title or "", content=p.content or "", language=detect_lang(p.content or ""), metadata={"url_hash": p.url_hash, "source": "crawler_page"})
            if res.get("indexed") and not res.get("cached"):
                pages_indexed += 1
        for sc in (await db.execute(select(SearchCache).limit(limit))).scalars().all():
            q_text = getattr(sc, "query", "") or ""
            if not q_text:
                continue
            res = index_into_memory_grid(url=f"lominii://cache/{sha256(q_text.encode('utf-8')).hexdigest()}", title=q_text, content=f"{q_text}\n{str(getattr(sc, 'results', '') or '')[:4000]}", language=detect_lang(q_text), metadata={"source": "search_cache"})
            if res.get("indexed") and not res.get("cached"):
                caches_indexed += 1
        return {"pages_indexed": pages_indexed, "caches_indexed": caches_indexed, "total_grid_docs": self.grid.documents_added}

tokenization_bot = TokenizationBot()

import json
import os

def persist_memory_grid_to_b2() -> dict:
    """Persist CENTRAL_MEMORY_GRID snapshot to Backblaze B2 when B2 env vars are configured."""
    key_id = os.getenv("B2_KEY_ID", "").strip()
    app_key = os.getenv("B2_APPLICATION_KEY", "").strip()
    bucket_name = os.getenv("B2_BUCKET_NAME", "").strip()
    if not (key_id and app_key and bucket_name):
        return {"persisted": False, "reason": "b2_env_not_configured"}
    try:
        from lominii_platform.memory.b2_grid_layout import platform_grid_key
        b2_key = platform_grid_key()
    except Exception:
        b2_key = "platform/memory_grid/central_snapshot.json"

    snapshot = {
        "rows": CENTRAL_MEMORY_GRID.rows,
        "cols": CENTRAL_MEMORY_GRID.cols,
        "documents_added": CENTRAL_MEMORY_GRID.documents_added,
        "tokens_added": CENTRAL_MEMORY_GRID.tokens_added,
        "documents": list(CENTRAL_MEMORY_GRID.documents.values())[-2000:],
    }
    payload = json.dumps(snapshot, ensure_ascii=False).encode("utf-8")
    try:
        import boto3
        endpoint = os.getenv("B2_S3_ENDPOINT", "https://backblazeb2.com").strip()
        s3 = boto3.client("s3", endpoint_url=endpoint, aws_access_key_id=key_id, aws_secret_access_key=app_key)
        s3.put_object(Bucket=bucket_name, Key=b2_key, Body=payload, ContentType="application/json")
        return {"persisted": True, "b2_key": b2_key, "docs": len(snapshot["documents"])}
    except Exception as exc:
        return {"persisted": False, "error": f"{type(exc).__name__}: {str(exc)[:140]}"}
