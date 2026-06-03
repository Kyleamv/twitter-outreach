"""
Local SQLite database for the Twitter outreach workflow.

Two tables:
  runs       — one row per workflow run
  prospects  — one row per scraped account; columns fill in stage by stage

NULL in a stage column means "not yet processed", which is how resumability works:
every step queries only rows where its output column IS NULL.
"""

import json
import sqlite3
from pathlib import Path

DB_PATH = Path(__file__).parent / "outreach.db"

# ---------------------------------------------------------------------------
# Schema
# ---------------------------------------------------------------------------

_SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    target     TEXT    NOT NULL,
    started_at TEXT    NOT NULL DEFAULT (datetime('now')),
    status     TEXT    NOT NULL DEFAULT 'running'   -- running | completed | failed
);

CREATE TABLE IF NOT EXISTS prospects (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id           INTEGER NOT NULL REFERENCES runs(id),

    -- ── Core profile (from Apify follower scraper) ──────────────────────
    handle           TEXT    NOT NULL,
    name             TEXT,
    bio              TEXT,
    followers        INTEGER,
    location         TEXT,
    website_url      TEXT,
    raw_json         TEXT,              -- full Apify profile as JSON string
    scraped_at       TEXT    NOT NULL DEFAULT (datetime('now')),

    -- ── Stage 2a: rule filter ────────────────────────────────────────────
    -- NULL = not yet evaluated | 1 = passed | 0 = failed
    rule_passed      INTEGER,
    rule_fail_reason TEXT,

    -- ── Stage 2b: AI scoring ─────────────────────────────────────────────
    -- NULL = not yet scored
    score            INTEGER,
    qualified        INTEGER,           -- NULL | 1 | 0
    ranking_reason   TEXT,
    scored_at        TEXT,

    -- ── Stage 3: context enrichment (qualified accounts only) ────────────
    -- NULL = not yet fetched
    website_insights TEXT,
    pinned_tweet     TEXT,
    recent_tweets    TEXT,              -- JSON array of strings
    scraped_location TEXT,             -- location extracted from tweet data (fallback)
    context_at       TEXT,

    -- ── Stage 5: message generation ──────────────────────────────────────
    -- NULL = not yet generated
    rank             INTEGER,
    messages_json    TEXT,              -- JSON array of message strings
    insights_used    TEXT,              -- JSON array (from AI response)
    messages_at      TEXT,

    UNIQUE(run_id, handle)
);
"""


# ---------------------------------------------------------------------------
# Connection helper
# ---------------------------------------------------------------------------

def _conn() -> sqlite3.Connection:
    """Open a connection with Row factory and WAL mode enabled."""
    c = sqlite3.connect(DB_PATH, timeout=30)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA journal_mode=WAL")
    c.execute("PRAGMA foreign_keys = ON")
    return c


def init_db() -> None:
    """Create tables if they don't exist yet, and apply any pending migrations."""
    with _conn() as c:
        c.executescript(_SCHEMA)
        # Migration: add scraped_location if an older DB doesn't have it yet
        try:
            c.execute("ALTER TABLE prospects ADD COLUMN scraped_location TEXT DEFAULT ''")
        except Exception:
            pass  # column already exists


# ---------------------------------------------------------------------------
# Runs
# ---------------------------------------------------------------------------

def find_all_incomplete_runs() -> list[sqlite3.Row]:
    """
    Return all runs still in 'running' state, ordered newest first.
    Used by the startup menu to let the user pick one to resume.
    """
    with _conn() as c:
        return c.execute(
            """SELECT r.id, r.target, r.started_at,
                      COUNT(p.id)                                        AS total,
                      SUM(CASE WHEN p.qualified = 1 THEN 1 ELSE 0 END)  AS qualified,
                      SUM(CASE WHEN p.messages_json IS NOT NULL THEN 1 ELSE 0 END) AS messaged
               FROM runs r
               LEFT JOIN prospects p ON p.run_id = r.id
               WHERE r.status = 'running'
               GROUP BY r.id
               ORDER BY r.id DESC""",
        ).fetchall()


