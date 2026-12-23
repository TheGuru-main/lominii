"""Offline-ish knowledge seeds: wiki topics to place on the MemoryGrid."""
from __future__ import annotations

# 3+ starters per domain — expand anytime
KNOWLEDGE_TOPICS: dict[str, list[str]] = {
    "education": [
        "Education", "Pedagogy", "Literacy", "STEM education", "Curriculum",
    ],
    "business": [
        "Business", "Entrepreneurship", "Supply chain", "Accounting", "Marketing",
    ],
    "geography": [
        "Geography", "Nigeria", "Africa", "Port Harcourt", "Niger Delta",
    ],
    "history": [
        "History of Nigeria", "History of Africa", "Industrial Revolution",
        "World War II", "Colonialism",
    ],
    "people": [
        "Chinua Achebe", "Wole Soyinka", "Ngozi Okonjo-Iweala",
        "Nelson Mandela", "Ada Lovelace",
    ],
    "science": [
        "Physics", "Biology", "Climate change", "Computer science", "Public health",
    ],
    "religion": [
        "Islam", "Christianity", "Quran", "Juz'", "African traditional religion",
    ],
    "sports": [
        "Association football", "Premier League", "FIFA World Cup",
        "Athletics", "Basketball",
    ],
}

def all_topic_titles() -> list[str]:
    out: list[str] = []
    for titles in KNOWLEDGE_TOPICS.values():
        out.extend(titles)
    return list(dict.fromkeys(out))
