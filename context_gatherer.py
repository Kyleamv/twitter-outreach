#!/usr/bin/env python3
"""
context_gatherer.py  —  Stage 1: Twitter Outreach Pipeline

Loads a lead list, fetches each lead's website via Jina AI Reader,
extracts a short summary of what they sell/offer, and writes it back
to the 'website_context' column.

Usage:
    python context_gatherer.py                  # list 1, first 20 rows
    python context_gatherer.py --list 2         # list 2, first 20 rows
    python context_gatherer.py --batch 100      # list 1, first 100 rows
    python context_gatherer.py --batch 0        # list 1, ALL rows
"""

import argparse
import io
import logging
import os
import random
import re
import sys
import time
import zipfile

import pandas as pd
import requests

# ── Constants ───────────────────────────────────────────────────────────────
PROJECT_ROOT = os.path.dirname(os.path.abspath(__file__))
JINA_READER_URL = "https://r.jina.ai/"
DEFAULT_BATCH = 20
DELAY_RANGE = (2, 4)
PROGRESS_EVERY = 10
REQUEST_TIMEOUT = 30

# ── Logging setup ───────────────────────────────────────────────────────────
logger = logging.getLogger("context_gatherer")
logger.setLevel(logging.DEBUG)

# errors.log — ERROR and above
_fh = logging.FileHandler(os.path.join(PROJECT_ROOT, "errors.log"), encoding="utf-8")
_fh.setLevel(logging.ERROR)
_fh.setFormatter(logging.Formatter("%(asctime)s | %(levelname)s | row %(message)s"))
logger.addHandler(_fh)

# Console — INFO and above
_ch = logging.StreamHandler(sys.stdout)
_ch.setLevel(logging.INFO)
_ch.setFormatter(logging.Formatter("%(message)s"))
logger.addHandler(_ch)


# ── Helpers ─────────────────────────────────────────────────────────────────
def load_dataframe(filepath: str) -> pd.DataFrame:
    """
    Read the lead list. Handles three on-disk formats we've seen:
      1. Real .xlsx (openpyxl)
      2. Zip archive containing a .csv
      3. Plain CSV renamed to .xlsx
    """
    # 1 — genuine xlsx
    try:
        return pd.read_excel(filepath, engine="openpyxl")
    except Exception:
        pass

    # 2 — zip containing csv
    try:
        with zipfile.ZipFile(filepath, "r") as zf:
            csv_names = [n for n in zf.namelist() if n.endswith(".csv")]
            if csv_names:
                with zf.open(csv_names[0]) as f:
                    return pd.read_csv(io.TextIOWrapper(f, "utf-8"))
    except (zipfile.BadZipFile, KeyError):
        pass

    # 3 — plain csv
    try:
        return pd.read_csv(filepath)
    except Exception as exc:
        print(f"FATAL: cannot read {filepath} — {exc}", file=sys.stderr)
        sys.exit(1)


def extract_summary(raw: str, max_sentences: int = 3) -> str:
    """
    Pull the first 2-3 meaningful sentences out of Jina Reader output.
    Skips Jina metadata, headings, images, bare links, and short fragments.
    """
    # Jina prefixes to skip
    SKIP_PREFIXES = (
        "Title:", "URL Source:", "Published Time:", "Warning:",
        "Markdown Content:", "Images:", "Links:",
    )

    sentences: list[str] = []
    for line in raw.splitlines():
        line = line.strip()
        if not line:
            continue
        # skip Jina Reader metadata
        if any(line.startswith(p) for p in SKIP_PREFIXES):
            continue
        # skip markdown noise
        if line.startswith(("#", "![", "---", "***", "```", "|")):
            continue
        if re.match(r"^\[.*]\(.*\)$", line):          # bare link
            continue
        # clean inline markdown
        line = re.sub(r"\[([^\]]+)]\([^)]+\)", r"\1", line)   # [txt](url)->txt
        line = re.sub(r"[*_]{1,3}", "", line)                  # bold/italic
        line = re.sub(r"`[^`]+`", "", line)                    # inline code
        line = line.strip()
        if len(line) < 25:
            continue
        sentences.append(line)
        if len(sentences) >= max_sentences:
            break

    return " ".join(sentences) if sentences else ""


