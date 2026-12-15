
"""
LOMINII-A3-INSTANCE-GRID
Tenant instance grid: org phone or personal phone snapshot.
Seed/train platform grid is NEVER used for user RAG crawl.
Workers share org instance; personal_brainstorm uses user phone instance.
"""
from __future__ import annotations
import os
from pathlib import Path
from typing import Any, Optional

def _root(base: Optional[str] = None) -> Path:
    """Prefer env; else writable local. Never require /var on Termux."""
    if base:
        r = Path(base)
    else:
        env = os.environ.get("ACCD_MEMORY_ROOT") or os.environ.get("ACCD_MODEL_DIR")
        if env:
            r = Path(env)
        else:
            # local / Termux: project-relative or home (not /var)
            candidates = [
                Path.home() / "accd_memory",
                Path.cwd() / "data" / "accd_memory",
                Path("/var/data/accd_memory"),  # Render/prod only if writable
            ]
            r = None
            for c in candidates:
                try:
                    c.mkdir(parents=True, exist_ok=True)
                    test = c / ".write_test"
                    test.write_text("ok", encoding="utf-8")
                    test.unlink(missing_ok=True)
                    r = c
                    break
                except Exception:
                    continue
            if r is None:
                r = Path.home() / "accd_memory"
                r.mkdir(parents=True, exist_ok=True)
    return Path(r) / "instances"

def instance_path(owner_key: str, base: Optional[str] = None) -> Path:
    safe = "".join(c if c.isalnum() or c in "-_" else "_" for c in str(owner_key or "anon"))[:120]
    return _root(base) / safe / "grid.pkl"

def load_instance_grid(owner_key: str, *, create_if_missing: bool = True, base: Optional[str] = None):
    path = instance_path(owner_key, base)
    if path.is_file():
        try:
            from lominii_platform.memory.memory_grid import load_grid
        except Exception:
            from memory_grid import load_grid
        return load_grid(str(path))
    if not create_if_missing:
        return None
    # bootstrap from platform snapshot if present, else empty
    try:
        from memory.platform_grid import load_platform_grid
        plat = load_platform_grid(require_docs=False, allow_empty=True)
    except Exception:
        plat = None
    try:
        from lominii_platform.memory.memory_grid import MemoryGrid, save_grid, GRID_ROWS, GRID_COLS
    except Exception:
        from memory_grid import MemoryGrid, save_grid
        GRID_ROWS, GRID_COLS = 64, 1331
    if plat is not None and getattr(plat, "documents", None):
        # shallow copy docs into new grid
        g = MemoryGrid(rows=getattr(plat, "rows", GRID_ROWS), cols=getattr(plat, "cols", GRID_COLS))
        try:
            for did, doc in (plat.documents or {}).items():
                if isinstance(doc, dict) and doc.get("text"):
                    g.add_document(
                        doc["text"],
                        lang=doc.get("lang") or doc.get("language") or "en",
                        source=doc.get("source") or "snapshot:platform",
                        metadata=dict(doc.get("metadata") or {}),
                    )
        except Exception as e:
            print("[instance_grid] snapshot copy:", type(e).__name__, e)
            g = MemoryGrid(rows=GRID_ROWS, cols=GRID_COLS)
    else:
        g = MemoryGrid(rows=GRID_ROWS, cols=GRID_COLS)
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        save_grid(g, str(path))
    except Exception as e:
        print("[instance_grid] save:", type(e).__name__, e)
    return g

def save_instance_grid(owner_key: str, grid, base: Optional[str] = None) -> str:
    path = instance_path(owner_key, base)
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        from lominii_platform.memory.memory_grid import save_grid
    except Exception:
        from memory_grid import save_grid
    return str(save_grid(grid, str(path)))

def resolve_instance_owner(*, phone: str = "", org_phone: str = "", org_id: str = "", room_kind: str = "") -> str:
    """Org rooms -> org_phone; personal -> user phone. Never platform."""
    rk = (room_kind or "").lower()
    if org_phone and rk not in ("personal_brainstorm", "personal", ""):
        return f"org:{org_phone}"
    if org_phone and rk in ("organization", "department", "team", "meeting", "group"):
        return f"org:{org_phone}"
    if phone:
        return f"user:{phone}"
    if org_id:
        return f"orgid:{org_id}"
    return "user:anon"

