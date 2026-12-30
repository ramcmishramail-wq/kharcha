"""Statements nobody thought of, made up by hypothesis."""

from __future__ import annotations

import contextlib
import csv
import io
import itertools
from datetime import date

from hypothesis import given, settings
from hypothesis import strategies as st
from writers import FORMATS

from kharcha.demo import Entry, Generator
from kharcha.money import AmountError, format_inr, parse_amount, to_plain
from kharcha.services.ledger import Fingerprinter
from kharcha.services.reconcile import Row, check_rows
from kharcha.statements import StatementError, parse_statement

money = st.integers(1, 10**11)
signed = money | money.map(lambda paise: -paise)
days = st.dates(date(2015, 1, 1), date(2035, 12, 31))
words = st.text(st.sampled_from("ABCXYZ 0189-/@.,&'\"|;"), min_size=1, max_size=60).filter(
    lambda text: any(ch.isalpha() for ch in text)
)
entries = st.lists(st.builds(Entry, days, words, signed), min_size=1, max_size=25).map(
    lambda rows: sorted(rows, key=lambda row: row.day)
)


def as_csv(rows: list[Entry], opening: int, delimiter: str) -> bytes:
    out = io.StringIO()
    writer = csv.writer(out, delimiter=delimiter)
    writer.writerow(["Date", "Narration", "Withdrawal", "Deposit", "Balance"])
    for row in rows:
        opening += row.paise
        spent, got = max(-row.paise, 0), max(row.paise, 0)
        writer.writerow(
            [
                f"{row.day:%d/%m/%Y}",
                row.text,
                format_inr(spent) if spent else "",
                format_inr(got) if got else "",
                to_plain(opening),
            ]
        )
    return out.getvalue().encode()


@settings(max_examples=300, deadline=None)
@given(entries, st.integers(-(10**9), 10**9), st.sampled_from(",\t"))
def test_what_goes_in_comes_out(rows: list[Entry], opening: int, delimiter: str) -> None:
    result = parse_statement(as_csv(rows, opening, delimiter))
    assert result.unreadable == []
    assert [(r.date, r.amount_paise) for r in result.rows] == [(e.day, e.paise) for e in rows]
    assert [r.description for r in result.rows] == [" ".join(e.text.split()) for e in rows]
    assert result.balance_check is None or not result.balance_check.broken_places


@given(signed)
def test_printed_amounts_read_back(paise: int) -> None:
    assert parse_amount(format_inr(paise)) == (paise, None)
    assert parse_amount(to_plain(paise)) == (paise, None)
    assert parse_amount(f"INR{to_plain(abs(paise))}Cr") == (abs(paise), "CR")


@given(st.text(max_size=30))
def test_any_text_is_an_amount_or_refused(text: str) -> None:
    with contextlib.suppress(AmountError):
        parse_amount(text)


@settings(max_examples=300, deadline=None)
@given(
    st.binary(max_size=400)
    | st.text(max_size=400).map(str.encode)
    | st.builds(
        lambda start, rest: start + rest,
        st.sampled_from(
            [b"%PDF-1.4\n", b"PK\x03\x04", b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1", b"<html>"]
        ),
        st.binary(max_size=400),
    )
)
def test_damaged_files_are_refused_politely(data: bytes) -> None:
    with contextlib.suppress(StatementError):
        parse_statement(data)


@given(entries, st.data())
def test_overlapping_statements_never_repeat_a_transaction(
    rows: list[Entry], data: st.DataObject
) -> None:
    """Two statements that both cover whole days add up to one statement over all of them."""

    def prints(part: list[Entry]) -> list[str]:
        maker = Fingerprinter()
        return [maker.next(e.day, e.paise, e.text) for e in part]

    start = data.draw(st.sampled_from([e.day for e in rows]))
    end = data.draw(st.sampled_from([e.day for e in rows if e.day >= start]))
    first = prints([e for e in rows if e.day <= end])
    second = prints([e for e in rows if e.day >= start])
    assert len(set(prints(rows))) == len(rows)
    assert set(first) | set(second) == set(prints(rows))


def printed(rows: list[Entry], opening: int) -> list[Row]:
    balances = itertools.accumulate((row.paise for row in rows), initial=opening)
    return [Row(e.day, e.paise, b) for e, b in zip(rows, list(balances)[1:], strict=True)]


# Few days and small amounts, so that days fill up and balances come round again.
busy = st.lists(
    st.builds(
        Entry,
        st.dates(date(2026, 4, 1), date(2026, 4, 4)),
        st.just("X"),
        st.integers(-3, 3).filter(bool),
    ),
    min_size=1,
    max_size=14,
).map(lambda rows: sorted(rows, key=lambda row: row.day))


@settings(max_examples=400)
@given(busy | entries, st.integers(-(10**9), 10**9), st.data())
def test_the_order_within_a_day_never_matters(
    rows: list[Entry], opening: int, data: st.DataObject
) -> None:
    whole = data.draw(st.permutations(printed(rows, opening)))
    whole.sort(key=lambda row: row.date)
    check = check_rows(opening, whole)
    assert check and check.gaps == []
    assert check.stated_paise == check.ledger_paise == opening + sum(row.paise for row in rows)
    assert check.opening_paise == opening


@settings(max_examples=400)
@given(busy | entries, busy, st.integers(-9, 9), st.integers(-9, 9), st.data())
def test_every_difference_from_the_bank_is_accounted_for(
    rows: list[Entry], typed: list[Entry], opening: int, wrong: int, data: st.DataObject
) -> None:
    """Whatever is lost, typed in or started wrongly, the reasons given add up to the difference."""
    kept = data.draw(st.lists(st.sampled_from(printed(rows, opening)), min_size=1, unique_by=id))
    ledger = [*kept, *(Row(entry.day, entry.paise, None) for entry in typed)]
    check = check_rows(wrong, sorted(ledger, key=lambda row: row.date))
    assert check
    reasons = [gap.amount_paise * (1 if gap.kind == "missing" else -1) for gap in check.gaps]
    assert all(reasons)
    difference = check.stated_paise - check.ledger_paise
    assert difference == check.opening_paise - wrong + sum(reasons)


@given(entries, st.integers(-(10**9), 10**9), st.data())
def test_a_missing_day_is_always_noticed(
    rows: list[Entry], opening: int, data: st.DataObject
) -> None:
    gone = data.draw(st.sampled_from([e.day for e in rows]))
    lost = sum(e.paise for e in rows if e.day == gone)
    if lost and rows[0].day < gone < rows[-1].day:
        left = [row for row in printed(rows, opening) if row.date != gone]
        check = check_rows(opening, left)
        assert check and [gap.amount_paise for gap in check.gaps] == [lost]


SOUND = {
    name: FORMATS[name](Generator(date(2026, 6, 30), months=1).bank[:8], 85_000_00)
    for name in ("xlsx", "xls", "pdf ruled", "pdf plain")
}


@settings(max_examples=120, deadline=None)
@given(
    st.sampled_from(sorted(SOUND)),
    st.lists(st.tuples(st.floats(0, 1, exclude_max=True), st.integers(0, 255)), max_size=12),
    st.floats(0.05, 1),
)
def test_damage_to_a_real_file_never_crashes(
    name: str, changes: list[tuple[float, int]], length: float
) -> None:
    data = bytearray(SOUND[name])
    for where, value in changes:
        data[int(where * len(data))] = value
    with contextlib.suppress(StatementError):
        parse_statement(bytes(data[: int(length * len(data))]))
