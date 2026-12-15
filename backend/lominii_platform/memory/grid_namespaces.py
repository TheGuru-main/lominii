"""
Surfaces inside an org|user instance MemoryGrid.

DBase, SheetS, CollabSheet, Presentations, Codespace are NOT separate global
brains. They are marked namespaces (grids-in-grid) on the owner instance grid
so members / AI can scope workflow, schedules, and monitoring by marker.

Owner key remains phone UID: org:<phone> | user:<phone>.

Markers (metadata.grid_ns):
  dbase | sheets | collabsheet | presentations | codespace | schedule | workflow

Each record should carry:
  grid_ns, object_name, doc_uid (letter-chain), description,
  owner_phone_uid, workspace_id (optional), start_row (placement if any)
"""
from __future__ import annotations
from typing import Any, Dict, List, Optional

NAMESPACES = (
    "dbase",
    "sheets",
    "collabsheet",
    "presentations",
    "codespace",
    "schedule",
    "workflow",
)

MARKER_PREFIX = {
    "dbase": "ns:dbase",
    "sheets": "ns:sheets",
    "collabsheet": "ns:collab",
    "presentations": "ns:pres",
    "codespace": "ns:codespace",
    "schedule": "ns:schedule",
    "workflow": "ns:workflow",
}


def assert_ns(ns: str) -> str:
    ns = (ns or "").strip().lower()
    if ns not in NAMESPACES:
        raise ValueError(f"unknown grid namespace {ns!r}; expected one of {NAMESPACES}")
    return ns


