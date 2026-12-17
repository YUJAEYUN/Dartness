"""Synthetic paired statements built from the public evidence in issue #254.

The two current cells reproduce 20261116000746.xml lines 20686 and 21536.
The cover, company, other cells and all mutations are synthetic.
"""

from dataclasses import replace
from datetime import date
from decimal import Decimal
from io import BytesIO
from zipfile import ZipFile

import pytest

from dartness.cash.contract import CashQuery, CashValue
from dartness.cash.extraction.candidates import StoredCashReport
from dartness.cash.result import CashReportResult
from dartness.cash.workflows.report import inspect_cash_report
from tests.cash.workflows.test_latest_cash import CORP, NOW, synthetic

AS_OF = date(2026, 9, 30)
DART_CLOSING = "dart_CashAndCashEquivalentsAtEndOfPeriodCf"
IFRS_CASH = "ifrs-full_CashAndCashEquivalents"
CONTEXT = (
    "CFY2026eTQA_ifrs-full_ConsolidatedAndSeparateFinancialStatementsAxis_ifrs-full_SeparateMember"
)
BALANCE = f'<TE ACODE="{IFRS_CASH}" ACONTEXT="{CONTEXT}" ADECIMAL="0" ANEGATED="N">232,751,377</TE>'
FLOW = f"""<TABLE-GROUP ACLASS="{{XBRL}}CF_S">
<TABLE><TR><TD>현금흐름표</TD></TR>
<TR><TD>제10기3분기 2026.01.01 부터 2026.09.30 까지</TD></TR>
<TR><TD>제9기3분기 2025.01.01 부터 2025.09.30 까지</TD></TR>
<TR><TD>(단위 : 원)</TD></TR></TABLE>
<TABLE><TR><TH></TH><TH>제10기3분기</TH><TH>제9기3분기</TH></TR>
<TR><TD>기초현금및현금성자산</TD><TD>90,286,724</TD><TD>3</TD></TR>
<TR><TD>기말현금및현금성자산</TD>
<TE ACODE="{DART_CLOSING}" ACONTEXT="{CONTEXT}" ADECIMAL="0" ANEGATED="N">292,306,395</TE>
<TD>6,850,340,611</TD></TR></TABLE></TABLE-GROUP>"""
NOTES = "<P>주석 6. 2026.03.31 현재 보통예금 292,306,395원</P>"


def paired_report(flow: str = FLOW, *, cover_start: str = "20260101") -> StoredCashReport:
    original = synthetic(True)
    name = original.disclosure.receipt + ".xml"
    with ZipFile(BytesIO(original.archive)) as archive:
        document = archive.read(name).decode()
    start = date.fromisoformat(cover_start)
    document = (
        document.replace("20260101", cover_start)
        .replace("2026년01월01일", f"{start:%Y년%m월%d일}")
        .replace("<TD>700</TD>", BALANCE)
        .replace("</BODY>", flow + NOTES + "</BODY>")
    )
    buf = BytesIO()
    with ZipFile(buf, "w") as target:
        target.writestr(name, document)
    return replace(original, archive=buf.getvalue())


def inspect(source: StoredCashReport, day: date = AS_OF) -> CashReportResult:
    return inspect_cash_report(
        source.disclosure,
        CashQuery(CORP, day),
        "standalone",
        Decimal("50000000000"),
        source.archive,
        NOW,
        report_code="11013",
    )


@pytest.mark.parametrize("account", [DART_CLOSING, IFRS_CASH])
@pytest.mark.parametrize(
    ("closing", "status", "difference"),
    [("292,306,395", "mismatch", "-59555018"), ("232,751,377", "matched", "0")],
)
def test_compare_only_current_cells_and_keep_both_locations(
    account: str, closing: str, status: str, difference: str
) -> None:
    flow = FLOW.replace(DART_CLOSING, account).replace("292,306,395", closing)
    result = inspect(paired_report(flow))
    data = result.to_dict()
    comparison = data["statement_comparison"]
    assert isinstance(comparison, dict)
    assert comparison["status"] == status
    assert comparison["difference_krw"] == difference
    balance, cash_flow = comparison["balance_sheet"], comparison["cash_flow"]
    assert balance["amount_krw"] == "232751377"
    assert "{XBRL}BS_S" in balance["locator"]
    assert balance["locator"].endswith("table[2]/tr[2]/td[2]")
    assert cash_flow["amount_krw"] == closing.replace(",", "")
    assert "{XBRL}CF_S" in cash_flow["locator"]
    assert cash_flow["locator"].endswith("table[2]/tr[3]/td[2]")
    if status == "mismatch":
        # Both amounts are below the threshold. The discrepancy still matters.
        assert result.status == "needs_review"
        assert result.failure == "cash_statement_amount_mismatch"
        assert data["amount_krw"] is None
    else:
        assert result.status == "document_non_match"
        assert data["amount_krw"] == "232751377"


@pytest.mark.parametrize(
    "flow",
    [
        pytest.param("", id="notes-only"),
        pytest.param(FLOW + FLOW, id="duplicate-groups"),
        pytest.param(FLOW.replace("CF_S", "CF_C"), id="consolidated-group"),
        pytest.param(FLOW.replace("SeparateMember", "ConsolidatedMember"), id="wrong-member"),
        pytest.param(FLOW.replace("기말현금", "기초현금"), id="opening"),
        pytest.param(FLOW.replace("기말현금및현금성자산", "현금및현금성자산의 증감"), id="change"),
        pytest.param(FLOW.replace(DART_CLOSING, "dart_CashAndDuefromBanks"), id="other-account"),
        pytest.param(FLOW.replace("단위 : 원", "단위 : USD"), id="currency"),
        pytest.param(FLOW.replace("단위 : 원", "단위 : 천원"), id="precision-conflict"),
        pytest.param(FLOW.replace("2026.09.30", "2026.06.30"), id="wrong-end"),
        pytest.param(FLOW.replace("CFY2026eTQA", "PFY2025eTQA"), id="prior-context"),
    ],
)
def test_unusable_flow_or_note_does_not_contradict_a_verified_balance(flow: str) -> None:
    result = inspect(paired_report(flow))
    assert result.status == "document_non_match"
    assert isinstance(result.value, CashValue) and result.value.amount_krw == Decimal(232751377)
    comparison = result.to_dict()["statement_comparison"]
    assert isinstance(comparison, dict) and comparison["status"] == "not_compared"


def test_cover_start_and_current_flow_period_must_agree() -> None:
    result = inspect(paired_report(cover_start="20260401"))
    assert result.status == "document_non_match"
    comparison = result.to_dict()["statement_comparison"]
    assert isinstance(comparison, dict) and comparison["status"] == "not_compared"


def test_prior_balance_is_not_compared_with_the_current_closing_cash() -> None:
    result = inspect(paired_report(), date(2025, 12, 31))
    assert isinstance(result.value, CashValue) and result.value.amount_krw == Decimal(600)
    comparison = result.to_dict()["statement_comparison"]
    assert isinstance(comparison, dict) and comparison["status"] == "not_compared"
