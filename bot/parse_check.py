"""Self-check for the cleaning functions in bot/sheets.py.

No network, no database -- just your two functions against the shapes that
actually appear in the roster spreadsheet, plus the edge cases that will show
up eventually.

    .venv/bin/python -m bot.parse_check
"""

from __future__ import annotations

from bot.sheets import clean_name, parse_birthday

NAME_CASES: list[tuple[str, str]] = [
    ("Ava", "Ava"),
    ("  Ben  ", "Ben"),
    ("\tChloe\n", "Chloe"),
    ("Mary  Anne", "Mary Anne"),      # collapse internal runs
    ("   ", ""),
    ("", ""),
]

BIRTHDAY_CASES: list[tuple[str, tuple[int, int] | None]] = [
    # shapes straight from the sheet
    ("December 25, 1999", (12, 25)),
    ("August 14th, 2003", (8, 14)),
    ("January 3rd, 2004", (1, 3)),
    ("July 23rd, 2002", (7, 23)),
    ("November 9th, 2000", (11, 9)),
    ("April 18th,2001", (4, 18)),                    # no space after comma
    ("June 30", (6, 30)),                            # no year at all
    ("Oct 31st, 4 BC (and trailing junk)", (10, 31)),  # abbreviation + nonsense
    # variations that will turn up sooner or later
    ("  march 4  ", (3, 4)),                         # lowercase, padded
    ("Sept 8, 2001", (9, 8)),                        # four-letter abbreviation
    ("FEB 29, 2000", (2, 29)),                       # shouting, leap day
    ("1st of May", (5, 1)),                          # day before month
    # things that must be rejected
    ("", None),
    ("   ", None),
    ("ask me later", None),
    ("Smarch 12th", None),                           # not a month
    ("February 31, 1999", None),                     # impossible day
    ("June 0", None),
    ("June 32", None),
]


def _run(label: str, cases: list, func) -> int:
    print(f"\n{label}")
    print("-" * len(label))
    failures = 0
    for raw, expected in cases:
        try:
            got = func(raw)
        except Exception as exc:                     # noqa: BLE001
            got = f"raised {type(exc).__name__}: {exc}"
        ok = got == expected
        if not ok:
            failures += 1
        print(f"  {'ok ' if ok else 'FAIL'}  {raw!r:<36} -> {got!r}"
              + ("" if ok else f"   expected {expected!r}"))
    return failures


def main() -> None:
    failures = _run("clean_name", NAME_CASES, clean_name)
    failures += _run("parse_birthday", BIRTHDAY_CASES, parse_birthday)

    total = len(NAME_CASES) + len(BIRTHDAY_CASES)
    print(f"\n{total - failures}/{total} passing")
    if failures:
        print("Keep going -- rerun this after each change.")
    else:
        print("All green. Run the real sync with: .venv/bin/python -m bot.sync")


if __name__ == "__main__":
    main()
