
"""Frontline addressable IDs — never expose SQL UUID to clients."""
from __future__ import annotations
import re
from typing import Optional

try:
    from memory.owner_identity import phone_uid
except Exception:
    try:
        from owner_identity import phone_uid
    except Exception:
        def phone_uid(phone, default_country="NG"):
            return (phone or "").strip()

def slugify(name: str, max_len: int = 48) -> str:
    s = (name or "").strip().lower()
    s = re.sub(r"[^a-z0-9]+", "-", s)
    s = re.sub(r"-+", "-", s).strip("-")
    if not s:
        s = "room"
    return s[:max_len]

def room_public_id(*, project_name: str, owner_phone: str, org_phone: str = "") -> str:
    """room:<phone>:<slug> — org rooms use org phone as owner segment."""
    phone = phone_uid(org_phone) if org_phone else phone_uid(owner_phone)
    if not phone:
        phone = "unknown"
    return f"room:{phone}:{slugify(project_name)}"

def brain_public_id_user(user_phone: str) -> str:
    """Regular user brain = phone only."""
    p = phone_uid(user_phone)
    return f"brain:{p}" if p else "brain:unknown"

def brain_public_id_room(*, project_name: str, creator_phone: str, org_phone: str = "") -> str:
    """Room brain = same spine as room id (phone + name), not UUID."""
    rid = room_public_id(project_name=project_name, owner_phone=creator_phone, org_phone=org_phone)
    return rid.replace("room:", "brain:", 1)

def org_frontline_id(org_phone: str) -> str:
    p = phone_uid(org_phone)
    return f"org:{p}" if p else "org:unknown"
