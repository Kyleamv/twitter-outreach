#!/usr/bin/env python3
"""
message_generator.py  —  Stage 2: Burst Sequence Generator

Loads a lead list, reads context files, and uses Claude claude-sonnet-4-6 to generate
a personalised burst DM sequence for each eligible prospect.

Usage:
    python message_generator.py                   # list 1, first 10 rows
    python message_generator.py --list 2          # list 2, first 10 rows
    python message_generator.py --batch 50        # list 1, first 50 rows
    python message_generator.py --list 2 --batch 0  # list 2, ALL eligible rows
"""

import argparse
import json
import logging
import os
import random
import sys
import time
from datetime import datetime
from pathlib import Path

import anthropic
import pandas as pd
from dotenv import load_dotenv

# ── Paths ─────────────────────────────────────────────────────────────────────
BASE_DIR = Path(__file__).parent.parent  # project root (one level above scripts/)
DATA_DIR = BASE_DIR / "data"
PDF_PATH = BASE_DIR / "burst_opener_procedure.pdf"
DIAGRAMS_PATH = BASE_DIR / "burst_methodology_diagrams.md"
SENDER_PROFILE_PATH = BASE_DIR / "sender_profile.md"
DM_LOG_PATH = BASE_DIR / "dm_log.txt"
ERRORS_LOG_PATH = BASE_DIR / "errors.log"

# Path where OpenCode stores provider credentials
OPENCODE_AUTH = Path.home() / ".local" / "share" / "opencode" / "auth.json"


def resolve_api_key() -> str:
    """
    Return the Anthropic API key using this priority order:
      1. ANTHROPIC_API_KEY env var (or .env file in project root)
      2. OpenCode's auth.json (~/.local/share/opencode/auth.json)
    """
    # 1 — .env file + environment
    load_dotenv(BASE_DIR / ".env")
    key = os.environ.get("ANTHROPIC_API_KEY", "").strip()
    if key:
        return key

    # 2 — OpenCode's stored credentials
    if OPENCODE_AUTH.exists():
        try:
            data = json.loads(OPENCODE_AUTH.read_text())
            key = data.get("anthropic", {}).get("key", "").strip()
            if key:
                return key
        except Exception:
            pass

    return ""


# ── PDF reader (optional — script still works if pypdf is unavailable) ────────
try:
    import pypdf
    _HAS_PYPDF = True
except ImportError:
    _HAS_PYPDF = False

# ── Constants ─────────────────────────────────────────────────────────────────
DEFAULT_BATCH = 10
DELAY_RANGE = (3, 6)        # seconds between API calls (keeps TPM well under 30k limit)
MODEL = "claude-sonnet-4-6"
MAX_TOKENS = 1024
# Retry settings for rate-limit (429) responses
MAX_RETRIES = 4
RETRY_BASE_WAIT = 15        # seconds — doubles on each retry (15 → 30 → 60 → 120)

# ── Logging ───────────────────────────────────────────────────────────────────
logger = logging.getLogger("message_generator")
logger.setLevel(logging.DEBUG)

_fh = logging.FileHandler(str(ERRORS_LOG_PATH), encoding="utf-8")
_fh.setLevel(logging.ERROR)
_fh.setFormatter(logging.Formatter("%(asctime)s | %(levelname)s | %(message)s"))
logger.addHandler(_fh)

_ch = logging.StreamHandler(sys.stdout)
_ch.setLevel(logging.INFO)
_ch.setFormatter(logging.Formatter("%(message)s"))
logger.addHandler(_ch)


# ── Helpers ───────────────────────────────────────────────────────────────────

def _clean(value) -> str:
    """Coerce a pandas cell value to a clean string; treat NaN/None as empty."""
    s = str(value).strip()
    return "" if s.lower() in ("nan", "none", "nat") else s