def find_incomplete_run(target: str) -> "sqlite3.Row | None":
    """
    Return the most recent run for this target that is still in 'running' state.
    Returns None if no incomplete run exists.
    Used by main() to resume instead of restart.
    """
    with _conn() as c:
        return c.execute(
            "SELECT * FROM runs WHERE target = ? AND status = 'running' ORDER BY id DESC LIMIT 1",
            (target,),
        ).fetchone()


def create_run(target: str) -> int:
    """Insert a new run record and return its id."""
    with _conn() as c:
        cur = c.execute("INSERT INTO runs (target) VALUES (?)", (target,))
        return cur.lastrowid


def complete_run(run_id: int) -> None:
    with _conn() as c:
        c.execute("UPDATE runs SET status = 'completed' WHERE id = ?", (run_id,))


def fail_run(run_id: int) -> None:
    with _conn() as c:
        c.execute("UPDATE runs SET status = 'failed' WHERE id = ?", (run_id,))


def count_qualified(run_id: int) -> int:
    """Return the number of qualified prospects for a run."""
    with _conn() as c:
        return c.execute(
            "SELECT COUNT(*) FROM prospects WHERE run_id = ? AND qualified = 1",
            (run_id,),
        ).fetchone()[0]


# ---------------------------------------------------------------------------
# Stage 1 — save scraped profiles
# ---------------------------------------------------------------------------

