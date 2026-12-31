"""Intent & Intuition Analyzer – subject extraction, archetype routing, tone, depth & SERP plan."""
from __future__ import annotations

import re
from .content_filter import is_blocked

WORKSPACE_KEYWORDS = {
    "edu": [
        "classroom", "assignment", "lesson", "curriculum", "teacher", "student",
        "exam", "waec", "jamb", "neco", "bece", "subject", "topic", "concept",
        "mastery", "cbt", "ssc", "school", "university", "library", "bookshop",
        "syllabus", "education sector",
    ],
    "social": [
        "friend", "follow", "message", "chat", "profile", "post", "comment",
        "community", "group", "share", "like", "notification",
    ],
    "games": [
        "ludo", "chess", "draft", "snooker", "game", "play", "match", "tournament",
        "leaderboard", "score", "win", "lose", "coin", "lominii play",
    ],
    "shop": [
        "buy", "shop", "market", "price", "order", "delivery", "near me", "merchant",
        "catalog", "product", "store", "shop near me", "how much",
    ],
    "search": [],
}

DOMAIN_KEYWORDS = {
    "medical":     ["diagnosis", "treatment", "symptom", "surgery", "disease", "patient", "clinical", "pharmacy", "drug", "dosage", "fever", "pain"],
    "legal":       ["law", "court", "attorney", "legal", "statute", "regulation", "compliance", "lawsuit", "judge", "contract", "constitution"],
    "education":   ["homework", "explain", "definition", "learn", "teach", "curriculum", "classroom", "student", "school", "waec", "jamb", "education sector"],
    "sports":      ["football", "basketball", "tennis", "goal", "match", "tournament", "player", "league", "championship", "afcon", "premier league", "soccer"],
    "business":    ["stock", "revenue", "profit", "market", "economy", "investment", "trade", "finance", "entrepreneur", "inflation", "naira", "founder"],
    "agriculture": ["crop", "farm", "harvest", "soil", "livestock", "fertilizer", "agriculture", "irrigation", "poultry", "cassava", "maize"],
    "technology":  ["code", "software", "ai", "blockchain", "server", "api", "programming", "app", "cloud", "database", "python", "algorithm", "architecture"],
    "religious":   ["prayer", "quran", "islam", "allah", "surah", "zakat", "mosque", "hadith", "sunnah", "ramadan"],
    "news":        ["breaking", "headlines", "latest", "report", "update", "today", "journal", "news", "happening", "current"],
}

GSP_PARAMS = {
    "search":  {"K": 5, "D": 8},
    "social":  {"K": 3, "D": 16},
    "edu":     {"K": 7, "D": 8},
    "games":   {"K": 5, "D": 8},
    "shop":    {"K": 5, "D": 12},
    "general": {"K": 5, "D": 8},
}

_EXPERT_MARKERS = {
    "architecture", "latency", "throughput", "asynchronous", "kernel", "protocol",
    "schema", "eigenvalue", "differential", "distributed", "compiler", "cryptographic",
    "benchmark", "optimization", "pipeline", "specification", "oauth", "sql", "api",
    "algorithm", "tensor", "heuristic", "mechanism", "pathophysiology", "jurisprudence",
}

_URGENT_DISTRESS_MARKERS = {
    "help", "urgent", "emergency", "stuck", "failing", "error", "broken", "panic",
    "scared", "sick", "bleeding", "pain", "deadline", "immediately", "asap", "lost",
}

_SUBJECT_PREFIX_RE = re.compile(
    r"^(?:"
    r"where\s+(?:is|are|was|were)\s+|"
    r"directions?\s+to\s+|map\s+of\s+|location\s+of\s+|"
    r"who\s+(?:is|are|was|were)\s+(?:the\s+founder\s+of\s+|the\s+ceo\s+of\s+|the\s+president\s+of\s+)?|"
    r"what\s+(?:is|are|was|were)\s+(?:the\s+)?|"
    r"define\s+|meaning\s+of\s+|definition\s+of\s+|"
    r"explain\s+|tell\s+me\s+about\s+|how\s+(?:does|do|to)\s+"
    r")",
    flags=re.IGNORECASE,
)
_SUBJECT_SUFFIX_RE = re.compile(
    r"(?:\s+(?:located|situated|found|meaning|definition|biography|history|today|now))+$",
    flags=re.IGNORECASE,
)

def extract_subject(text: str) -> str:
    raw = " ".join((text or "").strip().strip("?.!").split())
    if not raw:
        return ""
    cleaned = _SUBJECT_PREFIX_RE.sub("", raw).strip()
    cleaned = _SUBJECT_SUFFIX_RE.sub("", cleaned).strip()
    return cleaned if len(cleaned) >= 2 else raw

def _word_hits(text: str, keywords: list[str] | set[str]) -> int:
    t = (text or "").lower()
    hits = 0
    for kw in keywords:
        if " " in kw:
            if kw in t:
                hits += 1
        elif re.search(rf"(?<![a-z0-9]){re.escape(kw)}(?![a-z0-9])", t):
            hits += 1
    return hits

def detect_intent(text: str) -> str:
    best_intent, best_score = "search", 0
    for intent, keywords in WORKSPACE_KEYWORDS.items():
        if not keywords:
            continue
        score = _word_hits(text, keywords)
        if score > best_score:
            best_intent, best_score = intent, score
    return best_intent

def detect_domain(text: str) -> str:
    best_domain, best_score = "general", 0
    for domain, keywords in DOMAIN_KEYWORDS.items():
        score = _word_hits(text, keywords)
        if score > best_score:
            best_domain, best_score = domain, score
    return best_domain

