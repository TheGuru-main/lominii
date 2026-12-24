"""Seed list of public video URLs for metadata ingest."""
# Prefer stable public HTTPS links. oEmbed works best with YouTube.
VIDEO_SEED_URLS = [
    "https://www.youtube.com/watch?v=aircAruvnKk",  # NN series (3Blue1Brown)
    "https://www.youtube.com/watch?v=8mAITcNt710",  # Harvard CS50
    "https://www.youtube.com/watch?v=R9OHn5ZF4Uo",  # geography example — replace if dead
    "https://www.youtube.com/watch?v=0fKBhvDjuy0",  # cosmos-style science
    "https://www.youtube.com/watch?v=kBdfcR-3Pjk",
]

VIDEO_TOPIC_QUERIES = [
    "nigeria history explained",
    "how search engines work",
    "climate change explained",
    "basic economics supply demand",
    "african geography documentary",
]
