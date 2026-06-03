"""
Imports Twitter follower data into profile dicts compatible with the pipeline.

Supported formats:
  .json  — Apify JSON export (array of nested profile objects)  ← primary
  .csv   — Apify CSV export (flat columns)
  .xlsx  — Apify XLSX export (flat columns)                     ← legacy
"""

import csv
import json
import openpyxl
from pathlib import Path


# ---------------------------------------------------------------------------
# Type coercion helpers
# ---------------------------------------------------------------------------

def _int(val, default: int = 0) -> int:
    try:
        return int(val) if val not in (None, "", "None") else default
    except (ValueError, TypeError):
        return default


def _bool(val) -> bool:
    if isinstance(val, bool):
        return val
    if isinstance(val, (int, float)):
        return bool(val)
    if isinstance(val, str):
        return val.strip().lower() in ("true", "1", "yes")
    return False


def _str(val) -> str:
    if val is None:
        return ""
    return str(val).strip()


_JUNK_LOCATION_SIGNALS = (
    "http://", "https://", "bit.ly", "t.co",
    "book a call", "schedule a call", "dm me", "work with me",
    "watch ", "click ", "link in",
)

def _clean_location(val) -> str:
    """Return the location string if it looks like a real place, else empty string."""
    s = _str(val)
    if not s:
        return ""
    sl = s.lower()
    if any(sig in sl for sig in _JUNK_LOCATION_SIGNALS):
        return ""
    if not any(c.isalpha() for c in s):
        return ""
    return s


# ---------------------------------------------------------------------------
# JSON (nested) → profile dict
# ---------------------------------------------------------------------------

def _profile_from_json(item: dict) -> dict | None:
    """
    Convert a nested Apify JSON profile object into a pipeline-compatible dict.
    This is the primary path — Apify exports JSON with the full nested structure.
    """
    handle = _str(item.get("screen_name")).lstrip("@")
    if not handle:
        return None

    # Website URL
    entities    = item.get("entities") or {}
    url_section = entities.get("url") or {}
    urls        = url_section.get("urls") or []
    expanded_url = urls[0].get("expanded_url", "") if urls else ""
    raw_url      = _str(item.get("url"))
    website_url  = expanded_url or raw_url

    # Pinned tweet IDs
    pinned_ids = [str(i) for i in (item.get("pinned_tweet_ids") or []) if i]

    # Status / latest tweet
    status  = item.get("status") or {}
    tweet   = _str(status.get("full_text") or status.get("text"))
    in_reply = status.get("in_reply_to_user_id")
    status_dict = {"text": tweet, "in_reply_to_user_id": in_reply} if tweet else None

    # Location: user-set → geotagged tweet place → country
    place           = status.get("place") or {}
    profile_location = _clean_location(item.get("location"))
    place_full_name  = _clean_location(place.get("full_name"))
    place_country    = _clean_location(place.get("country"))
    best_location    = profile_location or place_full_name or place_country

    return {
        "screen_name":           handle,
        "name":                  _str(item.get("name")),
        "description":           _str(item.get("description")),
        "followers_count":       _int(item.get("followers_count")),
        "friends_count":         _int(item.get("friends_count")),
        "statuses_count":        _int(item.get("statuses_count")),
        "location":              best_location,
        "url":                   website_url,
        "verified":              _bool(item.get("verified")),
        "default_profile_image": _bool(item.get("default_profile_image")),
        "pinned_tweet_ids":      pinned_ids,
        "entities":              entities,
        "status":                status_dict,
    }


# ---------------------------------------------------------------------------
# Flat row (CSV / XLSX) → profile dict
# ---------------------------------------------------------------------------

def _row_to_profile(row: dict) -> dict | None:
    """
    Convert a flat CSV/XLSX row (Apify flattened export) into a profile dict.
    Kept for backward compatibility with existing XLSX files.
    """
    handle = _str(row.get("screen_name")).lstrip("@")
    if not handle:
        return None

    pinned_raw = row.get("pinned_tweet_ids/0") or row.get("pinned_tweet_ids") or ""
    pinned_ids = [_str(pinned_raw)] if _str(pinned_raw) else []

    expanded_url = _str(row.get("entities/url/urls/0/expanded_url"))
    raw_url      = _str(row.get("url"))
    website_url  = expanded_url or raw_url

    latest_tweet_text   = _str(row.get("status/text"))
    in_reply_to_user_id = row.get("status/in_reply_to_user_id")
    status_dict = {
        "text":                latest_tweet_text,
        "in_reply_to_user_id": in_reply_to_user_id,
    } if latest_tweet_text else None

    profile_location = _clean_location(row.get("location"))
    place_full_name  = _clean_location(row.get("status/place/full_name"))
    place_country    = _clean_location(row.get("status/place/country"))
    best_location    = profile_location or place_full_name or place_country

    return {
        "screen_name":           handle,
        "name":                  _str(row.get("name")),
        "description":           _str(row.get("description")),
        "followers_count":       _int(row.get("followers_count")),
        "friends_count":         _int(row.get("friends_count")),
        "statuses_count":        _int(row.get("statuses_count")),
        "location":              best_location,
        "url":                   website_url,
        "verified":              _bool(row.get("verified")),
        "default_profile_image": _bool(row.get("default_profile_image")),
        "pinned_tweet_ids":      pinned_ids,
        "entities":              {},
        "status":                status_dict,
    }


# ---------------------------------------------------------------------------
# Public loader
# ---------------------------------------------------------------------------

def load_profiles_from_file(filepath: str) -> list[dict]:
    """
    Load Twitter profiles from a JSON, CSV, or XLSX file.
    Returns a list of profile dicts ready to be passed to db.save_profiles().

    Supported formats:
      .json  — primary (Apify JSON export, nested objects)
      .csv   — Apify CSV flat export
      .xlsx  — legacy Apify XLSX flat export
    """
    path = Path(filepath)
    if not path.exists():
        raise FileNotFoundError(f"File not found: {filepath}")

    suffix = path.suffix.lower()
    if suffix == ".json":
        return _read_json(path)
    elif suffix == ".csv":
        return _read_csv(path)
    elif suffix in (".xlsx", ".xls"):
        return _read_xlsx(path)
    else:
        raise ValueError(f"Unsupported format '{suffix}'. Use .json, .csv, or .xlsx")


def _read_json(path: Path) -> list[dict]:
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    if not isinstance(data, list):
        raise ValueError(f"{path.name}: expected a JSON array of profile objects")
    profiles = []
    for item in data:
        p = _profile_from_json(item)
        if p:
            profiles.append(p)
    return profiles


def _read_csv(path: Path) -> list[dict]:
    profiles = []
    with open(path, encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        for row in reader:
            p = _row_to_profile(row)
            if p:
                profiles.append(p)
    return profiles


def _read_xlsx(path: Path) -> list[dict]:
    wb   = openpyxl.load_workbook(path, read_only=True, data_only=True)
    ws   = wb.active
    rows = list(ws.iter_rows(values_only=True))
    wb.close()

    if not rows:
        return []

    headers  = [_str(h) for h in rows[0]]
    profiles = []
    for raw_row in rows[1:]:
        row = {headers[i]: (raw_row[i] if i < len(raw_row) else None)
               for i in range(len(headers))}
        p = _row_to_profile(row)
        if p:
            profiles.append(p)
    return profiles
