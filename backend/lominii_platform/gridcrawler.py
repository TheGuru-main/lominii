from __future__ import annotations
from typing import Any, Dict, List
from lominii_platform.ingest import CENTRAL_MEMORY_CACHE, CENTRAL_MEMORY_GRID
from lominii_platform.memory.grid_crawler import GridCrawler as _LominiiGridCrawler
from lominii_platform.placement import CRAWLER_D, CRAWLER_K, CrawlerPlacement
from lominii_platform.tokenizer import tokenizer as lominii_tokenizer

GRID_K = CRAWLER_K
GRID_D = CRAWLER_D
_MEMORY_GRID_WALKER = _LominiiGridCrawler(memory_grid=CENTRAL_MEMORY_GRID)

def cell_key(face: str, cell: dict) -> str:
    base = f"{cell['col']},{cell['row']}"
    return base if face == "L" else f"N:{base}"

def walk(text: str, lang: str = "en", entry: str = "word") -> List[str]:
    placement = CrawlerPlacement(text, lang, entry)
    face = placement.parameters().get("face")
    if face not in ("L", "N"):
        return []
    keys = []
    for cell in placement.compute()["cells"]:
        key = cell_key(face, cell)
        if key not in keys:
            keys.append(key)
    return keys

def letter_entry(letter: str, lang: str = "en") -> Dict[str, Any] | None:
    s = str(letter or "").strip()
    if not s:
        return None
    seq = lominii_tokenizer.uid_sequence(s, lang)
    if seq and isinstance(seq[0], int):
        kind = "N" if s.isdigit() else ("L" if s.isalpha() else "S")
        return {"kind": kind, "token_id": int(seq[0])}
    return None

def search_memory_grid(query: str, lang: str = "en", limit: int = 25) -> List[Dict[str, Any]]:
    cached = CENTRAL_MEMORY_CACHE.get_retrieval(f"{lang}:{query}")
    if cached is not None:
        return cached[:limit]
    results: List[Dict[str, Any]] = []
    if hasattr(_MEMORY_GRID_WALKER, "crawl"):
        try:
            raw = _MEMORY_GRID_WALKER.crawl(query=query, lang=lang, limit=limit)
            if isinstance(raw, dict):
                results = list(raw.get("candidates") or raw.get("results") or [])
            elif isinstance(raw, list):
                results = raw
        except Exception:
            results = []
    if not results:
        for key in walk(query, lang, entry="word")[:15]:
            col_s, row_s = key.replace("N:", "").split(",")
            for h in CENTRAL_MEMORY_GRID.word_index.get((int(row_s), int(col_s)), []):
                if h not in results:
                    results.append(h)
                if len(results) >= limit:
                    break
    if results:
        CENTRAL_MEMORY_CACHE.set_retrieval(f"{lang}:{query}", results)
    return results[:limit]
