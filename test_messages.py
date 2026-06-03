"""
Message quality tester.

Tests the full enrichment + message generation pipeline on one or more accounts
before committing to a full run. Costs ~$0.03-0.05 per account.

Usage:
    python test_messages.py                              # prompts for handles
    python test_messages.py nocode_empire                # single handle
    python test_messages.py handle1 handle2 handle3      # multiple handles
"""

import sys
import json
from datetime import datetime
from pathlib import Path

from scraper import crawl_website, get_expanded_url, scrape_user_tweets, scrape_pinned_tweet
from ai_engine import extract_website_insights, generate_messages
from importer import load_profiles_from_file

DATA_DIR   = Path(__file__).parent / "data"
OUTPUT_FILE = Path(__file__).parent / "test_output.txt"


# ---------------------------------------------------------------------------
# Look up a handle in all XLSX files in data/
# ---------------------------------------------------------------------------

def find_profile_in_files(handle: str) -> dict | None:
    handle = handle.lower().lstrip("@")
    # JSON files take priority; fall back to XLSX for existing legacy files
    files = list(DATA_DIR.glob("*.json")) + list(DATA_DIR.glob("*.xlsx"))

    if not files:
        return None

    print(f"\nSearching {len(files)} file(s) for @{handle} ...")
    for path in files:
        try:
            profiles = load_profiles_from_file(str(path))
            for p in profiles:
                if p.get("screen_name", "").lower() == handle:
                    print(f"  Found in {path.name}")
                    return p
        except Exception as exc:
            print(f"  Could not read {path.name}: {exc}")

    return None


# ---------------------------------------------------------------------------
# Build profile manually if not found in files
# ---------------------------------------------------------------------------

def build_profile_manually(handle: str) -> dict:
    print(f"\n@{handle} not found in any XLSX file.")
    print("Enter their details manually (press Enter to skip any field):\n")

    name        = input("  Display name: ").strip() or handle
    bio         = input("  Bio: ").strip()
    followers   = input("  Follower count: ").strip()
    location    = input("  Location: ").strip()
    website_url = input("  Website URL: ").strip()

    try:
        followers = int(followers)
    except ValueError:
        followers = 0

    return {
        "screen_name":           handle,
        "name":                  name,
        "description":           bio,
        "followers_count":       followers,
        "friends_count":         0,
        "statuses_count":        100,
        "location":              location,
        "url":                   website_url,
        "verified":              False,
        "default_profile_image": False,
        "pinned_tweet_ids":      [],
        "entities":              {},
        "status":                None,
    }


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def test_one(handle: str) -> list[str] | None:
    """
    Run the full pipeline for a single handle, print results, and return
    the generated messages (or None on failure).
    """

    # Find or build profile
    profile = find_profile_in_files(handle)
    if not profile:
        profile = build_profile_manually(handle)

    print(f"\n{'='*55}")
    print(f"  @{profile['screen_name']} — {profile['name']}")
    print(f"  Bio: {(profile.get('description') or '')[:80]}")
    print(f"  Followers: {profile['followers_count']:,}")
    print(f"  Website: {get_expanded_url(profile) or 'None'}")
    print(f"{'='*55}")

    # ── Website crawl + insights ─────────────────────────────────────────
    website_url = get_expanded_url(profile)
    if website_url:
        print(f"\n  [1/3] Crawling website ...")
        raw_crawl        = crawl_website(website_url)
        website_insights = extract_website_insights(raw_crawl)
        print("        Done.")
    else:
        print("\n  [1/3] No website — skipping crawl.")
        website_insights = "No website available."

    # ── Tweets ───────────────────────────────────────────────────────────
    print(f"  [2/3] Fetching tweets ...")
    tweet_texts, scraped_location = scrape_user_tweets(handle)
    pinned_tweet = scrape_pinned_tweet(profile)
    recent_tweets = "\n---\n".join(tweet_texts) if tweet_texts else "No tweets available."
    print(f"        Got {len(tweet_texts)} tweets.")
    if scraped_location:
        print(f"        Scraped location: {scraped_location}")

    # ── Generate messages ─────────────────────────────────────────────────
    print(f"  [3/3] Generating messages ...")
    profile["score"]          = 0
    profile["ranking_reason"] = "Manual test."

    messages = generate_messages(profile, {
        "website_url":      website_url,
        "website_insights": website_insights,
        "recent_tweets":    recent_tweets,
        "pinned_tweet":     pinned_tweet,
        "scraped_location": scraped_location,
    })

    # ── Print messages to terminal ────────────────────────────────────────
    print(f"\n  --- MESSAGES ---")
    for i, msg in enumerate(messages, start=1):
        print(f"  {i}- {msg}")
    print()

    return messages


def _write_output(results: list[tuple[str, list[str]]]) -> None:
    """Append the generated messages for each handle to test_output.txt."""
    DIVIDER = "-" * 50

    lines = []
    lines.append(f"[ {datetime.now().strftime('%Y-%m-%d %H:%M')} ]")
    lines.append("")

    for handle, messages in results:
        lines.append(f"*{handle}*")
        for i, msg in enumerate(messages, start=1):
            lines.append(f"{i}- {msg}")
        lines.append("")
        lines.append(DIVIDER)
        lines.append("")

    OUTPUT_FILE.touch()
    with OUTPUT_FILE.open("a", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")


def main():
    # Collect handles from args or prompt
    if len(sys.argv) > 1:
        handles = [h.lstrip("@") for h in sys.argv[1:]]
    else:
        raw = input("\nEnter handles to test (space or comma separated): ")
        handles = [h.strip().lstrip("@") for h in raw.replace(",", " ").split() if h.strip()]

    if not handles:
        print("No handles provided.")
        sys.exit(0)

    print(f"\nTesting {len(handles)} account(s). Cost: ~${len(handles) * 0.04:.2f}")

    results: list[tuple[str, list[str]]] = []

    for handle in handles:
        try:
            messages = test_one(handle)
            if messages:
                results.append((handle, messages))
        except Exception as exc:
            print(f"\n  ERROR for @{handle}: {exc}")
            print("  Skipping to next account.\n")

    print(f"\nDone. Tested {len(handles)} account(s).")

    # ── Write output file ─────────────────────────────────────────────────
    if results:
        _write_output(results)
        print(f"Output saved to {OUTPUT_FILE}")


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\n\nStopped.")
        sys.exit(0)
