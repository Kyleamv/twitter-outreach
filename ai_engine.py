import json
import re
import logging
import anthropic
from config import ANTHROPIC_API_KEY, SCORING_MODEL, GENERATION_MODEL, PROMPTS_DIR, TEST_MODE
import mocks

logger = logging.getLogger(__name__)

_client = anthropic.Anthropic(api_key=ANTHROPIC_API_KEY)


# ---------------------------------------------------------------------------
# Template rendering
# ---------------------------------------------------------------------------

def _render(template: str, **kwargs) -> str:
    """
    Simple, safe string interpolation.
    Replaces {key} placeholders with values without using Python's .format(),
    so curly braces inside scraped content (JSON, code, etc.) never cause errors.
    """
    result = template
    for key, value in kwargs.items():
        result = result.replace(f"{{{key}}}", str(value))
    return result


def _load(filename: str) -> str:
    return (PROMPTS_DIR / filename).read_text(encoding="utf-8")


# ---------------------------------------------------------------------------
# Step 1a: Website insight extraction
# ---------------------------------------------------------------------------

def extract_website_insights(raw_content: str) -> str:
    """
    Extract structured conversational insights from raw crawled website markdown.
    Uses Claude Haiku (cheap) since this is a summarisation/extraction task.

    Returns a formatted string with labelled sections ready to be injected into
    the sender-context prompt as {website_insights}.
    Never raises — returns a fallback string on error.
    """
    if not raw_content or raw_content.startswith("No website") or raw_content.startswith("Crawl"):
        return raw_content

    if TEST_MODE:
        # Use URL hint embedded in the raw content to look up mock insights
        insights = mocks.get_website_insights(raw_content[:200])
        logger.info("[TEST MODE] Returning mock website insights")
        return insights

    template = _load("website-insights-prompt.md")
    # Truncate raw content to avoid hitting token limits (keep first 12 000 chars)
    truncated = raw_content[:12000]
    prompt = _render(template, raw_content=truncated)

    try:
        response = _client.messages.create(
            model=SCORING_MODEL,   # Haiku — extraction doesn't need Sonnet
            max_tokens=800,
            messages=[{"role": "user", "content": prompt}],
        )
        return response.content[0].text.strip()
    except Exception as exc:
        logger.warning(f"Website insights extraction failed: {exc}")
        return "Website insights unavailable."


# ---------------------------------------------------------------------------
# Step 1b: AI scoring / qualification
# ---------------------------------------------------------------------------

def score_prospect(profile: dict, basic_context: dict) -> dict:
    """
    Score a candidate profile against the ICP using Claude Haiku.

    basic_context keys expected:
        website_url, recent_tweets, pinned_tweet, website_insights

    Returns a dict: { score: int, qualified: bool, ranking_reason: str }
    Raises on API error — caller should catch.
    """
    if TEST_MODE:
        handle = profile.get("screen_name", "")
        result = mocks.get_score(handle)
        logger.info(f"[TEST MODE] Mock score for @{handle}: {result['score']} (qualified={result['qualified']})")
        return result

    template = _load("scoring-prompt.md")

    prompt = _render(
        template,
        name=profile.get("name", ""),
        handle=profile.get("screen_name", ""),
        description=profile.get("description", "") or "",
        followers=profile.get("followers_count", 0),
        location=profile.get("location", "") or "Unknown",
        website_url=basic_context.get("website_url") or "Not available",
        pinned_tweet=basic_context.get("pinned_tweet") or "Not available",
        recent_tweets=basic_context.get("recent_tweets") or "Not available",
        website_insights=basic_context.get("website_insights") or "Not available",
    )

    response = _client.messages.create(
        model=SCORING_MODEL,
        max_tokens=512,
        messages=[{"role": "user", "content": prompt}],
    )

    if not response.content:
        raise ValueError(f"Empty response content from {SCORING_MODEL}")

    block = response.content[0]
    raw = (getattr(block, "text", "") or "").strip()

    if not raw:
        raise ValueError(
            f"Empty text from {SCORING_MODEL}. "
            f"Block type: {getattr(block, 'type', 'unknown')}. "
            f"Stop reason: {response.stop_reason}"
        )

    # Strip markdown code fences if the model wrapped the JSON
    if raw.startswith("```"):
        lines = raw.splitlines()
        raw = "\n".join(lines[1:-1]).strip()

    return json.loads(raw)


