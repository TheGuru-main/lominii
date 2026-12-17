"""Behavioral telemetry & adaptive user mastery engine for Lominii."""
from __future__ import annotations
import time
from typing import Any, Dict, List
from lominii_platform.ingest import CENTRAL_MEMORY_CACHE

def record_behavioral_signal(identity: str, events: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Process tap, scroll_depth, dwell_ms, word_tap, and news_read events."""
    user_key = f"profile_telemetry:{identity or 'guest'}"
    profile = CENTRAL_MEMORY_CACHE.get_ltm(user_key) or {
        "topics": {},
        "total_dwell_ms": 0,
        "max_scroll_avg": 0.0,
        "word_taps": 0,
        "queries": [],
        "mastery_level": "explorer",
        "updated_at": time.time(),
    }

    scroll_samples: List[float] = []
    for ev in events or []:
        etype = str(ev.get("type") or "")
        topic = str(ev.get("topic") or ev.get("query") or "").strip().lower()[:80]
        dwell = max(0, int(ev.get("dwell_ms") or 0))
        scroll = float(ev.get("scroll_pct") or 0.0)

        if topic:
            t_stats = profile["topics"].setdefault(topic, {"hits": 0, "dwell_ms": 0, "scroll": 0.0})
            t_stats["hits"] += 1
            t_stats["dwell_ms"] += dwell
            t_stats["scroll"] = max(t_stats["scroll"], scroll)
            if topic not in profile["queries"]:
                profile["queries"] = ([topic] + profile["queries"])[:25]

        profile["total_dwell_ms"] += dwell
        if scroll > 0:
            scroll_samples.append(scroll)
        if etype == "word_tap":
            profile["word_taps"] += 1

    if scroll_samples:
        avg_s = sum(scroll_samples) / len(scroll_samples)
        profile["max_scroll_avg"] = round((profile["max_scroll_avg"] + avg_s) / 2, 1)

    # Derive adaptive comprehension tier from reading depth & dwell time
    dwell_sec = profile["total_dwell_ms"] / 1000.0
    if dwell_sec >= 180 and profile["max_scroll_avg"] >= 60:
        profile["mastery_level"] = "deep_researcher"
    elif dwell_sec >= 45 or len(profile["topics"]) >= 4:
        profile["mastery_level"] = "practitioner"
    else:
        profile["mastery_level"] = "explorer"

    profile["updated_at"] = time.time()
    CENTRAL_MEMORY_CACHE.set_ltm(user_key, profile)
    return profile

def get_user_adaptive_profile(identity: str) -> Dict[str, Any]:
    return CENTRAL_MEMORY_CACHE.get_ltm(f"profile_telemetry:{identity or 'guest'}") or {
        "topics": {},
        "total_dwell_ms": 0,
        "max_scroll_avg": 0.0,
        "word_taps": 0,
        "queries": [],
        "mastery_level": "explorer",
    }
