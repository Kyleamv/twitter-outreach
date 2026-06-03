import time
import logging
import requests
from apify_client import ApifyClient
from config import (
    APIFY_API_KEY, FOLLOWERS_ACTOR_ID, TWEET_ACTOR_ID,
    MAX_FOLLOWERS, MAX_FOLLOWING, RECENT_TWEETS_TARGET,
    CF_ACCOUNT_ID, CF_API_TOKEN, CF_CRAWL_LIMIT, CF_CRAWL_TIMEOUT,
    TEST_MODE,
)
import mocks

logger = logging.getLogger(__name__)

_apify = ApifyClient(APIFY_API_KEY)


def _dataset_id(run) -> str:
    """
    Extract the default dataset ID from an Apify run.
    Handles both old apify-client (returns dict) and new versions (returns Run object).
    """
    if isinstance(run, dict):
        return run["defaultDatasetId"]
    # Newer apify-client versions return a Run dataclass
    return run.default_dataset_id


# ---------------------------------------------------------------------------
# Apify: followers / following
# ---------------------------------------------------------------------------

def scrape_followers(username: str) -> list[dict]:
    """
    Call the kaitoeasyapi follower scraper and return a flat list of profiles.
    Each profile is the raw dict from the actor output.
    """
    if TEST_MODE:
        profiles = mocks.get_profiles()
        logger.info(f"[TEST MODE] Returning {len(profiles)} mock profiles")
        return profiles

    logger.info(f"Scraping followers/following for @{username} ...")
    run = _apify.actor(FOLLOWERS_ACTOR_ID).call(run_input={
        "user_names": [username],
        "user_ids": [],
        "getFollowers": True,
        "getFollowing": True,
        "maxFollowers": MAX_FOLLOWERS,
        "maxFollowings": MAX_FOLLOWING,
    })
    items = list(_apify.dataset(_dataset_id(run)).iterate_items())
    logger.info(f"Received {len(items)} profiles from Apify")
    return items


# ---------------------------------------------------------------------------
# Website crawling via Cloudflare Browser Rendering /crawl endpoint
# ---------------------------------------------------------------------------

_CF_BASE = "https://api.cloudflare.com/client/v4/accounts/{account_id}/browser-rendering"


def crawl_website(url: str) -> str:  # noqa: C901
    """
    Crawl up to CF_CRAWL_LIMIT pages of a website using the Cloudflare /crawl endpoint.
    Returns the combined markdown from all successfully crawled pages.

    Flow:
      1. POST  /crawl          → receive job_id (async, returns immediately)
      2. Poll  /crawl/{job_id} → wait until status != "running"
      3. GET   /crawl/{job_id} → fetch completed records

    Never raises — returns a fallback string on any failure.
    """
    if TEST_MODE:
        content = mocks.get_website_crawl(url)
        logger.info(f"[TEST MODE] Returning mock website content for {url}")
        return content

    if not url:
        return "No website available."
    if not CF_ACCOUNT_ID or not CF_API_TOKEN:
        return "Cloudflare credentials not configured (CF_ACCOUNT_ID / CF_API_TOKEN missing in .env)."

    base = _CF_BASE.format(account_id=CF_ACCOUNT_ID)
    headers = {
        "Authorization": f"Bearer {CF_API_TOKEN}",
        "Content-Type": "application/json",
    }

    # ---- Step 1: initiate the crawl job ----
    try:
        resp = requests.post(
            f"{base}/crawl",
            headers=headers,
            json={
                "url": url,
                "limit": CF_CRAWL_LIMIT,
                "formats": ["markdown"],
                "render": False,          # fast static fetch; set True for JS-heavy SPAs
                "crawlPurposes": ["search", "ai-input"],
                # Note: rejectResourceTypes is NOT supported with render=False
            },
            timeout=30,
        )
        resp.raise_for_status()
        data = resp.json()
        job_id = data.get("result")
        if not job_id:
            logger.warning(f"Crawl job start returned no job ID for {url}: {data}")
            return "Crawl failed: no job ID returned."
    except Exception as exc:
        logger.warning(f"Crawl initiation failed for {url}: {exc}")
        return f"Crawl unavailable ({type(exc).__name__})."

    logger.info(f"  Crawl job started: {job_id}")

    # ---- Step 2: poll until done ----
    poll_url = f"{base}/crawl/{job_id}?limit=1"
    elapsed, interval = 0, 4
    status = "running"
    try:
        while elapsed < CF_CRAWL_TIMEOUT:
            time.sleep(interval)
            elapsed += interval
            poll_resp = requests.get(poll_url, headers={"Authorization": f"Bearer {CF_API_TOKEN}"}, timeout=15)
            poll_resp.raise_for_status()
            status = poll_resp.json().get("result", {}).get("status", "unknown")
            logger.info(f"        Crawl polling... {elapsed}s ({status})")
            if status != "running":
                break
    except Exception as exc:
        logger.warning(f"Crawl polling failed for job {job_id}: {exc}")
        return "Crawl polling error."

    if status != "completed":
        logger.warning(f"Crawl job {job_id} ended with status={status}")
        return f"Crawl ended with status: {status}."

    # ---- Step 3: fetch completed records ----
    try:
        result_resp = requests.get(
            f"{base}/crawl/{job_id}?status=completed&limit={CF_CRAWL_LIMIT}",
            headers={"Authorization": f"Bearer {CF_API_TOKEN}"},
            timeout=30,
        )
        result_resp.raise_for_status()
        records = result_resp.json().get("result", {}).get("records", [])
    except Exception as exc:
        logger.warning(f"Crawl result fetch failed for job {job_id}: {exc}")
        return "Could not retrieve crawl results."

    if not records:
        return "Crawl completed but returned no content."

    # Combine markdown from all pages with page separators
    parts = []
    for rec in records:
        page_url      = rec.get("metadata", {}).get("url") or rec.get("url", "")
        page_title    = rec.get("metadata", {}).get("title", "")
        page_markdown = (rec.get("markdown") or "").strip()
        if page_markdown:
            header = f"### {page_title}\n{page_url}" if page_title else page_url
            parts.append(f"{header}\n\n{page_markdown}")

    combined = "\n\n---\n\n".join(parts)
    logger.info(f"  Crawl done: {len(records)} pages, {len(combined)} chars")
    return combined if combined else "Crawl returned empty content."