def detect_tone_and_depth(text: str) -> dict:
    t = (text or "").strip()
    low = t.lower()
    words = re.findall(r"[a-z0-9']+", low)

    if _word_hits(low, _URGENT_DISTRESS_MARKERS) > 0 or "!!" in t:
        tone = "urgent_empathetic"
    elif low.startswith(("why ", "how ", "explain ", "compare ", "analyze ")):
        tone = "analytical_curious"
    elif len(words) <= 3:
        tone = "concise_direct"
    else:
        tone = "conversational_warm"

    expert_hits = _word_hits(low, _EXPERT_MARKERS)
    if expert_hits >= 2 or len(words) >= 18:
        depth = "expert"
    elif expert_hits == 1 or any(w in low for w in ("how to", "build", "implement", "debug", "vs", "difference")):
        depth = "practical"
    else:
        depth = "accessible"
    return {"tone": tone, "depth": depth}

def detect_query_archetype(text: str, domain: str) -> str:
    low = (text or "").strip().lower().strip("?.!")
    words = [w for w in low.split() if w]

    if re.search(r"\b(what time|current time|time in|today'?s date|what date)\b", low):
        return "time"
    if len(words) == 1 or low.startswith(("define ", "meaning of ", "definition of ", "synonym of ", "antonym of ")):
        return "definition"
    if low.startswith(("where is ", "where are ", "directions to ", "map of ", "location of ", "distance between ", "how far is ")) or low.endswith(" located"):
        return "place"
    if low.startswith(("who is ", "who was ", "who are ", "biography of ")) or "founder of" in low or "ceo of" in low:
        return "person"
    if domain == "news" or any(w in low for w in ("latest", "breaking", "news", "headline", "update on", "what happened")):
        return "current_events"
    if low.startswith(("how to ", "how do i ", "steps to ", "tutorial ", "watch ", "video of ")):
        return "how_to_visual"
    if " vs " in f" {low} " or low.startswith(("compare ", "difference between ")):
        return "comparison"
    return "exploratory"

def compute_serp_plan(text: str, subject: str, archetype: str, domain: str) -> dict:
    subj = subject or " ".join((text or "").split()).strip()
    words = [w for w in subj.split() if w]

    show_dictionary = archetype == "definition" or (len(words) == 1 and words[0].isalpha() and archetype not in ("place", "person", "time"))
    show_news = archetype in ("current_events", "person") or domain in ("news", "sports", "business")
    show_videos = archetype in ("how_to_visual", "exploratory", "person", "place", "sports") or domain in ("education", "technology", "agriculture")
    show_related_lexicon = show_dictionary

    panel_order = ["synthesis", "sources", "news", "videos", "dictionary"]
    if archetype == "place":
        panel_order = ["places", "synthesis", "sources", "videos", "news"]
    elif archetype == "person":
        panel_order = ["people", "synthesis", "videos", "news", "sources"]
    elif show_dictionary:
        panel_order = ["dictionary", "synthesis", "sources", "videos", "news"]
    elif show_news:
        panel_order = ["synthesis", "news", "sources", "videos", "dictionary"]

    if archetype == "place":
        hitl_prompts = [
            {"label": f"Directions to {subj}", "query": f"directions to {subj}", "kind": "place"},
            {"label": f"History & geography of {subj}", "query": f"history and geography of {subj}", "kind": "knowledge"},
            {"label": f"Latest news in {subj}", "query": f"latest news in {subj}", "kind": "news"},
        ]
    elif archetype == "person":
        hitl_prompts = [
            {"label": f"Biography & career of {subj}", "query": f"{subj} biography and major achievements", "kind": "person"},
            {"label": f"Videos & highlights of {subj}", "query": f"{subj} documentary and highlights", "kind": "videos"},
            {"label": f"Recent news about {subj}", "query": f"latest news about {subj}", "kind": "news"},
        ]
    elif len(words) == 1:
        hitl_prompts = [
            {"label": f"Define '{subj}'", "query": f"define {subj}", "kind": "dictionary"},
            {"label": f"Latest news on {subj}", "query": f"{subj} latest news", "kind": "news"},
            {"label": f"Deep overview of {subj}", "query": f"complete overview and examples of {subj}", "kind": "depth"},
        ]
    else:
        hitl_prompts = [
            {"label": f"Explain {subj} simply", "query": f"explain {subj} in simple everyday terms", "kind": "simplify"},
            {"label": f"Deep technical breakdown", "query": f"deep technical breakdown of {subj}", "kind": "depth"},
            {"label": f"Practical examples", "query": f"practical examples of {subj}", "kind": "action"},
        ]

    return {
        "subject": subj,
        "show_dictionary": show_dictionary,
        "show_news": show_news,
        "show_videos": show_videos,
        "show_related_lexicon": show_related_lexicon,
        "panel_order": panel_order,
        "hitl_prompts": hitl_prompts[:4],
    }

def analyze(text: str) -> dict:
    intent = detect_intent(text)
    domain = detect_domain(text)
    blocked = is_blocked(text)
    subject = extract_subject(text)
    tone_depth = detect_tone_and_depth(text)
    archetype = detect_query_archetype(text, domain)
    serp_plan = compute_serp_plan(text, subject, archetype, domain)
    gsp = GSP_PARAMS.get(intent, GSP_PARAMS["general"])
    return {
        "subject": subject,
        "intent": intent,
        "domain": domain,
        "blocked": blocked,
        "tone": tone_depth["tone"],
        "depth": tone_depth["depth"],
        "archetype": archetype,
        "serp_plan": serp_plan,
        "gsp_k": gsp["K"],
        "gsp_d": gsp["D"],
    }
