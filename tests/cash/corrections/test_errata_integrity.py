"""Modified Kayang Q3 notices. Keep both original amounts and vary the other evidence."""

import pytest

from dartness.cash.workflows.latest import LatestCashResult
from tests.cash.corrections import test_errata_presentation as notices
from tests.cash.corrections import test_quarter_titles as titles
from tests.corrections import test_errata_row_groups as groups
from tests.corrections.test_errata_details import _compare

official_pair = notices.official_pair
quarterly_pair = notices.quarterly_pair
type Case = notices.Case


def _assert_period_held(result: LatestCashResult) -> None:
    assert result.status == "needs_review" and result.report is None
    assert result.reason and result.reason.startswith("correction_binding_unresolved:")
    audit = result.to_dict()
    assert audit["selected_receipt"] is None and audit["latest_correction_verified"] is False


def test_two_matching_covers_and_a_title_cannot_override_both_statements(
    quarterly_pair: Case,
) -> None:
    # The covers and notices now say 51, but all four dated columns still say 50.
    edited = titles._replace_cover(quarterly_pair, titles.TERM, "(제 51 기)")
    _assert_period_held(titles._replay(edited, "제51기 3분기보고서"))


@pytest.mark.parametrize("index", [0, 1], ids=["original", "correction"])
@pytest.mark.parametrize("statement", ["balance", "flow"])
def test_each_current_column_must_belong_to_the_reported_quarter(
    quarterly_pair: Case, index: int, statement: str
) -> None:
    # Change both the dated caption and the matching column header in only one table.
    current = "제 50 기 3분기"
    suffixes = ("말",) if statement == "balance" else (" 2026.01.01", "</TH>")
    edited = quarterly_pair
    for suffix in suffixes:
        edited = titles._replace_cover(
            edited, current + suffix, "제 51 기 3분기" + suffix, index=index
        )
    _assert_period_held(titles._replay(edited, titles.TERM_TITLE))


# Simplified from the current cumulative sales cell in test_errata_presentation.SALES.
APPENDIX = "<p>(주2) 정정 후</p><table><tr><td>매출액</td><td>15,093,673,838</td></tr></table>"


@pytest.mark.parametrize(
    "xml,viewer",
    [
        (APPENDIX, APPENDIX.replace("838", "839")),
        (APPENDIX, ""),
        ("<p>(주2) 정정 후 59억원</p>", "<p>(주2) 정정 후 50억원</p>"),
    ],
    ids=["one-won", "missing-table", "changed-prose"],
)
def test_a_plain_change_still_requires_its_unmerged_appendix(
    quarterly_pair: Case, xml: str, viewer: str
) -> None:
    native = notices._page(native=True, appendix=xml)
    web = notices._page(native=False, appendix=viewer)
    notices._assert_held(notices._replay(quarterly_pair, native, web))


@pytest.mark.parametrize(
    "xml,viewer",
    [
        ("(123)456", "(123)<BR/>456"),
        ("(123)(456)", "(123)<BR/>(456)"),
        ("(-1)", "(-<BR/>1)"),
    ],
    ids=["negative-then-positive", "two-negatives", "split-sign"],
)
def test_adjacent_amounts_and_signs_are_not_footnote_wraps(
    quarterly_pair: Case, xml: str, viewer: str
) -> None:
    native = notices._page(native=True, after=xml)
    web = notices._page(native=False, after=viewer)
    notices._assert_held(notices._replay(quarterly_pair, native, web))


@pytest.mark.parametrize("amount", ["155", "158"], ids=["before", "after"])
def test_viewer_wraps_still_apply_to_two_cells_below_three_rowspans(amount: str) -> None:
    native = groups._rows(groups.EARNINGS, native=True)
    wrapped = groups.EARNINGS.replace("희석 주당이익" + amount, "희석 주당이익<BR/>" + amount)
    _compare(native, groups._rows(wrapped))