def read_text_file(path: Path) -> str:
    """Read a text or markdown file; return empty string on any failure."""
    if not path.exists():
        logger.error(f"File not found: {path}")
        return ""
    try:
        return path.read_text(encoding="utf-8")
    except Exception as exc:
        logger.error(f"Failed to read {path}: {exc}")
        return ""


def read_pdf(path: Path) -> str:
    """Extract plain text from a PDF. Returns empty string on failure."""
    if not path.exists():
        logger.error(f"PDF not found: {path}")
        return ""
    if not _HAS_PYPDF:
        logger.error("pypdf not installed — cannot read PDF. Run: pip install pypdf")
        return ""
    try:
        reader = pypdf.PdfReader(str(path))
        pages = []
        for page in reader.pages:
            text = page.extract_text()
            if text:
                pages.append(text)
        return "\n".join(pages)
    except Exception as exc:
        logger.error(f"Failed to read PDF {path}: {exc}")
        return ""


def load_dataframe(filepath: Path) -> pd.DataFrame:
    """Load an xlsx file using the openpyxl engine."""
    try:
        df = pd.read_excel(str(filepath), engine="openpyxl")
        logger.info(f"Loaded {len(df)} rows from {filepath.name}")
        return df
    except Exception as exc:
        logger.error(f"Fatal: cannot load {filepath}: {exc}")
        sys.exit(f"Fatal: cannot load {filepath}: {exc}")


def is_eligible(row: pd.Series) -> bool:
    """A prospect is eligible if it has a non-empty description OR website_context."""
    return bool(_clean(row.get("description", "")) or _clean(row.get("website_context", "")))


def already_processed(row: pd.Series) -> bool:
    """True if burst_sequence column is already populated."""
    return bool(_clean(row.get("burst_sequence", "")))


# ── Prompt ────────────────────────────────────────────────────────────────────

