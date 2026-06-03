"""
Twitter Outreach Workflow
=========================
Run:  python main.py

Startup menu lets you choose how to enter the pipeline:

  1. New run — scrape followers live from a Twitter handle (uses Apify)
  2. New run — import followers from an existing CSV / XLSX file
  3. Resume  — pick up an existing run where it stopped

After the entry point, all stages run in order and skip anything already done:

  Stage 1  Scrape / import followers          → saved to DB
  Stage 2a Rule filter (bots, spam)           → DB updated
  Stage 2b AI scoring (Claude Haiku)          → DB updated
  Stage 3  Context enrichment (qualified)     → DB updated
  Stage 5  Message generation (Claude Sonnet) → DB updated
  Stage 6  Export XLSX                        → file written
"""

import sys
import json
import logging
from datetime import datetime
from pathlib import Path

import database as db
from scraper import (
    scrape_followers,
    crawl_website,
    get_expanded_url,
    get_latest_tweet,
    get_pinned_tweet_note,
    scrape_user_tweets,
    scrape_pinned_tweet,
)
from ai_engine import score_prospect, extract_website_insights, generate_messages
from importer import load_profiles_from_file
from output import save_xlsx
from config import MIN_FOLLOWERS, LOG_FILE

# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------
LOG_FILE.parent.mkdir(parents=True, exist_ok=True)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%H:%M:%S",
    handlers=[
        logging.StreamHandler(sys.stdout),
        logging.FileHandler(LOG_FILE, encoding="utf-8"),
    ],
)
logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Stage helpers
# ---------------------------------------------------------------------------

def _check_rules(profile: dict) -> tuple[bool, str]:
    reasons = []
    if profile.get("default_profile_image"):
        reasons.append("default avatar")
    if not (profile.get("description") or "").strip():
        reasons.append("no bio")
    if profile.get("followers_count", 0) < MIN_FOLLOWERS:
        reasons.append(f"followers < {MIN_FOLLOWERS}")
    if profile.get("statuses_count", 0) < 10:
        reasons.append("< 10 tweets")
    followers = profile.get("followers_count", 1) or 1
    following = profile.get("friends_count", 0) or 0
    if following > 0 and (following / followers) > 20:
        reasons.append("follow-spam ratio")
    return (False, ", ".join(reasons)) if reasons else (True, "")


def _basic_context(profile: dict) -> dict:
    return {
        "website_url":      get_expanded_url(profile),
        "recent_tweets":    get_latest_tweet(profile),
        "pinned_tweet":     get_pinned_tweet_note(profile),
        "website_insights": "Not fetched at scoring stage.",
    }


def _full_context(profile: dict) -> dict:
    handle      = profile.get("screen_name", "")
    website_url = get_expanded_url(profile)
    raw_crawl        = crawl_website(website_url)
    website_insights = extract_website_insights(raw_crawl)
    tweet_texts, scraped_location = scrape_user_tweets(handle)
    pinned_tweet = scrape_pinned_tweet(profile)
    return {
        "website_insights": website_insights,
        "pinned_tweet":     pinned_tweet,
        "recent_tweets":    tweet_texts,
        "scraped_location": scraped_location,
    }


# ---------------------------------------------------------------------------
# Startup menu
# ---------------------------------------------------------------------------

def _menu_new_scrape() -> tuple[int, str]:
    """Prompt for a Twitter handle, scrape followers, return (run_id, target)."""
    handle = input("\nEnter target Twitter handle (without @): ").strip().lstrip("@")
    if not handle:
        print("No handle entered.")
        sys.exit(0)

    existing = db.find_incomplete_run(handle)
    if existing:
        print(f"\nFound an incomplete run for @{handle} (run #{existing['id']}, "
              f"started {existing['started_at']}).")
        choice = input("Resume it instead of starting fresh? [y/n]: ").strip().lower()
        if choice == "y":
            return existing["id"], handle

    run_id = db.create_run(handle)
    logger.info(f"New run #{run_id} for @{handle}")

    profiles = scrape_followers(handle)
    if not profiles:
        logger.error("No profiles returned from Apify. Check your APIFY_API_KEY.")
        db.fail_run(run_id)
        sys.exit(1)

    saved = db.save_profiles(run_id, profiles)
    logger.info(f"Stage 1 done: {saved} profiles saved")
    return run_id, handle


