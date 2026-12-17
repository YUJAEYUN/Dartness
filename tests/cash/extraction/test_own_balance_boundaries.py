"""Adversarial variants of a verified real standalone balance sheet."""

from datetime import date
from io import BytesIO
from zipfile import ZIP_DEFLATED, ZipFile

import pytest

from dartness.cash.contract import CashQuery, CashValue
from dartness.cash.workflows.financial_api import query_cash_financial_api
from dartness.cash_report import inspect_cash_report
from dartness.disclosures.types import Disclosure
from tests.cash.extraction.test_own_balance_format import AS_OF, CHECKED, MINIMUM, SOURCES

RECEIPT = "20260323000522"
MEMBER = RECEIPT + ".xml"
OPENING = '<TITLE ATOC="Y" AASSOCNOTE="D-0-3-4-0"'
PROGEN = Disclosure(RECEIPT, "01156795", "프로젠", "", "", "사업보고서", date(2026, 3, 23), "", "")


@pytest.mark.parametrize(
    "edits",
    [
        pytest.param(
            [("제 28 기 기말", "제 28 (전) 기 기말")], id="prior-header-in-current-column"
        ),
        pytest.param(
            [("제 28 기 2025년", "제 28 기 2024년"), ("제 27 기 2024년", "제 27 기 2025년")],
            id="swapped-period-dates",
        ),
        pytest.param(
            [('HEIGHT="23">자산</TD>', 'HEIGHT="23">(단위 : 천원)</TD>')],
            id="conflicting-unit-in-amount-table",
        ),
        pytest.param(
            [("주식회사 프로젠</TD>", "주식회사 판도라티비</TD>")], id="other-issuer-in-table"
        ),
        pytest.param(
            [("4. Separate financial statements", "4. Consolidated financial statements")],
            id="conflicting-scope-in-section-title",
        ),
        pytest.param([("4. 재무제표</TITLE>", "4. 재무제표 주석</TITLE>")], id="notes-section"),
        pytest.param([("재 무 상 태 표", "현 금 흐 름 표")], id="cash-flow-table"),
        pytest.param(
            [(">현금및현금성자산</TD>", ">현금및예치금</TD>")],
            id="cash-only-in-other-tables",
        ),
        pytest.param(
            [
                (
                    'HEIGHT="23">515,417,398</TD>',
                    'HEIGHT="23" ACONTEXT="PFY_ConsolidatedMember">515,417,398</TD>',
                )
            ],
            id="money-cell-identifies-another-period-and-scope",
        ),
    ],
)
def test_contradictory_original_cannot_produce_an_amount(edits: list[tuple[str, str]]) -> None:
    with ZipFile(SOURCES / (RECEIPT + ".zip")) as archive:
        text = archive.read(MEMBER).decode("utf-8")
    start = text.index(OPENING)
    period_end = text.index("</TABLE>", start) + len("</TABLE>")
    end = text.index("</TABLE>", period_end) + len("</TABLE>")
    own = text[start:end]
    for original, replacement in edits:
        assert own.count(original) == 1
        own = own.replace(original, replacement)
    payload = BytesIO()
    with ZipFile(payload, "w", ZIP_DEFLATED) as changed:
        changed.writestr(MEMBER, (text[:start] + own + text[end:]).encode("utf-8"))

    result = inspect_cash_report(
        PROGEN,
        CashQuery(PROGEN.corp_code, AS_OF, "standalone"),
        "standalone",
        MINIMUM,
        payload.getvalue(),
        CHECKED,
    )
    assert result.status == "needs_review"
    assert not isinstance(result.value, CashValue)


def test_financial_api_option_records_native_scope_without_an_api_call() -> None:
    def unexpected_fetch(endpoint: str, parameters: dict[str, str]) -> bytes:
        pytest.fail("법인 자체 절의 현금은 원문으로 확인합니다")

    result = query_cash_financial_api(
        PROGEN,
        CashQuery(PROGEN.corp_code, AS_OF, "standalone"),
        "standalone",
        MINIMUM,
        "2025",
        (SOURCES / (RECEIPT + ".zip")).read_bytes(),
        CHECKED,
        fetch=unexpected_fetch,
    ).to_dict()
    assert result["status"] == "document_non_match"
    audit = result["financial_api"]
    assert isinstance(audit, dict)
    assert audit["responses_received"] == 0
    assert audit["path"] == "document_fallback"
    assert audit["scope_origin"] == "native_own_statement_section"