def build_prompt(
    row: dict,
    sender_profile: str,
    pdf_content: str,
    diagrams_content: str,
) -> str:
    """Assemble the full prompt to send to Claude."""

    name = _clean(row.get("name", ""))
    screen_name = _clean(row.get("screen_name", ""))
    description = _clean(row.get("description", ""))
    location = _clean(row.get("location", ""))
    website_context = _clean(row.get("website_context", ""))

    prospect_block = f"""PROSPECT:
- Name: {name or "(unknown)"}
- Twitter handle: @{screen_name or "(unknown)"}
- Bio/Description: {description or "(no bio)"}
- Location: {location or "(no location)"}
- Website context: {website_context or "(no website context)"}"""

    # methodology_block intentionally omitted — all PDF rules are encoded directly in the prompt

    prompt = f"""\
You are writing Twitter DMs on behalf of Antonello. Study every rule below before writing a single word.

---
SENDER PROFILE:
{sender_profile.strip()}

---
{prospect_block}
---
THE BURST-SEND OPENER™ — STRICT PROTOCOL

TOTAL LENGTH: 8 messages minimum. Up to 9 if Phase 1 uses 3 messages. Never fewer, never more.

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
LAW 1 — THE FRAGMENTATION PRINCIPLE
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
Messages are fragments, NOT sentences. Systematically remove auxiliary verbs and pronouns.
Fragments signal equal status. Complete sentences feel like effort — like a vendor justifying their existence.

WRONG: "Do you currently handle operations internally, or do you outsource that function?"
RIGHT:  "Operations too or?"

WRONG: "I noticed you help coaches build email lists."
RIGHT:  "Email list building for coaches — specific lane"

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
LAW 2 — THE PUBLIC VERIFICATION RULE
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
ONLY reference Public Claims — words the prospect put in their own bio, headline, or About section.
Never reference anything that implies deep research (funding rounds, hiring activity, inferred details).

WRONG (stalker vibe): "Saw you raised a Series A and are likely hiring SDRs."
RIGHT (curiosity vibe): "When you say 'scaling teams' — headcount? Or revenue?"

The distinction: the first demonstrates research (signals sales intent). The second demonstrates reading
comprehension (signals genuine curiosity). One triggers defensiveness; the other triggers elaboration.

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
LAW 3 — THE RESTRAINT PROTOCOL
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
Enthusiasm signals low status. High-value operators do not use exclamation points.

PROHIBITED (vendor signals): Awesome, Amazing, Thrilled, Fascinating, Incredible,
  "I'd love to hop on a call", "This is so exciting!", "Great work", "Love what you're doing"

APPROVED (advisory signals): Solid, Interesting, Dig it, Clever, Different, Smart,
  "Pretty different approach", "That's a different angle", "Interesting move"

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
STYLE MATRIX — adapt tone to prospect's world
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
• Tech founders / startups / creators → heavy fragmentation, slang OK ("Dig it", "lol"), lowercase
• Finance / legal / healthcare / enterprise C-Suite → cleaner grammar, industry vocabulary, less slang
• Agencies / design / media / marketing → playful, "lol", irony OK, "vibe" acceptable

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
SEQUENCE STRUCTURE — 4 phases, 8-9 messages total
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

─── PHASE 1: Entry (2-3 messages, 15-20 words COMBINED across all Phase 1 messages) ───

MSG 1 — Greeting. "Hey [Name]". Nothing else on this line.

MSG 2 — Acknowledgment. Acknowledge their company or what they do. Fragment. No exclamation point.
  Example: "Dig what you're doing with [Company]."
  Example: "VSLs for coaches — specific lane."

MSG 3 (optional) — If there is a notable pivot or specific thing worth a second entry observation,
  add a third entry line. Keep it short and specific, not generic praise.
  Example: "Saw you're pivoting to help VCs with content. Pretty interesting."
  Skip this message if there is nothing genuinely specific to add.

─── PHASE 2: Curiosity Loop (exactly 2 messages) ───

MSG 3 or 4 — Definition Check. Pick ONE specific phrase from their bio/headline. Ask them to define it.
  Must quote or closely echo their actual words.
  Example: "When you say 'bridge the gap between VCs and founders' — you mean VCs building personal brands?"

MSG 4 or 5 — Fragment follow-up. A single short fragment that extends the Definition Check.
  Do NOT introduce a new topic. Just push the first question one layer deeper.
  Example: "Or more the portfolio company side?"
  Example: "Operations too or?"

─── PHASE 3: Personal Thread (exactly 2 messages) ───

MSG 5 or 6 — Location check. Confirm their city as a question.
  Example: "You're in NYC full-time btw?"
  If no location available, open with a specific observation from their content instead.

MSG 6 or 7 — Specific city/context observation. Must be specific to THAT location — not generic.
  REJECTED: "Heard it's a great city." (could apply anywhere)
  APPROVED: "Bunch of funds and firms there I guess right?" (specific to NYC finance scene)
  APPROVED: "Austin btw? Tech hub but weirdly good BBQ scene lol" (specific to Austin)

─── PHASE 4: Natural Close (exactly 2 messages) ───

MSG 7 or 8 — Hybrid Close question #1. A question about their journey or decision.
  NOT a scheduling CTA. About their story, not about getting on a call.
  Example: "How'd you land on VCs as the focus?"
  Example: "What pulled you toward [new focus] from [old focus]?"

MSG 8 or 9 — Hybrid Close question #2. A follow-up question that goes one layer deeper.
  Compare their current direction to something they came from, or ask what changed.
  Example: "Is the playbook different from what you were doing with agencies?"
  Example: "Different approach from what you were building before?"

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
HARD RULES
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
• Each message is a standalone line — NEVER merge into a block
• NEVER mention price or what Antonello sells
• NEVER make first-person claims about Antonello's history, experience, or background
  unless explicitly stated in his sender profile
  FORBIDDEN: "Been around since blogs were the move", "I've been following your work",
  "I remember when X was a thing" — these invent a backstory that may be false
• The ONLY allowed information sources:
    (a) the prospect's own bio, headline, or website context
    (b) general factual context about industries, cities, or markets
• If website_context is in a non-English language, ignore it — use bio only
• Goal: get a reply. Nothing else.

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
PHONE TEST (self-check before outputting)
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
Read the sequence aloud. Ask: does this sound like texting a college friend about a project?
PASS: sounds like a text.
FAIL: sounds like a script or a marketing email.
If it fails → remove 30% of the words, delete all adjectives, delete any "I help" statements.

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
OUTPUT FORMAT
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
Return ONLY the numbered messages, one per line. No headers. No phase labels. No commentary.

1. [message]
2. [message]
3. [message]
...and so on\
"""
    return prompt