def _menu_import_file() -> tuple[int, str]:
    """Prompt for a file path, import profiles, return (run_id, target)."""
    filepath = input("\nPath to JSON, CSV, or XLSX file: ").strip().strip('"').strip("'")
    if not filepath:
        print("No path entered.")
        sys.exit(0)

    path = Path(filepath)
    if not path.exists():
        print(f"File not found: {filepath}")
        sys.exit(1)

    # Use the filename (without extension) as the run target label
    target = path.stem

    existing = db.find_incomplete_run(target)
    if existing:
        print(f"\nFound an incomplete run for '{target}' (run #{existing['id']}, "
              f"started {existing['started_at']}).")
        choice = input("Resume it instead of re-importing? [y/n]: ").strip().lower()
        if choice == "y":
            return existing["id"], target

    print(f"Reading {path.name} ...")
    try:
        profiles = load_profiles_from_file(str(path))
    except Exception as exc:
        print(f"Failed to read file: {exc}")
        sys.exit(1)

    if not profiles:
        logger.error("No valid profiles found in the file.")
        sys.exit(1)

    run_id = db.create_run(target)
    saved  = db.save_profiles(run_id, profiles)
    logger.info(f"New run #{run_id} | Imported {saved} profiles from {path.name}")
    return run_id, target


def _menu_resume() -> tuple[int, str]:
    """Show incomplete runs and let user pick one. Returns (run_id, target)."""
    runs = db.find_all_incomplete_runs()
    if not runs:
        print("\nNo incomplete runs found. Start a new one.")
        sys.exit(0)

    print("\nIncomplete runs:")
    print(f"  {'#':<5} {'Target':<30} {'Started':<20} {'Prospects':<12} {'Qualified':<12} {'Messaged'}")
    print("  " + "-" * 85)
    for r in runs:
        print(f"  {r['id']:<5} {r['target']:<30} {r['started_at']:<20} "
              f"{r['total']:<12} {r['qualified']:<12} {r['messaged']}")

    choice = input("\nEnter run # to resume: ").strip()
    try:
        run_id = int(choice)
    except ValueError:
        print("Invalid input.")
        sys.exit(1)

    matched = next((r for r in runs if r["id"] == run_id), None)
    if not matched:
        print(f"Run #{run_id} not found in incomplete runs.")
        sys.exit(1)

    target = matched["target"]
    logger.info(f"Resuming run #{run_id} for '{target}'")
    return run_id, target


def _show_startup_menu() -> tuple[int, str]:
    """
    Show the startup menu and return (run_id, target) regardless of entry point.
    All three options converge here so the pipeline below is always the same.
    """
    print("\n" + "=" * 50)
    print("  Twitter Outreach Workflow")
    print("=" * 50)
    print("\nHow do you want to start?\n")
    print("  1. New run — scrape followers from a Twitter handle")
    print("  2. New run — import followers from a JSON / CSV / XLSX file")
    print("  3. Resume  — continue an existing run\n")

    choice = input("Choice (1 / 2 / 3): ").strip()

    if choice == "1":
        return _menu_new_scrape()
    elif choice == "2":
        return _menu_import_file()
    elif choice == "3":
        return _menu_resume()
    else:
        print("Invalid choice.")
        sys.exit(0)


# ---------------------------------------------------------------------------
# Pipeline (stages 2a → 6) — same regardless of entry point
# ---------------------------------------------------------------------------