def save_profiles(run_id: int, profiles: list[dict]) -> int:
    """
    Bulk-insert scraped profiles.
    Skips duplicates (same run_id + handle) via INSERT OR IGNORE.
    Returns the number of rows actually inserted.
    """
    rows = []
    for p in profiles:
        handle      = p.get("screen_name", "")
        website_url = _expanded_url(p)
        if not handle:
            continue
        rows.append((
            run_id,
            handle,
            p.get("name", ""),
            p.get("description", "") or "",
            p.get("followers_count", 0),
            p.get("location", "") or "",
            website_url,
            json.dumps(p),
        ))

    with _conn() as c:
        c.executemany(
            """INSERT OR IGNORE INTO prospects
               (run_id, handle, name, bio, followers, location, website_url, raw_json)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            rows,
        )
        # Count how many were actually inserted this call
        inserted = c.execute(
            "SELECT COUNT(*) FROM prospects WHERE run_id = ?", (run_id,)
        ).fetchone()[0]
    return inserted


def _expanded_url(profile: dict) -> str:
    """Extract expanded website URL from Apify profile entities."""
    try:
        return profile["entities"]["url"]["urls"][0]["expanded_url"]
    except (KeyError, IndexError, TypeError):
        return profile.get("url") or ""


# ---------------------------------------------------------------------------
# Stage 2a — rule filter
# ---------------------------------------------------------------------------

def get_unfiltered(run_id: int) -> list[sqlite3.Row]:
    """Return prospects that haven't been rule-filtered yet."""
    with _conn() as c:
        return c.execute(
            "SELECT * FROM prospects WHERE run_id = ? AND rule_passed IS NULL",
            (run_id,),
        ).fetchall()


def set_rule_result(prospect_id: int, passed: bool, reason: str = "") -> None:
    with _conn() as c:
        c.execute(
            "UPDATE prospects SET rule_passed = ?, rule_fail_reason = ? WHERE id = ?",
            (1 if passed else 0, reason or "", prospect_id),
        )


# ---------------------------------------------------------------------------
# Stage 2b — AI scoring
# ---------------------------------------------------------------------------

def get_unscored(run_id: int) -> list[sqlite3.Row]:
    """Return rule-passed prospects that haven't been AI-scored yet."""
    with _conn() as c:
        return c.execute(
            """SELECT * FROM prospects
               WHERE run_id = ? AND rule_passed = 1 AND score IS NULL""",
            (run_id,),
        ).fetchall()


def set_score(
    prospect_id: int,
    score: int,
    qualified: bool,
    ranking_reason: str,
) -> None:
    with _conn() as c:
        c.execute(
            """UPDATE prospects
               SET score = ?, qualified = ?, ranking_reason = ?,
                   scored_at = datetime('now')
               WHERE id = ?""",
            (score, 1 if qualified else 0, ranking_reason, prospect_id),
        )


# ---------------------------------------------------------------------------
# Stage 3 — context enrichment
# ---------------------------------------------------------------------------

def get_unenriched(run_id: int) -> list[sqlite3.Row]:
    """Return qualified prospects that don't have context fetched yet."""
    with _conn() as c:
        return c.execute(
            """SELECT * FROM prospects
               WHERE run_id = ? AND qualified = 1 AND context_at IS NULL
               ORDER BY score DESC""",
            (run_id,),
        ).fetchall()


def set_context(
    prospect_id: int,
    website_insights: str,
    pinned_tweet: str,
    recent_tweets: list[str],
    scraped_location: str = "",
) -> None:
    with _conn() as c:
        c.execute(
            """UPDATE prospects
               SET website_insights = ?, pinned_tweet = ?,
                   recent_tweets = ?, scraped_location = ?,
                   context_at = datetime('now')
               WHERE id = ?""",
            (
                website_insights,
                pinned_tweet,
                json.dumps(recent_tweets),
                scraped_location or "",
                prospect_id,
            ),
        )


# ---------------------------------------------------------------------------
# Stage 5 — message generation
# ---------------------------------------------------------------------------

def get_unmessaged(run_id: int) -> list[sqlite3.Row]:
    """
    Return qualified prospects that have context but no messages yet.
    Ordered by score descending so rank assignment is natural.
    """
    with _conn() as c:
        return c.execute(
            """SELECT * FROM prospects
               WHERE run_id = ? AND qualified = 1
                 AND context_at IS NOT NULL AND messages_json IS NULL
               ORDER BY score DESC""",
            (run_id,),
        ).fetchall()


def set_messages(
    prospect_id: int,
    rank: int,
    messages: list[str],
    insights_used: list[str],
) -> None:
    with _conn() as c:
        c.execute(
            """UPDATE prospects
               SET rank = ?, messages_json = ?, insights_used = ?,
                   messages_at = datetime('now')
               WHERE id = ?""",
            (
                rank,
                json.dumps(messages),
                json.dumps(insights_used),
                prospect_id,
            ),
        )


# ---------------------------------------------------------------------------
# Export
# ---------------------------------------------------------------------------

def get_results(run_id: int) -> list[sqlite3.Row]:
    """
    Return all qualified prospects that have messages, ordered by rank.
    Used by output.py to build the XLSX.
    """
    with _conn() as c:
        return c.execute(
            """SELECT * FROM prospects
               WHERE run_id = ? AND qualified = 1 AND messages_json IS NOT NULL
               ORDER BY rank ASC""",
            (run_id,),
        ).fetchall()


# ---------------------------------------------------------------------------
# Context loader (for message generation)
# ---------------------------------------------------------------------------

def load_context(row: sqlite3.Row) -> dict:
    """
    Build the full_context dict from a DB row.
    Used by ai_engine.generate_messages() — reads what was stored in Stage 3.
    """
    tweets = json.loads(row["recent_tweets"] or "[]")
    return {
        "website_url":       row["website_url"] or "",
        "website_insights":  row["website_insights"] or "Not available.",
        "pinned_tweet":      row["pinned_tweet"] or "No pinned tweet.",
        "recent_tweets":     "\n---\n".join(tweets) if tweets else "No original tweets available.",
        "scraped_location":  row["scraped_location"] or "",
    }