# ── API ───────────────────────────────────────────────────────────────────────

def generate_burst_sequence(client: anthropic.Anthropic, prompt: str) -> str:
    """Call the Anthropic API and return the raw text response.
    Retries up to MAX_RETRIES times on rate-limit (429) errors with exponential backoff.
    """
    for attempt in range(MAX_RETRIES):
        try:
            message = client.messages.create(
                model=MODEL,
                max_tokens=MAX_TOKENS,
                messages=[{"role": "user", "content": prompt}],
            )
            return message.content[0].text.strip()

        except anthropic.RateLimitError:
            if attempt < MAX_RETRIES - 1:
                wait = RETRY_BASE_WAIT * (2 ** attempt)  # 15 → 30 → 60 → 120 s
                logger.info(f"    Rate limit hit — waiting {wait}s before retry {attempt + 2}/{MAX_RETRIES}…")
                time.sleep(wait)
            else:
                raise


# ── DM log ────────────────────────────────────────────────────────────────────

def log_dm(screen_name: str, sequence: str) -> None:
    """Append one line to dm_log.txt: timestamp | handle | first-message preview."""
    # Extract the first non-empty line from the sequence
    first_msg = ""
    for line in sequence.splitlines():
        line = line.strip()
        if line:
            # Strip leading numbering (e.g. "1. " or "1) ")
            clean = line.lstrip("0123456789").lstrip(". )").strip()
            if clean:
                first_msg = clean[:120]
                break

    timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    entry = f"{timestamp} | @{screen_name} | {first_msg}\n"
    try:
        with open(str(DM_LOG_PATH), "a", encoding="utf-8") as fh:
            fh.write(entry)
    except Exception as exc:
        logger.error(f"dm_log write failed for @{screen_name}: {exc}")


# ── Main ──────────────────────────────────────────────────────────────────────