# ---------------------------------------------------------------------------
# Step 2: Message generation
# ---------------------------------------------------------------------------

def generate_messages(profile: dict, full_context: dict) -> list[str]:
    """
    Generate the outreach message sequence for a qualified prospect using Claude Sonnet.

    full_context keys expected:
        website_url, website_content, recent_tweets, pinned_tweet

    Returns a list of message strings.
    Raises on API error or JSON parse failure — caller should catch.
    """
    if TEST_MODE:
        handle = profile.get("screen_name", "")
        result = mocks.get_messages(handle)
        logger.info(f"[TEST MODE] Returning mock messages for @{handle}")
        return result.get("messages", [])

    system_prompt   = _load("linkedin-opener-system.md")
    sender_template = _load("sender-context.md")
    agent_task      = _load("agent-task.md")
    # service-context.md is intentionally excluded — the opener is pure curiosity
    # and contains zero reference to what Proper Funnels does. It is only used
    # during scoring to qualify prospects.

    # Only sender-context has {placeholders} — the others are fully static
    profile_location   = (profile.get("location") or "").strip()
    scraped_location   = (full_context.get("scraped_location") or "").strip()
    best_location      = profile_location or scraped_location or "Unknown"

    sender_context = _render(
        sender_template,
        name=profile.get("name", ""),
        handle=profile.get("screen_name", ""),
        profile_url=f"https://twitter.com/{profile.get('screen_name', '')}",
        description=profile.get("description", "") or "",
        followers=profile.get("followers_count", 0),
        location=best_location,
        scraped_location=scraped_location or "Not found",
        website_url=full_context.get("website_url") or "Not available",
        score=profile.get("score", 0),
        ranking_reason=profile.get("ranking_reason", ""),
        website_insights=full_context.get("website_insights") or "Not available",
        pinned_tweet=full_context.get("pinned_tweet") or "Not available",
        recent_tweets=full_context.get("recent_tweets") or "Not available",
    )

    # Combine the 2 user prompts into one message (Anthropic requires alternating turns)
    combined_user_prompt = "\n\n---\n\n".join([sender_context, agent_task])

    response = _client.messages.create(
        model=GENERATION_MODEL,
        max_tokens=1024,
        system=system_prompt,
        messages=[{"role": "user", "content": combined_user_prompt}],
    )

    raw = (response.content[0].text or "").strip()

    # Strip markdown code fences if Claude wrapped the JSON in ```json ... ```
    if raw.startswith("```"):
        lines = raw.splitlines()
        raw = "\n".join(lines[1:-1]).strip()

    if not raw:
        raise ValueError(
            f"Claude returned an empty response. "
            f"Stop reason: {response.stop_reason}. "
            f"Model: {GENERATION_MODEL}"
        )

    logger.debug(f"Claude raw response (first 200 chars): {raw[:200]}")
    result = json.loads(raw)
    messages = result.get("messages", [])
    return [m for m in (_clean_message(raw) for raw in messages) if m]


# Patterns that indicate the model referenced missing location data.
# Any message matching one of these gets dropped from the sequence.
_LOCATION_FISHING_PATTERNS = re.compile(
    r"(no location|where are you based|you based anywhere|"
    r"couldn.t find your location|don.t see a location|"
    r"location on your profile|based\?|where.re you based)",
    re.IGNORECASE,
)


def _clean_message(msg: str) -> str:
    """
    Post-process a single message to remove LLM-tell patterns.
    - Em dashes (—) and en dashes (–) replaced with a comma or period.
    Returns empty string if the message should be dropped entirely.
    """
    # Drop messages that ask about / mention missing location
    if _LOCATION_FISHING_PATTERNS.search(msg):
        logger.warning(f"Dropped location-fishing message: {msg!r}")
        return ""

    # Em/en dashes → comma
    msg = msg.replace(" — ", ", ").replace(" – ", ", ")
    msg = msg.replace("—", ", ").replace("–", ", ")

    # Clean up artifacts
    msg = re.sub(r",\s*,", ",", msg)
    msg = re.sub(r",\s*$", "", msg)
    return msg.strip()
