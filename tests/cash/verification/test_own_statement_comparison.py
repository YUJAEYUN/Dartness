"""Modified annual reports with a public untagged balance and a synthetic tagged flow.

The III.4 excerpts and balance amounts are from test_own_statement_layouts.
Only the synthetic cash flow is changed in the discrepancy and term checks.
"""

import pytest

from dartness.cash.result import CashReportResult
from tests.cash.extraction.test_own_statement_layouts import ANGIOLAB, UXN
from tests.evaluation.test_cash_fiscal_periods import _inspect


def _annual(amount: str, *, term: str = "제 27 기", marked: bool = False) -> CashReportResult:
    # 안지오랩, 20260318000962, line 11392. 유엑스엔, 20260323001181, line 6734.
    receipt, corp, issuer, tables = (
        ("20260323001181", "01396931", "주식회사 유엑스엔", UXN)
        if marked
        else ("20260318000962", "01115044", "주식회사 안지오랩", ANGIOLAB)
    )
    balance = (
        '<SECTION-1><TITLE AASSOCNOTE="D-0-3-0-0">III. 재무에 관한 사항</TITLE>'
        '<SECTION-2><TITLE AASSOCNOTE="D-0-3-4-0">4. 재무제표</TITLE>'
        f"{tables}</SECTION-2></SECTION-1>"
    )
    row = {
        "receipt": receipt,
        "corp": corp,
        "company": issuer,
        "filed_on": "2026-03-23" if marked else "2026-03-18",
        "report": "11011",
        "start": "2025-01-01",
        "end": "2025-12-31",
        "cf_term": term,
        "cf_label": "기말현금및현금성자산",
        "cf_amount": amount,
        "context": "CFY2025eFY",
    }
    return _inspect(row, balance=balance)


def test_one_won_difference_still_blocks_a_verified_own_balance() -> None:
    report = _annual("196,440,941")
    assert report.status == "needs_review" and report.failure == "cash_statement_amount_mismatch"
    assert report.value is None
    pair = report.statement_comparison
    assert pair is not None and pair.status == "mismatch" and pair.cash_flow is not None
    assert pair.balance_sheet.raw_amount.raw_value == "196,440,940"
    assert pair.cash_flow.raw_amount.raw_value == "196,440,941"
    assert pair.to_dict()["difference_krw"] == "-1"


@pytest.mark.parametrize(
    "marked,term,amount",
    [(False, "제 27 기", "196,440,940"), (True, "제 14 기", "3,115,294,259")],
    ids=["plain", "current-marker-and-end"],
)
def test_matching_annual_terms_keep_the_own_balance(marked: bool, term: str, amount: str) -> None:
    report = _annual(amount, term=term, marked=marked)
    assert report.status == "document_non_match"
    pair = report.statement_comparison
    assert pair is not None and pair.status == "matched"
    assert report.value == pair.balance_sheet
    assert pair.balance_sheet.raw_amount.raw_value == amount


def test_same_amount_in_a_different_term_cannot_confirm_an_own_balance() -> None:
    pair = _annual("196,440,940", term="제 26 기").statement_comparison
    assert pair is not None and pair.status == "not_compared" and pair.cash_flow is None
