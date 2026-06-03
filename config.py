import os
from pathlib import Path
from dotenv import load_dotenv

load_dotenv()

# --- API keys ---
APIFY_API_KEY      = os.getenv("APIFY_API_KEY")
ANTHROPIC_API_KEY  = os.getenv("ANTHROPIC_API_KEY")

# --- Cloudflare Browser Rendering ---
CF_ACCOUNT_ID = os.getenv("CF_ACCOUNT_ID")   # Cloudflare account ID
CF_API_TOKEN  = os.getenv("CF_API_TOKEN")     # Token with "Browser Rendering - Edit" permission

# --- Crawler settings ---
CF_CRAWL_LIMIT   = 10    # max pages to crawl per website
CF_CRAWL_TIMEOUT = 90    # seconds to wait for crawl job before giving up

# --- Apify actors ---
FOLLOWERS_ACTOR_ID = "kaitoeasyapi/premium-x-follower-scraper-following-data"
TWEET_ACTOR_ID     = "kaitoeasyapi/twitter-x-data-tweet-scraper-pay-per-result-cheapest"

# --- Tweet fetching ---
RECENT_TWEETS_TARGET = 15   # how many original tweets to keep per account

# --- Scraping limits ---
MAX_FOLLOWERS = 500
MAX_FOLLOWING = 500

# --- Filtering thresholds ---
MIN_FOLLOWERS = 500          # Hard rule: skip accounts below this
AI_SCORE_THRESHOLD = 6       # AI score: qualify if >= this (scale 1-10)

# --- Claude models ---
# Haiku for scoring (fast + cheap, it's just classification)
# Sonnet for message generation (quality matters)
SCORING_MODEL    = "claude-haiku-4-5"
GENERATION_MODEL = "claude-sonnet-4-6"

# --- Paths ---
PROMPTS_DIR = Path(__file__).parent / "repo"
LOG_FILE    = Path(__file__).parent / "outreach.log"

# --- Test mode ---
# Set TEST_MODE=1 in your .env to run the full pipeline with fake data (zero API spend).
TEST_MODE = os.getenv("TEST_MODE", "0") == "1"