# ---------------------------------------------------------------------------
# URL helpers
# ---------------------------------------------------------------------------

def get_expanded_url(profile: dict) -> str:
    """
    Extract the expanded (non-t.co) website URL from the profile entities dict.
    Falls back to the raw 'url' field, then empty string.
    """
    try:
        return profile["entities"]["url"]["urls"][0]["expanded_url"]
    except (KeyError, IndexError, TypeError):
        return profile.get("url") or ""


def get_latest_tweet(profile: dict) -> str:
    """
    Pull the text of the most recent tweet from the profile's embedded 'status' object.
    Returns a fallback string if unavailable.
    """
    status = profile.get("status") or {}
    text = status.get("full_text") or status.get("text") or ""
    return text.strip() or "No recent tweet available."


def get_pinned_tweet_note(profile: dict) -> str:
    """
    Lightweight fallback used at scoring stage (no extra API call).
    Just tells the AI whether a pinned tweet exists.
    """
    ids = profile.get("pinned_tweet_ids") or []
    return "Account has a pinned tweet (content fetched separately)." if ids else "No pinned tweet."


# ---------------------------------------------------------------------------
# Apify: tweet fetching (used for qualified accounts only)
# ---------------------------------------------------------------------------

def scrape_user_tweets(username: str) -> tuple[list[str], str]:
    """
    Fetch up to RECENT_TWEETS_TARGET original tweets from a user.
    Also extracts the user's location from the tweet data (Twitter's
    "About this account" country field) as a fallback when the profile
    location field is empty.

    Returns (tweet_texts, scraped_location).
    Never raises — returns ([], "") on failure.
    """
    if TEST_MODE:
        tweets = mocks.get_tweets(username)
        logger.info(f"[TEST MODE] Returning {len(tweets)} mock tweets for @{username}")
        return tweets, ""

    try:
        # -filter:nativeretweets  → no RTs
        # -filter:replies         → no replies/comments
        run = _apify.actor(TWEET_ACTOR_ID).call(run_input={
            "searchTerms": [f"from:{username} -filter:nativeretweets -filter:replies"],
        })
        items = list(_apify.dataset(_dataset_id(run)).iterate_items())
    except Exception as exc:
        logger.warning(f"Tweet scrape failed for @{username}: {exc}")
        return [], ""

    texts = []
    scraped_location = ""
    _logged_user_keys = False
    for tweet in items:
        # Extract user location from the tweet's author/user object.
        if not scraped_location:
            user = tweet.get("user") or tweet.get("author") or {}

            # Debug: log all keys in the user object once so we know what's available
            if not _logged_user_keys and user:
                logger.debug(f"Tweet user object keys for @{username}: {sorted(user.keys())}")
                _logged_user_keys = True

            scraped_location = (
                user.get("location") or
                user.get("country") or
                user.get("country_code") or
                user.get("place") or
                ""
            ).strip()

        text = (tweet.get("full_text") or tweet.get("text") or "").strip()

        # Python-level safety net: skip anything that still looks like a RT or reply
        if not text:
            continue
        if text.startswith("RT @"):
            continue
        if tweet.get("in_reply_to_user_id") or tweet.get("in_reply_to_status_id"):
            continue

        texts.append(text)
        if len(texts) >= RECENT_TWEETS_TARGET:
            break

    logger.debug(f"Got {len(texts)} original tweets for @{username}, location='{scraped_location}'")
    return texts, scraped_location


def scrape_pinned_tweet(profile: dict) -> str:
    """
    Fetch the content of a user's pinned tweet using its ID.
    The follower scraper returns pinned_tweet_ids but not the text — this resolves it.
    Returns a fallback string if unavailable or on error.
    """
    ids = profile.get("pinned_tweet_ids") or []
    if not ids:
        return "No pinned tweet."

    tweet_id = str(ids[0])

    if TEST_MODE:
        content = mocks.get_pinned_tweet(tweet_id)
        logger.info(f"[TEST MODE] Returning mock pinned tweet for ID {tweet_id}")
        return content
    try:
        run = _apify.actor(TWEET_ACTOR_ID).call(run_input={
            "tweetIDs": [tweet_id],
        })
        items = list(_apify.dataset(_dataset_id(run)).iterate_items())
        if items:
            return (items[0].get("full_text") or items[0].get("text") or "").strip() or "Pinned tweet text unavailable."
        return "Pinned tweet not found."
    except Exception as exc:
        logger.warning(f"Pinned tweet fetch failed (ID {tweet_id}): {exc}")
        return "Could not fetch pinned tweet."