def crawl_instance_context(query: str, owner_key: str, *, lang: str = "en", limit: int = 24) -> str:
    grid = load_instance_grid(owner_key, create_if_missing=True)
    if grid is None:
        return ""
    try:
        from grid_crawler import crawl_query
    except Exception:
        try:
            from lominii_platform.memory.grid_crawler import crawl_query
        except Exception:
            return ""
    try:
        raw = crawl_query(grid, query, lang=lang, limit=limit)
    except Exception as e:
        print("[instance_grid] crawl:", type(e).__name__, e)
        return ""
    candidates = []
    if isinstance(raw, dict):
        candidates = raw.get("candidates") or raw.get("full_query") or []
    elif isinstance(raw, list):
        candidates = raw
    parts, seen = [], set()
    for c in (candidates or [])[:limit]:
        if not isinstance(c, dict):
            continue
        t = (c.get("text") or "").strip()
        doc_id = c.get("doc_id")
        if not t and doc_id is not None and hasattr(grid, "documents"):
            doc = grid.documents.get(int(doc_id)) if not isinstance(doc_id, str) else grid.documents.get(doc_id)
            if isinstance(doc, dict):
                t = (doc.get("text") or "").strip()
        if t and t not in seen:
            seen.add(t)
            parts.append(t[:800])
    return "\n\n".join(parts)

# LOMINII-PROVISION-LOAD
def _phone_uid(phone: str) -> str:
    try:
        from memory.owner_identity import phone_uid
        return phone_uid(phone) or str(phone or "").strip()
    except Exception:
        return str(phone or "").strip()


def provision_instance(*, kind: str, phone: str, publish_b2: bool = True) -> dict:
    """
    Signup / org-create: platform snapshot -> instance grid -> local save -> B2 grid + vocab/weights.
    kind: user | org. phone: user phone or org phone (== admin phone).
    """
    kind = "org" if str(kind) == "org" else "user"
    uid = _phone_uid(phone)
    out = {"ok": False, "kind": kind, "owner_id": uid, "path": None, "b2_grid": None, "b2_weights": None}
    if not uid:
        out["error"] = "empty phone_uid"
        return out
    owner_key = f"{kind}:{uid}"
    # Prefer create_instance_grid if present (platform versioned snapshot)
    path = None
    try:
        from lominii_platform.memory.instance_grid import OwnerRef, create_instance_grid, grid_path  # may be same module
    except Exception:
        OwnerRef = None
        create_instance_grid = None
        grid_path = None
    try:
        if create_instance_grid is not None and OwnerRef is not None:
            owner = OwnerRef(kind, uid)
            import os
            path = create_instance_grid(
                owner,
                platform_version=int(os.environ.get("ACCD_PLATFORM_GRID_VERSION") or "1"),
                allow_empty_if_no_platform=True,
            )
            path = str(path)
        else:
            g = load_instance_grid(owner_key, create_if_missing=True)
            path = save_instance_grid(owner_key, g)
        out["path"] = path
        out["ok"] = True
    except Exception as e:
        out["error"] = f"{type(e).__name__}: {e}"
        print("[provision]", out["error"])
        return out

    if publish_b2 and path:
        try:
            from memory.b2_grid_layout import publish_instance_grid_file
            from pathlib import Path as P
            if P(path).is_file():
                out["b2_grid"] = publish_instance_grid_file(kind, uid, path)
        except Exception as e:
            print("[provision] b2 grid", type(e).__name__, e)
        try:
            from model.weight_resolve import ensure_platform_weights_from_hf, publish_instance_weights_to_b2
            ensure_platform_weights_from_hf()
            out["b2_weights"] = publish_instance_weights_to_b2(kind, uid)
        except Exception as e:
            print("[provision] b2 weights", type(e).__name__, e)
    return out