def build_metadata(
    *,
    ns: str,
    object_name: str,
    doc_uid: str = "",
    description: str = "",
    owner_phone_uid: str = "",
    workspace_id: str = "",
    start_row: Optional[int] = None,
    start_col: Optional[int] = None,
    extra: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    ns = assert_ns(ns)
    meta = {
        "grid_ns": ns,
        "marker": MARKER_PREFIX[ns],
        "object_name": object_name,
        "doc_uid": doc_uid,
        "description": description or "",
        "owner_phone_uid": owner_phone_uid or "",
        "workspace_id": str(workspace_id or ""),
        "start_row": start_row,
        "start_col": start_col,
    }
    if extra:
        meta.update(extra)
    return meta


def place_in_owner_grid(
    grid,
    *,
    ns: str,
    object_name: str,
    text: str,
    description: str = "",
    owner_phone_uid: str = "",
    workspace_id: str = "",
    lang: str = "en",
    extra: Optional[Dict[str, Any]] = None,
    replace_existing: bool = True,
) -> Any:
    """
    Single write path for DBase/Sheets/Collab/Pres into the owner instance grid.

    - Namespace (ns) is a surface marker only.
    - Placement ONLY via gsp_chain.content_place_from_name (full uid_chain → S=abs → start_row).
    - doc_uid = full serialized chain (letters + digit markers + code symbol ids).
    - Dedupe key: (grid_ns, doc_uid) within this owner grid.
    """
    if grid is None:
        raise RuntimeError("owner grid required")
    ns = assert_ns(ns)
    try:
        from lominii_platform.gsp_chain import validate_resource_name
        object_name = validate_resource_name(object_name, what="object name")
    except Exception as e:
        raise ValueError(f"invalid object name: {e}") from e

    # M4.1 — single place path: content_place_from_name only (full uid_chain + abs S)
    start_row = None
    start_col = None
    doc_uid = ""
    place_info = {}
    try:
        from lominii_platform.gsp_chain import content_place_from_name
        place_info = content_place_from_name(object_name, lang=lang) or {}
        start_row = int(place_info.get("start_row") or 0) or None
        if place_info.get("start_col") is not None:
            start_col = int(place_info["start_col"])
        elif place_info.get("c") is not None:
            start_col = int(place_info["c"])
        doc_uid = str(
            place_info.get("uid")
            or place_info.get("uid_str")
            or ""
        )
        if not doc_uid:
            raise RuntimeError("content_place returned empty uid")
    except Exception as e:
        print("[ns] gsp content_place:", type(e).__name__, e)
        raise ValueError(f"GSP place failed for {object_name!r}: {e}") from e

    body = text or description or object_name
    _extra = dict(extra or {})
    if place_info:
        _extra.setdefault("gsp_S", place_info.get("S"))
        _extra.setdefault("gsp_L", place_info.get("L"))
        _extra.setdefault("gsp_c", place_info.get("c"))
        _extra.setdefault("gsp_lang", place_info.get("lang"))
        _extra.setdefault("digit_markers", place_info.get("digit_markers") or [])
        _extra.setdefault("symbol_uids", place_info.get("symbol_uids") or [])
        _extra.setdefault("place_source", place_info.get("source") or "content_place_from_name")
    meta = build_metadata(
        ns=ns,
        object_name=object_name,
        doc_uid=str(doc_uid),
        description=description,
        owner_phone_uid=owner_phone_uid,
        workspace_id=workspace_id,
        start_row=start_row,
        start_col=start_col,
        extra=_extra,
    )
    meta["source_marker"] = MARKER_PREFIX[ns]
    meta["doc_uid"] = str(doc_uid)

    docs = getattr(grid, "documents", None) or {}
    idx_uid, idx_name = _ns_indexes(grid)
    existing_id = idx_uid.get((ns, str(doc_uid))) or idx_name.get((ns, object_name.lower()))

    if existing_id is not None and not replace_existing:
        return {
            "doc_id": existing_id,
            "doc_uid": doc_uid,
            "start_row": start_row,
            "start_col": start_col,
            "object_name": object_name,
            "ns": ns,
            "deduped": True,
            "replaced": False,
        }

    if hasattr(grid, "add_document"):
        if existing_id is not None and replace_existing and isinstance(docs, dict):
            # Replace body/meta; keep same id when possible
            try:
                docs[existing_id] = {
                    **(docs.get(existing_id) or {}),
                    "text": body,
                    "metadata": meta,
                    "source": MARKER_PREFIX[ns],
                }
                doc_id = existing_id
            except Exception:
                doc_id = grid.add_document(body, lang=lang, source=MARKER_PREFIX[ns], metadata=meta)
        else:
            doc_id = grid.add_document(body, lang=lang, source=MARKER_PREFIX[ns], metadata=meta)
        _ns_index_put(grid, ns=ns, doc_uid=str(doc_uid), object_name=object_name, doc_id=doc_id)
        return {
            "doc_id": doc_id,
            "doc_uid": doc_uid,
            "start_row": start_row,
            "start_col": start_col,
            "object_name": object_name,
            "ns": ns,
            "deduped": existing_id is not None,
            "replaced": existing_id is not None and replace_existing,
        }
    raise RuntimeError("grid has no add_document")



def list_namespace(grid, ns: str, *, workspace_id: str = "") -> List[Dict[str, Any]]:
    """List documents in a namespace on this owner grid (for member/AI monitor)."""
    ns = assert_ns(ns)
    out: List[Dict[str, Any]] = []
    docs = getattr(grid, "documents", None) or {}
    if isinstance(docs, dict):
        items = docs.values()
    else:
        items = docs
    for doc in items:
        if not isinstance(doc, dict):
            continue
        meta = doc.get("metadata") or doc.get("meta") or {}
        if meta.get("grid_ns") != ns and doc.get("source") != MARKER_PREFIX[ns]:
            # also accept source string
            if not str(doc.get("source") or "").startswith("ns:" + ns[:4]):
                if meta.get("marker") != MARKER_PREFIX[ns]:
                    continue
        if workspace_id and str(meta.get("workspace_id") or "") not in ("", str(workspace_id)):
            continue
        out.append({
            "object_name": meta.get("object_name") or doc.get("id"),
            "doc_uid": meta.get("doc_uid"),
            "description": meta.get("description") or "",
            "start_row": meta.get("start_row"),
            "start_col": meta.get("start_col"),
            "workspace_id": meta.get("workspace_id"),
            "owner_phone_uid": meta.get("owner_phone_uid"),
            "grid_ns": ns,
            "media_type": meta.get("media_type") or "text",
            "mime": meta.get("mime") or "",
            "filename": meta.get("filename") or "",
            "payload_ref": meta.get("payload_ref") or "",
            "text_preview": (doc.get("text") or "")[:200],
            "meta": {
                "media_type": meta.get("media_type"),
                "mime": meta.get("mime"),
                "filename": meta.get("filename"),
                "description": meta.get("description"),
            },
        })
    return out


def monitor_workflow(grid, *, workspace_id: str = "") -> Dict[str, List[Dict[str, Any]]]:
    """Aggregate all surface namespaces for org member / AI monitoring."""
    return {ns: list_namespace(grid, ns, workspace_id=workspace_id) for ns in NAMESPACES}


def _ns_indexes(grid):
    docs = getattr(grid, "documents", None) or {}
    cur_len = len(docs)
    cache = getattr(grid, "_accd_ns_cache", None)
    if isinstance(cache, dict) and cache.get("len") == cur_len:
        return cache["by_uid"], cache["by_name"]
    by_uid, by_name = {}, {}
    items = docs.items() if isinstance(docs, dict) else enumerate(docs)
    for did, doc in items:
        if not isinstance(doc, dict):
            continue
        m = doc.get("metadata") or doc.get("meta") or {}
        gns = m.get("grid_ns")
        if not gns:
            continue
        if m.get("doc_uid"):
            by_uid[(gns, str(m["doc_uid"]))] = did
        if m.get("object_name"):
            by_name[(gns, str(m["object_name"]).lower())] = did
    try:
        grid._accd_ns_cache = {"len": cur_len, "by_uid": by_uid, "by_name": by_name}
    except Exception:
        pass
    return by_uid, by_name

def _ns_index_put(grid, *, ns: str, doc_uid: str, object_name: str, doc_id: Any) -> None:
    by_uid, by_name = _ns_indexes(grid)
    if doc_uid:
        by_uid[(ns, str(doc_uid))] = doc_id
    if object_name:
        by_name[(ns, str(object_name).lower())] = doc_id
    try:
        grid._accd_ns_cache = {"len": len(getattr(grid, "documents", None) or {}), "by_uid": by_uid, "by_name": by_name}
    except Exception:
        pass

def _query_words(text: str) -> set[str]:
    import re as _re
    return {w.lower() for w in _re.findall(r"[A-Za-z0-9_]+", str(text or "")) if len(w) >= 2}

def multifetch_from_start_row(grid, query: str, *, ns: Optional[str] = None, workspace_id: str = "", lang: str = "en", K: int = 250, D: int = 3, limit: int = 25) -> Dict[str, Any]:
    q = str(query or "").strip()
    if not q or grid is None:
        return {"start_row": 1, "K": K, "D": D, "matches": []}
    if ns:
        ns = assert_ns(ns)
    from lominii_platform.gsp_chain import content_place_from_name, R_ROWS
    place = content_place_from_name(q, lang=lang) or {}
    start_row = int(place.get("start_row") or 1)
    R = int(R_ROWS or 64)
    q_words = _query_words(q)
    docs = getattr(grid, "documents", None) or {}
    storage_idx = getattr(grid, "storage_index", None) or {}
    visited_rows, seen_rows, candidate_ids, seen_ids = [], set(), [], set()
    for k in range(max(1, int(K))):
        rk = ((start_row - 1 + k * int(D)) % R) + 1
        if rk not in seen_rows:
            seen_rows.add(rk)
            visited_rows.append(rk)
            for entry in (storage_idx.get(rk) or []):
                did = entry.get("id") if isinstance(entry, dict) else entry
                if did is not None and did not in seen_ids:
                    seen_ids.add(did)
                    candidate_ids.append(did)
    items = docs.items() if isinstance(docs, dict) else enumerate(docs)
    for did, doc in items:
        if did in seen_ids or not isinstance(doc, dict):
            continue
        m = doc.get("metadata") or doc.get("meta") or {}
        if ns and m.get("grid_ns") != ns:
            continue
        seen_ids.add(did)
        candidate_ids.append(did)
    scored = []
    for did in candidate_ids:
        doc = docs.get(did) if isinstance(docs, dict) else (docs[did] if isinstance(did, int) and did < len(docs) else None)
        if not isinstance(doc, dict):
            continue
        meta = doc.get("metadata") or doc.get("meta") or {}
        if ns and meta.get("grid_ns") != ns:
            continue
        if workspace_id and str(meta.get("workspace_id") or "") not in ("", str(workspace_id)):
            continue
        body = str(doc.get("text") or "")
        obj_name = str(meta.get("object_name") or "")
        desc = str(meta.get("description") or "")
        doc_words = _query_words(f"{obj_name} {desc} {body}")
        overlap = q_words & doc_words
        exact_name = q.lower() in obj_name.lower() or q.lower() in body.lower()
        if not overlap and not exact_name:
            continue
        score = (len(overlap) / max(len(q_words), 1)) + (1.0 if exact_name else 0.0)
        scored.append((score, {"doc_id": did, "object_name": obj_name or str(did), "doc_uid": meta.get("doc_uid") or "", "description": desc, "start_row": meta.get("start_row"), "start_col": meta.get("start_col"), "grid_ns": meta.get("grid_ns") or "", "workspace_id": meta.get("workspace_id") or "", "matched_words": sorted(overlap), "score": round(score, 4), "text_preview": body[:240]}))
    scored.sort(key=lambda pair: (-pair[0], str(pair[1].get("object_name") or "")))
    return {"start_row": start_row, "start_col": place.get("start_col"), "K": int(K), "D": int(D), "rows_scanned": len(visited_rows), "matches": [r for _, r in scored[:max(1, int(limit))]]}

def lookup_by_name(grid, ns: str, object_name: str, *, lang: str = "en", workspace_id: str = "") -> Optional[Dict[str, Any]]:
    ns = assert_ns(ns)
    raw_q = str(object_name or "").strip()
    try:
        from lominii_platform.gsp_chain import content_place_from_name, validate_resource_name
        clean_name = validate_resource_name(raw_q, what="object name")
        place = content_place_from_name(clean_name, lang=lang) or {}
        doc_uid = str(place.get("uid") or place.get("uid_str") or "")
    except Exception:
        clean_name, place, doc_uid = raw_q, {}, ""
    docs = getattr(grid, "documents", None) or {}
    by_uid, by_name = _ns_indexes(grid)
    did = by_uid.get((ns, doc_uid)) or by_name.get((ns, clean_name.lower()))
    mf = multifetch_from_start_row(grid, raw_q, ns=ns, workspace_id=workspace_id, lang=lang, K=250, D=3, limit=15)
    if did is not None:
        doc = docs.get(did) if isinstance(docs, dict) else (docs[did] if isinstance(did, int) and did < len(docs) else None)
        if isinstance(doc, dict):
            meta = doc.get("metadata") or doc.get("meta") or {}
            if not workspace_id or str(meta.get("workspace_id") or "") in ("", str(workspace_id)):
                return {"doc_id": did, "object_name": meta.get("object_name") or clean_name, "doc_uid": meta.get("doc_uid") or doc_uid, "description": meta.get("description") or "", "start_row": meta.get("start_row") or place.get("start_row"), "start_col": meta.get("start_col") or place.get("start_col"), "workspace_id": meta.get("workspace_id"), "owner_phone_uid": meta.get("owner_phone_uid"), "grid_ns": ns, "text_preview": (doc.get("text") or "")[:200], "placement": {"start_row": place.get("start_row") or meta.get("start_row"), "start_col": place.get("start_col") or meta.get("start_col"), "doc_uid": doc_uid or meta.get("doc_uid")}, "multifetch": mf["matches"]}
    if mf["matches"]:
        top = dict(mf["matches"][0])
        top["placement"] = {"start_row": top.get("start_row") or mf["start_row"], "start_col": top.get("start_col") or mf.get("start_col") or 0, "doc_uid": top.get("doc_uid") or doc_uid}
        top["multifetch"] = mf["matches"]
        return top
    return None
