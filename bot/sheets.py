"""Google Sheets access: reads the club's birthday spreadsheet.

Officers keep maintaining the sheet they already use. This module pulls from
it; nothing here ever writes back. That is enforced by the scope below, not
just by convention.

Smoke test, once the setup steps are done:

    .venv/bin/python -m bot.sheets
"""

from __future__ import annotations

import json
import pathlib

import re
from datetime import datetime

import gspread
from gspread.exceptions import APIError

from bot.config import (
    BIRTHDAY_SHEET_ID,
    BIRTHDAY_SHEET_TAB,
    GOOGLE_SERVICE_ACCOUNT_INFO,
    GOOGLE_SERVICE_ACCOUNT_JSON,
)

# Narrower than gspread's default, which asks for read/write on Sheets AND all
# of Drive. This sync only ever reads one spreadsheet, so that is all it asks
# for. If the key ever leaks, it cannot be used to change anything.
SCOPES = ["https://www.googleapis.com/auth/spreadsheets.readonly"]


def _build_client() -> gspread.Client:
    """Authenticate from a secret's contents if present, otherwise from a file.

    Containers have no place to keep a key file, so production passes the JSON
    itself through an environment variable. Local development keeps using the
    downloaded file, which is easier to inspect.
    """
    if GOOGLE_SERVICE_ACCOUNT_INFO:
        try:
            info = json.loads(GOOGLE_SERVICE_ACCOUNT_INFO)
        except json.JSONDecodeError as exc:
            raise RuntimeError(
                "GOOGLE_SERVICE_ACCOUNT_INFO is set but is not valid JSON. "
                "It should hold the whole service-account file, verbatim."
            ) from exc
        return gspread.service_account_from_dict(info, scopes=SCOPES)

    key_path = pathlib.Path(GOOGLE_SERVICE_ACCOUNT_JSON).expanduser()
    if not key_path.exists():
        raise RuntimeError(
            f"No credentials: GOOGLE_SERVICE_ACCOUNT_INFO is unset and there is "
            f"no key file at {key_path}."
        )
    return gspread.service_account(filename=key_path, scopes=SCOPES)


def open_birthday_sheet() -> gspread.Worksheet:
    """Open the birthday worksheet.

    Every failure here is a setup mistake, so each one raises a message that
    says what to go fix rather than a bare library traceback.
    """
    if not BIRTHDAY_SHEET_ID:
        raise RuntimeError(
            "BIRTHDAY_SHEET_ID is empty in .env.\n"
            "It is the long id in the sheet URL: "
            "docs.google.com/spreadsheets/d/<THIS_PART>/edit"
        )

    client = _build_client()

    try:
        spreadsheet = client.open_by_key(BIRTHDAY_SHEET_ID)
    except gspread.SpreadsheetNotFound:
        raise RuntimeError(
            f"No spreadsheet with id {BIRTHDAY_SHEET_ID!r} is visible to this "
            "service account.\nDid you share the sheet with the key's "
            "client_email as a Viewer? That is the step everyone forgets."
        ) from None
    except APIError as exc:
        raise RuntimeError(
            f"Google refused the request: {exc}\n"
            "A 403 usually means the Sheets API is not enabled on the project, "
            "or the sheet was never shared with the service account."
        ) from None

    try:
        return spreadsheet.worksheet(BIRTHDAY_SHEET_TAB)
    except gspread.WorksheetNotFound:
        tabs = [ws.title for ws in spreadsheet.worksheets()]
        raise RuntimeError(
            f"No tab named {BIRTHDAY_SHEET_TAB!r} in {spreadsheet.title!r}.\n"
            f"Tabs found: {tabs}\n"
            "Set BIRTHDAY_SHEET_TAB in .env to one of those."
        ) from None


def fetch_birthday_rows() -> list[dict]:
    """Read the sheet and return one dict per data row, completely unparsed.

    This function's only job is getting values out of Google. Cleaning happens
    in the two functions below, and deciding what to do with the result happens
    in sync.py. Keeping those three apart is what makes the messy part testable
    without a network call.
    """
    worksheet = open_birthday_sheet()
    values = worksheet.get_all_values()
    if not values:
        return []

    header, *data = values
    # Blank header cells still need a key for the jsonb we keep on rejects.
    header = [h.strip() or f"col{i + 1}" for i, h in enumerate(header)]

    rows = []
    for offset, raw in enumerate(data):
        padded = list(raw) + [""] * (len(header) - len(raw))
        rows.append(
            {
                # +2 because row 1 is the header and spreadsheets are 1-indexed,
                # so this matches what you see in the Google Sheets gutter.
                "row_number": offset + 2,
                "raw": dict(zip(header, padded)),
                "name": padded[0],
                "birthday": padded[1],
            }
        )
    return rows


# Birthday Data Cleaning

def clean_name(raw: str) -> str:
    """Normalise a name cell into something matchable.

    Strip leading/trailing whitespace, and collapse any run of internal
    whitespace down to a single space. Returns "" for a cell that holds
    nothing but whitespace.
    """
    # Check if string is just whitespace
    if raw.isspace():
        return ""

    # Strip leading and trailing whitespace
    cleaned = raw.strip()

    # Collapse multiple internal whitespaces into just one space
    return re.sub(r"\s+", " ", cleaned)


def parse_birthday(raw: str) -> tuple[int, int] | None:
    """Pull (month, day) out of a free-text birthday cell.

    Returns None when the cell cannot be understood, which sends the row to
    sync_rejects instead of crashing the run.

    Note that the year is never parsed.
    """
    # Match month name candidates
    month_candidates = re.findall(r"[A-Za-z]+", raw, re.IGNORECASE)

    # Correct Sept abbreviation case
    month_candidates = ["September" if candidate.lower() == "sept" else 
                        candidate for candidate in month_candidates]

    # Go through candidates from the string and try to get month number
    month_number = None
    for candidate in month_candidates:
        # First, try converting full month name
        try:
            month_number = datetime.strptime(candidate, "%B").month
        except ValueError:
            # If error, try abbreviated month name
            try:
                month_number = datetime.strptime(candidate, "%b").month
            except ValueError:
                continue
        # Stop at the first month word. Without this, a later month-like word
        # would overwrite an earlier correct match.
        break

    # If no month number found, return None
    if not month_number:
        return None

    # Find day number. The word boundaries matter: a bare \d{1,2} would take
    # "20" out of "2024" if a year ever appeared before the day. The optional
    # ordinal suffix is what lets "14th" still match as a whole token.
    day_match = re.search(r"\b(\d{1,2})(?:st|nd|rd|th)?\b", raw, re.IGNORECASE)
    if day_match is None:
        return None
    day_number = int(day_match.group(1))

    # Validate date, accounting for leap year (so use a year like 2024)
    try:
        datetime(2024, month_number, day_number)
    except ValueError:
        return None

    return (month_number, day_number)


def main() -> None:
    """Print what the sheet actually contains, so we can write a parser for it."""
    worksheet = open_birthday_sheet()
    rows = worksheet.get_all_values()

    print(f"Connected to {worksheet.spreadsheet.title!r}, tab {worksheet.title!r}")
    print(f"{len(rows)} rows x {len(rows[0]) if rows else 0} columns\n")

    for i, row in enumerate(rows[:10]):
        label = "HEADER" if i == 0 else f"row {i}"
        print(f"  {label:>7} | {row}")

    if len(rows) > 10:
        print(f"  ... and {len(rows) - 10} more rows")


if __name__ == "__main__":
    main()
