"""LOMINII GridCrawler — Forward Traversal, Backward Perturbation & Elastic Cloud."""
from __future__ import annotations
from typing import Any, Dict, List, Tuple
from lominii_platform.gsp import DIGIT_BASE, SYMBOL_BASE, elastic_cloud, place_text, unit_index
from lominii_platform.ingest import CENTRAL_MEMORY_CACHE, CENTRAL_MEMORY_GRID
from lominii_platform.memory.grid_crawler import (
    BACKWARD_D,
    BACKWARD_K,
    CRAWLER_K,
    ELASTIC_FIRST_LETTER_RADIUS,
    ELASTIC_RADIUS,
    FORWARD_D,
    GridCrawler as _LominiiGridCrawler,
)
from lominii_platform.placement import CRAWLER_D, CRAWLER_K, CrawlerPlacement

GRID_K = CRAWLER_K
GRID_D = CRAWLER_D
_MEMORY_GRID_WALKER = _LominiiGridCrawler(
    memory_grid=CENTRAL_MEMORY_GRID,
    K=CRAWLER_K,
    forward_d=FORWARD_D,
    backward_k=BACKWARD_K,
    backward_d=BACKWARD_D,
    elastic_radius=ELASTIC_RADIUS,
    elastic_first_letter_radius=ELASTIC_FIRST_LETTER_RADIUS,
)

def cell_key(face: str, cell: dict) -> str:
    base = f"{cell['col']},{cell['row']}"
    return base if face == "L" else f"N:{base}"

def _perturb_cells(row: int, col: int, rows: int, cols: int) -> List[Tuple[int, int]]:
    """Generate forward traversal + backward perturbation + elastic cloud coordinates."""
    coords: List[Tuple[int, int]] = []
    seen = set()

    def add(r: int, c: int):
        nr = ((int(r) - 1) % rows) + 1
        nc = int(c) % cols
        if (nr, nc) not in seen:
            seen.add((nr, nc))
            coords.append((nr, nc))

    # 1. Forward traversal (K steps, forward_d)
    for k in range(CRAWLER_K):
        add(row + k * FORWARD_D, col + k)

    # 2. Backward perturbation (backward_k steps, backward_d)
    for bk in range(1, BACKWARD_K + 1):
        add(row - bk * BACKWARD_D, col)
        add(row - bk * BACKWARD_D, col - bk)

    return coords

def walk(text: str, lang: str = "en", entry: str = "word") -> List[str]:
    """Forward walk + backward perturbation + elastic cloud cell keys."""
    placement = CrawlerPlacement(text, lang, entry)
    params = placement.parameters()
    face = params.get("face")
    if face not in ("L", "N"):
        return []
    primary = placement.compute()["primary_cell"]
    rows, cols = CENTRAL_MEMORY_GRID.rows, CENTRAL_MEMORY_GRID.cols
    keys = [cell_key(face, {"row": r, "col": c}) for r, c in _perturb_cells(primary["row"], primary["col"], rows, cols)]
    for ec in elastic_cloud(params["L"], params["S"], params["c"], radius=ELASTIC_RADIUS, first_letter_radius=ELASTIC_FIRST_LETTER_RADIUS, C=cols, R=rows):
        k = cell_key(face, ec)
        if k not in keys:
            keys.append(k)
    return keys

def letter_entry(letter: str, lang: str = "en") -> Dict[str, Any] | None:
    s = str(letter or "").strip()
    if not s:
        return None
    idx = unit_index(s, lang)
    if idx is not None:
        kind = "N" if DIGIT_BASE <= idx < SYMBOL_BASE else ("S" if idx >= SYMBOL_BASE else "L")
        return {"kind": kind, "token_id": int(idx)}
    return None

def search_memory_grid(query: str, lang: str = "en", limit: int = 25) -> List[Dict[str, Any]]:
    """Query CENTRAL_MEMORY_GRID using forward traversal, backward perturbation & elastic cloud."""
    cached = CENTRAL_MEMORY_CACHE.get_retrieval(f"{lang}:{query}")
    if cached is not None:
        return cached[:limit]
    results: List[Dict[str, Any]] = []
    seen_docs = set()
    rows, cols = CENTRAL_MEMORY_GRID.rows, CENTRAL_MEMORY_GRID.cols

    for word in str(query or "").split():
        placed = place_text(word, lang, K=1)
        p = placed["primary_cell"]
        m = placed["marker"]
        coords = _perturb_cells(p["row"], p["col"], rows, cols)[:40]
        for ec in elastic_cloud(m["L"], m["S"], m["c"], radius=ELASTIC_RADIUS, first_letter_radius=ELASTIC_FIRST_LETTER_RADIUS, C=cols, R=rows):
            if (ec["row"], ec["col"]) not in coords:
                coords.append((ec["row"], ec["col"]))

        for r, c in coords:
            for h in CENTRAL_MEMORY_GRID.word_index.get((r, c), []):
                if h["doc_id"] not in seen_docs:
                    seen_docs.add(h["doc_id"])
                    results.append(h)
                if len(results) >= limit:
                    break
            if len(results) >= limit:
                break

    if results:
        CENTRAL_MEMORY_CACHE.set_retrieval(f"{lang}:{query}", results)
    return results[:limit]
