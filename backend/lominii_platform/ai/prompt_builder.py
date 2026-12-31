"""AI Prompt Builder – wires Intent & Intuition Analysis into adaptive directives."""
from lominii_platform.intent_analyzer import analyze
from lominii_platform.prompts import (
    DEPTH_DIRECTIVES,
    DOMAIN_LENSES,
    PROMPTS,
    TONE_DIRECTIVES,
    detect_domain,
    get_prompt,
)


def build_prompt(
    *,
    query: str,
    sources: str = "",
    country: str = "Nigeria",
    language: str = "en",
    tier: str = "free",
    workspace: str = "search",
    conversation_history: str = "",
    intent: str | None = None,
    analysis: dict | None = None,
) -> str:
    ctx = analysis if isinstance(analysis, dict) else analyze(query)
    domain = ctx.get("domain") or detect_domain(query)
    tone = ctx.get("tone", "conversational_warm")
    depth = ctx.get("depth", "practical")

    tone_directive = TONE_DIRECTIVES.get(tone, TONE_DIRECTIVES["conversational_warm"])
    depth_directive = DEPTH_DIRECTIVES.get(depth, DEPTH_DIRECTIVES["practical"])
    domain_lens = DOMAIN_LENSES.get(domain, DOMAIN_LENSES["general"]).format(country=country)

    if workspace == "conversation":
        return PROMPTS["conversation"].format(
            query=query,
            sources=sources,
            country=country,
            language=language,
            conversation_history=conversation_history,
            tone_directive=tone_directive,
            depth_directive=depth_directive,
            domain=domain,
            domain_lens=domain_lens,
        )

    if workspace == "search":
        template = get_prompt(tier)
        return template.format(
            query=query,
            sources=sources,
            country=country,
            language=language,
            tone_directive=tone_directive,
            depth_directive=depth_directive,
            domain=domain,
            domain_lens=domain_lens,
        )

    template = PROMPTS.get(domain, PROMPTS["general"])
    return template.format(
        query=query,
        sources=sources,
        country=country,
        language=language,
    )