def load_instance_for_login(*, phone: str, org_phone: str = "", account_type: str = "") -> dict:
    """
    Login: restore instance grid from local signup path or B2; pull vocab/weights for owner.
    Workers with org_phone use org instance; regular users use user instance.
    """
    import os
    from pathlib import Path as P
    kind = "org" if (org_phone or (account_type or "").lower() in ("admin", "org")) else "user"
    uid = _phone_uid(org_phone if kind == "org" else phone)
    out = {"ok": False, "kind": kind, "owner_id": uid, "grid_path": None, "weight_dir": None, "source": None}
    if not uid:
        out["error"] = "empty owner"
        return out
    owner_key = f"{kind}:{uid}"

    # 1) try B2 grid -> local
    try:
        from memory.b2_grid_layout import instance_grid_key
        from storage.b2 import b2_get_bytes, b2_enabled
        if b2_enabled():
            key = instance_grid_key(kind, uid)
            data = b2_get_bytes(key)
            if data:
                path = instance_path(owner_key)
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(data)
                out["grid_path"] = str(path)
                out["source"] = "b2_grid"
                print("[login] instance grid from B2", key, "->", path)
    except Exception as e:
        print("[login] b2 grid", type(e).__name__, e)

    # 2) local / create from platform snapshot if still missing
    try:
        g = load_instance_grid(owner_key, create_if_missing=True)
        if not out.get("grid_path"):
            out["grid_path"] = str(instance_path(owner_key))
            out["source"] = out.get("source") or "local_or_snapshot"
        out["docs"] = len(getattr(g, "documents", {}) or {})
        out["ok"] = True
    except Exception as e:
        out["error"] = f"{type(e).__name__}: {e}"
        print("[login] load grid", out["error"])

    # 3) weights + vocab: instance B2 first, else platform
    try:
        from model.weight_resolve import resolve_weight_dir, pull_instance_weights_from_b2, ensure_platform_weights_from_hf
        local = pull_instance_weights_from_b2(kind, uid)
        if local is not None:
            out["weight_dir"] = str(local)
            out["weight_source"] = "instance_b2"
        else:
            ensure_platform_weights_from_hf()
            d, src = resolve_weight_dir(kind=kind, phone_uid=uid)
            out["weight_dir"] = str(d)
            out["weight_source"] = src
            # write-through so next login is tenant-local
            try:
                from model.weight_resolve import publish_instance_weights_to_b2
                publish_instance_weights_to_b2(kind, uid, src_dir=str(d))
            except Exception:
                pass
    except Exception as e:
        print("[login] weights", type(e).__name__, e)
    return out

class InstanceGridError(RuntimeError):
    pass

GRID_NAME = "grid.pkl"

class OwnerRef:
    def __init__(self, kind: str, owner_id: str):
        self.kind = "org" if str(kind) == "org" else "user"
        self.id = str(owner_id or "").strip()
        if not self.id:
            raise InstanceGridError("owner_id is required")
        self.key = f"{self.kind}:{self.id}"

def instance_dir(owner: OwnerRef, base: Optional[str] = None) -> Path:
    if not isinstance(owner, OwnerRef):
        owner = OwnerRef("user", str(owner))
    safe = "".join(c if c.isalnum() or c in "-_" else "_" for c in owner.id)[:120]
    return _root(base) / owner.kind / safe

def grid_path(owner, base: Optional[str] = None) -> Path:
    if isinstance(owner, OwnerRef):
        return instance_dir(owner, base) / GRID_NAME
    return instance_path(str(owner), base)

def _validate_grid_snapshot(path: Path) -> None:
    import json
    p = Path(path)
    if not p.is_file() or p.stat().st_size == 0:
        raise InstanceGridError(f"missing or empty grid snapshot: {p}")
    data = json.loads(p.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or "documents" not in data:
        raise InstanceGridError(f"malformed grid snapshot: {p}")

def create_instance_grid(owner, platform_version: int = 1, allow_empty_if_no_platform: bool = True, base: Optional[str] = None) -> Path:
    if not isinstance(owner, OwnerRef):
        owner = OwnerRef("user", str(owner))
    target = grid_path(owner, base)
    target.parent.mkdir(parents=True, exist_ok=True)
    g = load_instance_grid(owner.key, create_if_missing=True, base=base)
    if not allow_empty_if_no_platform and not getattr(g, "documents", None):
        raise InstanceGridError(f"platform snapshot empty for {owner.key}")
    from lominii_platform.memory.memory_grid import save_grid
    save_grid(g, str(target))
    return target

def snapshot_instance_grid(owner: OwnerRef, *, uploader=None, base: Optional[str] = None) -> str:
    import time
    from lominii_platform.memory.artifact_policy import check_b2_key, gzip_file
    src = grid_path(owner, base)
    _validate_grid_snapshot(src)
    ts = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    gz = instance_dir(owner, base) / "snapshots" / f"{ts}.json.gz"
    gzip_file(src, gz)
    key = check_b2_key(f"snapshots/{owner.kind}/{owner.id}/{ts}.json.gz")
    if uploader is not None:
        uploader(key, str(gz))
    return key
