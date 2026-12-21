"""Reduced SK REIT listing reproducer. No time-of-day inference from a receipt.

Two actual OpenDART rows (company query, later market query), synthetic roster
padding and a simulated closing check. See docs/briefings/0276-market-cash.md.
"""

from dataclasses import replace
from datetime import date, datetime

from dartness.cash.workflows.latest import latest_period_rows
from dartness.companies.universe import UniverseSnapshot, collect_universe
from dartness.disclosures.coverage import compare_listings
from dartness.disclosures.listing import ListRequest, ListResult
from dartness.disclosures.types import Disclosure
from dartness.query.contract import SEOUL
from tests.companies.test_listed_universe import FakeDart

DAY = date(2026, 12, 9)
START = date(2026, 9, 1)
JUNE = Disclosure(
    "20260908000397",
    "01535150",
    "SK리츠",
    "Y",
    "395400",
    "사업보고서 (2026.06)",
    date(2026, 9, 8),
    "SK리츠",
    "연",
)
SEPT = replace(JUNE, receipt="20261209000476", report_name="사업보고서 (2026.09)", filed_on=DAY)


def _roster() -> UniverseSnapshot:
    observed = datetime(2026, 12, 9, 6, tzinfo=SEOUL)
    base = collect_universe(observed, max_requests=10, fetch=FakeDart(), clock=lambda: observed)
    first, *others = base.companies
    change = replace(
        first,
        corp_code=JUNE.corp_code,
        stock_code=JUNE.stock_code,
        name=JUNE.corp_name,
        registry_stock_codes=(JUNE.stock_code,),
    )
    return replace(
        base,
        companies=(change, *others),
        profile_sha256=tuple(
            (JUNE.corp_code if c == first.corp_code else c, d) for c, d in base.profile_sha256
        ),
    )


def test_same_day_new_period_invalidates_earlier_nonmatch() -> None:
    roster = _roster()
    direct = tuple(
        ListResult(
            ListRequest(START, DAY, c.corp_code, full_period=True),
            1,
            (JUNE,) if c.corp_code == JUNE.corp_code else (),
        )
        for c in roster.companies
    )
    initial = ListResult(ListRequest(START, DAY), 4, (JUNE,))
    closing = ListResult(ListRequest(DAY, DAY), 1, (SEPT,))
    result = compare_listings(roster, initial, direct, final_day=closing)
    assert not result.complete
    assert result.day_changes == (SEPT.receipt,)
    assert result.recheck_codes == (JUNE.corp_code,)
    assert latest_period_rows(initial.items) == (JUNE,)
    assert latest_period_rows(initial.items + closing.items) == (SEPT,)
