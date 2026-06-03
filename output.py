import json
import sqlite3
import openpyxl
from openpyxl.styles import Font, PatternFill, Alignment

HEADERS = [
    "Rank", "Score", "Name", "Handle", "Profile URL",
    "Bio", "Followers", "Location", "Website",
    "Ranking Reason",
    "Message 1", "Message 2", "Message 3",
    "Message 4", "Message 5", "Message 6", "Message 7",
]

_HEADER_BG   = "1A1A2E"   # dark navy
_ROW_EVEN    = "FFFFFF"
_ROW_ODD     = "F2F2F7"

_COL_WIDTHS = {
    "A": 6,   # Rank
    "B": 7,   # Score
    "C": 22,  # Name
    "D": 20,  # Handle
    "E": 38,  # Profile URL
    "F": 42,  # Bio
    "G": 12,  # Followers
    "H": 16,  # Location
    "I": 38,  # Website
    "J": 50,  # Ranking Reason
    "K": 38, "L": 38, "M": 38,   # Messages 1-3
    "N": 38, "O": 38, "P": 38, "Q": 38,  # Messages 4-7
}


def save_xlsx(results: list[sqlite3.Row], filename: str) -> None:
    """
    Write qualified prospects with generated messages to an XLSX file.
    Accepts sqlite3.Row objects (from database.get_results).
    """
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Outreach"

    # --- Header row ---
    ws.append(HEADERS)
    for cell in ws[1]:
        cell.font      = Font(bold=True, color="FFFFFF", size=11)
        cell.fill      = PatternFill("solid", fgColor=_HEADER_BG)
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    ws.row_dimensions[1].height = 28

    # --- Data rows ---
    for i, row in enumerate(results, start=2):
        # messages_json is stored as a JSON array in the DB
        messages = json.loads(row["messages_json"] or "[]")
        messages = (messages + [""] * 7)[:7]

        bio = (row["bio"] or "")[:250]

        ws.append([
            row["rank"] or (i - 1),
            row["score"] or "",
            row["name"] or "",
            f"@{row['handle']}",
            f"https://twitter.com/{row['handle']}",
            bio,
            row["followers"] or "",
            row["location"] or "",
            row["website_url"] or "",
            row["ranking_reason"] or "",
            *messages,
        ])

        fill_color = _ROW_EVEN if i % 2 == 0 else _ROW_ODD
        for cell in ws[i]:
            cell.fill      = PatternFill("solid", fgColor=fill_color)
            cell.alignment = Alignment(vertical="top", wrap_text=True)

    # --- Column widths ---
    for col, width in _COL_WIDTHS.items():
        ws.column_dimensions[col].width = width

    ws.freeze_panes = "A2"
    wb.save(filename)