def main() -> None:
    # ── CLI args ──────────────────────────────────────────────────────────
    parser = argparse.ArgumentParser(
        description="Stage 2 — generate burst DM sequences for Twitter prospects.",
    )
    parser.add_argument(
        "--list", type=int, choices=[1, 2], default=1,
        help="Which lead list to use (1 or 2). Default: 1",
    )
    parser.add_argument(
        "--batch", type=int, default=DEFAULT_BATCH,
        help="Max number of prospects to process. 0 = all eligible. Default: 10",
    )
    args = parser.parse_args()

    # ── API key ───────────────────────────────────────────────────────────
    api_key = resolve_api_key()
    if not api_key:
        sys.exit(
            "Fatal: no Anthropic API key found.\n"
            "Either set ANTHROPIC_API_KEY in your shell / .env file,\n"
            "or connect Anthropic via OpenCode (/connect → Anthropic)."
        )

    client = anthropic.Anthropic(api_key=api_key)

    # ── Load context files ────────────────────────────────────────────────
    logger.info("Loading context files…")
    sender_profile = read_text_file(SENDER_PROFILE_PATH)
    if not sender_profile:
        sys.exit("Fatal: sender_profile.md is missing or empty.")

    diagrams_content = read_text_file(DIAGRAMS_PATH)
    pdf_content = read_pdf(PDF_PATH)

    logger.info(f"  sender_profile.md     : {len(sender_profile):,} chars")
    logger.info(f"  burst_methodology_diagrams.md : {len(diagrams_content):,} chars")
    if pdf_content:
        logger.info(f"  burst_opener_procedure.pdf    : {len(pdf_content):,} chars extracted")
    else:
        logger.info("  burst_opener_procedure.pdf    : (no text extracted — diagrams only)")

    # ── Load lead list ────────────────────────────────────────────────────
    list_file = DATA_DIR / f"list_{args.list}_clean.xlsx"
    if not list_file.exists():
        sys.exit(f"Fatal: lead list not found: {list_file}")

    df = load_dataframe(list_file)

    # Ensure the output column exists and is string dtype (not float64 from empty xlsx cells)
    if "burst_sequence" not in df.columns:
        df["burst_sequence"] = ""
    df["burst_sequence"] = df["burst_sequence"].fillna("").astype(str)

    # ── Pick candidates ───────────────────────────────────────────────────
    eligible_idx = [
        i for i in df.index
        if is_eligible(df.loc[i]) and not already_processed(df.loc[i])
    ]

    if not eligible_idx:
        logger.info("Nothing to process — all eligible rows already have a burst_sequence.")
        return

    if args.batch > 0:
        eligible_idx = eligible_idx[: args.batch]

    total = len(eligible_idx)
    logger.info(
        f"\nProcessing {total} prospect(s) "
        f"(list {args.list}, batch limit {args.batch if args.batch > 0 else 'none'})…\n"
    )

    # ── Process loop ──────────────────────────────────────────────────────
    ok = 0
    fail = 0

    for seq_num, df_idx in enumerate(eligible_idx, start=1):
        row = df.loc[df_idx]
        screen_name = _clean(row.get("screen_name", f"row_{df_idx}"))
        name = _clean(row.get("name", ""))

        label = f"@{screen_name}" + (f" ({name})" if name else "")
        print(f"  [{seq_num}/{total}] {label}…", end=" ", flush=True)

        try:
            prompt = build_prompt(
                row.to_dict(),
                sender_profile,
                pdf_content,
                diagrams_content,
            )
            sequence = generate_burst_sequence(client, prompt)

            df.at[df_idx, "burst_sequence"] = sequence
            log_dm(screen_name, sequence)

            print("OK")
            ok += 1

        except anthropic.APIStatusError as exc:
            err = f"@{screen_name} | row {df_idx} | API error {exc.status_code}: {exc.message}"
            logger.error(err)
            print(f"FAILED (API {exc.status_code})")
            fail += 1

        except anthropic.APIConnectionError as exc:
            err = f"@{screen_name} | row {df_idx} | Connection error: {exc}"
            logger.error(err)
            print("FAILED (connection)")
            fail += 1

        except Exception as exc:
            err = f"@{screen_name} | row {df_idx} | Unexpected error: {exc}"
            logger.error(err)
            print(f"FAILED ({type(exc).__name__})")
            fail += 1

        # Pause between API calls — skip after the last one
        if seq_num < total:
            time.sleep(random.uniform(*DELAY_RANGE))

    # ── Save ──────────────────────────────────────────────────────────────
    logger.info(f"\nSaving to {list_file.name}…")
    try:
        df.to_excel(str(list_file), index=False, engine="openpyxl")
        logger.info("Saved successfully.")
    except Exception as exc:
        logger.error(f"Failed to save {list_file}: {exc}")
        print(f"ERROR: Could not save file — {exc}", file=sys.stderr)

    # ── Summary ───────────────────────────────────────────────────────────
    logger.info(f"\nDone. {ok} succeeded, {fail} failed.")
    if ok:
        logger.info(f"DM log  : {DM_LOG_PATH}")
    if fail:
        logger.info(f"Errors  : {ERRORS_LOG_PATH}")


if __name__ == "__main__":
    main()