def _run_pipeline(run_id: int, target: str) -> None:

    # ── Stage 2a: Rule filter ─────────────────────────────────────────────
    unfiltered = db.get_unfiltered(run_id)
    if unfiltered:
        passed = 0
        for row in unfiltered:
            profile = json.loads(row["raw_json"])
            ok, reason = _check_rules(profile)
            db.set_rule_result(row["id"], ok, reason)
            if ok:
                passed += 1
        logger.info(f"Stage 2a: {passed}/{len(unfiltered)} passed rule filter")
    else:
        logger.info("Stage 2a: already done, skipping")

    # ── Stage 2b: AI scoring ──────────────────────────────────────────────
    unscored = db.get_unscored(run_id)
    if unscored:
        logger.info(f"Stage 2b: scoring {len(unscored)} candidates ...")
        for i, row in enumerate(unscored, start=1):
            handle  = row["handle"]
            profile = json.loads(row["raw_json"])
            try:
                ctx    = _basic_context(profile)
                result = score_prospect(profile, ctx)
                db.set_score(row["id"], int(result["score"]),
                             bool(result["qualified"]), result.get("ranking_reason", ""))
                tag = "QUALIFIED" if result["qualified"] else "rejected "
                logger.info(f"  [{i:>3}/{len(unscored)}] @{handle:<25} "
                            f"score={result['score']:>2}  {tag}")
            except Exception as exc:
                logger.warning(f"  [{i:>3}] @{handle} — scoring error: {exc}")
                db.set_score(row["id"], 0, False, "Scoring error.")
    else:
        logger.info("Stage 2b: already done, skipping")

    q_count = db.count_qualified(run_id)
    logger.info(f"Qualified total: {q_count}")
    if q_count == 0:
        logger.warning("No accounts qualified. Try lowering AI_SCORE_THRESHOLD in config.py.")
        db.fail_run(run_id)
        return

    # ── Stage 3: Context enrichment ───────────────────────────────────────
    unenriched = db.get_unenriched(run_id)
    if unenriched:
        logger.info(f"Stage 3: enriching {len(unenriched)} qualified accounts ...")
        for i, row in enumerate(unenriched, start=1):
            handle  = row["handle"]
            profile = json.loads(row["raw_json"])
            logger.info(f"  [{i}/{len(unenriched)}] Fetching context for @{handle} ...")
            try:
                ctx = _full_context(profile)
                db.set_context(row["id"], ctx["website_insights"],
                               ctx["pinned_tweet"], ctx["recent_tweets"],
                               ctx.get("scraped_location", ""))
            except Exception as exc:
                logger.warning(f"  Context fetch failed for @{handle}: {exc}")
                db.set_context(row["id"], "Fetch error.", "Fetch error.", [])
    else:
        logger.info("Stage 3: already done, skipping")

    # ── Stage 5: Message generation ───────────────────────────────────────
    unmessaged = db.get_unmessaged(run_id)
    if unmessaged:
        logger.info(f"Stage 5: generating messages for {len(unmessaged)} accounts ...")
        for rank, row in enumerate(unmessaged, start=1):
            handle  = row["handle"]
            profile = json.loads(row["raw_json"])
            profile["score"]          = row["score"]
            profile["ranking_reason"] = row["ranking_reason"] or ""
            full_ctx = db.load_context(row)
            logger.info(f"  [{rank}/{len(unmessaged)}] Writing messages for @{handle} ...")
            try:
                messages = generate_messages(profile, full_ctx)
                db.set_messages(row["id"], rank, messages, [])
            except Exception as exc:
                logger.warning(f"  Message generation failed for @{handle}: {exc}")
                db.set_messages(row["id"], rank, [], [])
    else:
        logger.info("Stage 5: already done, skipping")

    # ── Stage 6: Export XLSX ──────────────────────────────────────────────
    results = db.get_results(run_id)
    if results:
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        filename  = f"outreach_{target}_{timestamp}.xlsx"
        save_xlsx(results, filename)
        logger.info(f"Done. {len(results)} accounts exported to {filename}")
    else:
        logger.warning("No results to export.")

    db.complete_run(run_id)


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

def main() -> None:
    db.init_db()

    try:
        run_id, target = _show_startup_menu()
        _run_pipeline(run_id, target)

    except KeyboardInterrupt:
        logger.info("Stopped. Progress is saved — re-run and choose 'Resume' to continue.")
    except Exception as exc:
        logger.error(f"Unexpected error: {exc}", exc_info=True)
        raise


if __name__ == "__main__":
    main()