def resolve_url(url: str) -> str:
    """Follow redirects (e.g. t.co shortlinks) to get the real destination."""
    try:
        resp = requests.head(url, allow_redirects=True, timeout=10)
        resolved = resp.url
        # Strip tracking query params if the URL looks usable
        if resolved and resolved != url:
            return resolved
    except Exception:
        pass
    return url


def fetch_context(url: str) -> str:
    """Resolve shortlinks, GET Jina Reader, return a short summary."""
    real_url = resolve_url(url)

    resp = requests.get(
        f"{JINA_READER_URL}{real_url}",
        headers={
            "Accept": "text/plain",
            "User-Agent": "context-gatherer/1.0",
        },
        timeout=REQUEST_TIMEOUT,
    )
    resp.raise_for_status()

    body = resp.text.strip()
    if not body:
        return "No content returned."

    summary = extract_summary(body)
    return summary if summary else "Could not extract meaningful content."


# ── Main ────────────────────────────────────────────────────────────────────
def main() -> None:
    parser = argparse.ArgumentParser(
        description="Stage 1 — fetch website context for each lead.",
    )
    parser.add_argument(
        "--list", type=int, choices=[1, 2], default=1,
        help="Which list to process (default: 1)",
    )
    parser.add_argument(
        "--batch", type=int, default=DEFAULT_BATCH,
        help="Number of rows to process. 0 = all rows. (default: 20)",
    )
    args = parser.parse_args()

    filepath = os.path.join(PROJECT_ROOT, "data", f"list_{args.list}_clean.xlsx")
    if not os.path.exists(filepath):
        print(f"File not found: {filepath}", file=sys.stderr)
        sys.exit(1)

    # ── Load ────────────────────────────────────────────────────────────
    print(f"Loading {os.path.basename(filepath)}...")
    df = load_dataframe(filepath)
    print(f"  {len(df)} rows, {len(df.columns)} columns loaded.")

    if "url" not in df.columns:
        print("FATAL: no 'url' column found.", file=sys.stderr)
        sys.exit(1)

    if "website_context" not in df.columns:
        df["website_context"] = pd.NA

    # ── Pick rows to process ────────────────────────────────────────────
    has_url = df["url"].notna() & (df["url"].astype(str).str.strip() != "")
    not_done = df["website_context"].isna() | (df["website_context"].astype(str).str.strip() == "")
    candidates = df.index[has_url & not_done].tolist()

    if args.batch > 0:
        candidates = candidates[: args.batch]

    total = len(candidates)
    if total == 0:
        print("Nothing to process — all rows already have context or lack a URL.")
        return

    print(f"  {total} rows queued for processing.\n")

    # ── Process ─────────────────────────────────────────────────────────
    ok = 0
    fail = 0

    for seq, idx in enumerate(candidates, start=1):
        url = str(df.at[idx, "url"]).strip()
        name = str(df.at[idx, "name"]) if "name" in df.columns else f"row-{idx}"

        try:
            ctx = fetch_context(url)
            df.at[idx, "website_context"] = ctx
            ok += 1
        except Exception as exc:
            logger.error(f"{idx + 2} ({name}) | {url} | {exc}")
            df.at[idx, "website_context"] = ""
            fail += 1

        if seq % PROGRESS_EVERY == 0 or seq == total:
            print(f"Processed {seq}/{total}...")

        # delay between requests (skip after the last one)
        if seq < total:
            time.sleep(random.uniform(*DELAY_RANGE))

    # ── Save ────────────────────────────────────────────────────────────
    print(f"\nSaving to {os.path.basename(filepath)}...")
    df.to_excel(filepath, index=False, engine="openpyxl")
    print(f"Done.  {ok} succeeded, {fail} failed.")


if __name__ == "__main__":
    main()
