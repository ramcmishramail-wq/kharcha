"""Working out how a statement writes its dates.

03/04/2026 is April in India and March in the United States. One date cannot settle that, but a
whole file usually can, so the format is chosen once per file and never per row.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Literal

DateOrder = Literal["day", "month"]

DAY_FIRST = (
    "%d/%m/%Y", "%d/%m/%y", "%d-%m-%Y", "%d-%m-%y", "%d.%m.%Y", "%d.%m.%y",
    "%d-%b-%Y", "%d-%b-%y", "%d %b %Y", "%d %b %y", "%d/%b/%Y", "%d %B %Y", "%d-%B-%Y",
)  # fmt: skip
YEAR_FIRST = ("%Y-%m-%d", "%Y/%m/%d")
MONTH_FIRST = ("%m/%d/%Y", "%m/%d/%y", "%m-%d-%Y", "%m-%d-%y", "%b %d, %Y", "%B %d, %Y")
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
    # A year such as 0026 or 9026 is a misprint, and would put the row where nobody looks.
    return parsed if 1970 <= parsed.year <= 2100 else None


def order_of(fmt: str) -> DateOrder | None:
    """What comes first in the format. None for dates that start with the year."""
    return "day" if fmt in DAY_FIRST else "month" if fmt in MONTH_FIRST else None


def choose_format(samples: list[str], order: DateOrder | None = None) -> tuple[str, bool] | None:
    """Pick the format that reads the most samples.

    The second value says whether the samples fit just as well with day and month exchanged. Then
    ``order`` decides, and without it the day comes first, as it does on statements in India.
    """
    scores = {fmt: sum(parse_date(s, fmt) is not None for s in samples) for fmt in FORMATS}
    most = max(scores.values())
    if most == 0:
        return None
    tied = [fmt for fmt in FORMATS if scores[fmt] == most]
    wanted = [fmt for fmt in tied if order_of(fmt) == order]
    either = {"day", "month"} <= {order_of(fmt) for fmt in tied}
    return (wanted or tied)[0], either
