"""Working out how a statement writes its dates.

03/04/2026 is April in India and March in the United States. One date cannot settle that, but a
whole file usually can, so the format is chosen once per file and never per row.
"""

from __future__ import annotations

from datetime import date, datetime

DAY_FIRST = (
    "%d/%m/%Y", "%d/%m/%y", "%d-%m-%Y", "%d-%m-%y", "%d.%m.%Y", "%d.%m.%y",
    "%d-%b-%Y", "%d-%b-%y", "%d %b %Y", "%d %b %y", "%d/%b/%Y", "%d %B %Y", "%d-%B-%Y",
)  # fmt: skip
YEAR_FIRST = ("%Y-%m-%d", "%Y/%m/%d")
MONTH_FIRST = ("%m/%d/%Y", "%m/%d/%y", "%m-%d-%Y", "%b %d, %Y", "%B %d, %Y")
FORMATS = (*DAY_FIRST, *YEAR_FIRST, *MONTH_FIRST)


def _strip_time(text: str) -> str:
    """Drop a trailing clock time, as in ``05/04/2026 14:32:10``."""
    head, _, tail = text.strip().partition(" ")
    if tail and tail[0].isdigit() and ":" in tail:
        return head
    if "T" in head and ":" in head:
        return head.split("T")[0]
    return text.strip()


def parse_date(text: str, fmt: str) -> date | None:
    try:
        parsed = datetime.strptime(_strip_time(text), fmt).date()
    except ValueError:
        return None
    # %Y accepts "26" as the year 26, which would hide the two-digit format.
    return parsed if 1970 <= parsed.year <= 2100 else None


def choose_format(samples: list[str]) -> tuple[str, bool] | None:
    """Pick the format that reads the most samples, earlier formats winning ties.

    The second value says whether the choice was a guess: another format, with day and month
    swapped, would have read every sample as well.
    """
    scores = {fmt: sum(parse_date(s, fmt) is not None for s in samples) for fmt in FORMATS}
    best = max(FORMATS, key=lambda fmt: scores[fmt])
    if scores[best] == 0:
        return None
    swapped = [f for f in MONTH_FIRST if scores[f] == scores[best]]
    return best, best in DAY_FIRST and bool(swapped)
