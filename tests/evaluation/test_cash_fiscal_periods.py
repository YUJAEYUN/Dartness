"""2026-12-28에 수집한 OpenDART document.xml의 당기 칸을 옮긴 개발용 가공 사례.

2026-12-29에 ZIP과 본문 해시를 확인하고 표지와 두 표의 당기 열을 다시 읽었다.
fiscal-periods.tsv의 xml_sha256은 본문 전체 해시다. bs_line과 cf_line은 원문에서
법인 자체 재무상태표와 현금흐름표의 당기 금액 칸(둘째 열, 원)이 있는 줄 번호다.
공시 주소는 https://dart.fss.or.kr/dsaf001/main.do?rcpNo= 뒤에 receipt를 붙인다.

두 표 모두 SeparateMember, 정밀도 0, 부호 반전 없음이다. 표지 날짜, 두 표의 기수,
당기 행 이름과 금액, 계정과 문맥 표식을 보존하고 다른 행·열과 서식을 생략했다.
반례는 이 자료를 변형했다. 정정 이력·전수 발행이나 새 법인에 대한 평가는 제외한다.
"""

import csv
from datetime import date, datetime
from decimal import Decimal

import pytest

from dartness.cash.contract import CashQuery
from dartness.cash.result import CashReportResult
from dartness.cash.workflows.report import inspect_cash_report
from dartness.disclosures.types import Disclosure
from dartness.query.contract import SEOUL
from tests import FIXTURES
from tests.cash.verification.test_cash_statement_comparison import DART_CLOSING, IFRS_CASH
from tests.evaluation.test_assembly_statement_conflict import _archive

with (FIXTURES / "cash/fiscal-periods.tsv").open(encoding="utf-8", newline="") as stream:
    CASES = {row["corp"]: row for row in csv.DictReader(stream, delimiter="\t")}
assert len(CASES) == 41

REPORTS = {"11011": "사업보고서", "11012": "반기보고서", "11013": "분기보고서"}
MINIMUM = Decimal(50_000_000_000)
SCOPE = "ifrs-full_ConsolidatedAndSeparateFinancialStatementsAxis_ifrs-full_SeparateMember"


def _statement(row: dict[str, str], group: str) -> str:
    end = date.fromisoformat(row["end"])
    start = date.fromisoformat(row["start"])
    if group == "bs":
        title, account, dates = "재무상태표", IFRS_CASH, f"{end:%Y.%m.%d} 현재"
    else:
        title, account = "현금흐름표", DART_CLOSING
        dates = f"{start:%Y.%m.%d} 부터 {end:%Y.%m.%d} 까지"
    term = row[group + "_term"]
    return f"""<TABLE-GROUP ACLASS="{{XBRL}}{group.upper()}_S">
<TABLE><TR><TD>{title}</TD></TR><TR><TD>{term} {dates}</TD></TR>
<TR><TD>(단위 : 원)</TD></TR></TABLE>
<TABLE><TR><TH></TH><TH>{term}</TH></TR>
<TR><TD>{row[group + "_label"]}</TD>
<TE ACODE="{account}" ACONTEXT="{row["context"]}_{SCOPE}" ADECIMAL="0" ANEGATED="N">
{row[group + "_amount"]}</TE></TR></TABLE></TABLE-GROUP>"""


def _inspect(
    row: dict[str, str], *, balance: str | None = None, flow: str | None = None
) -> CashReportResult:
    kind = REPORTS[row["report"]]
    end = date.fromisoformat(row["end"])
    filing = Disclosure(
        row["receipt"],
        row["corp"],
        row["company"],
        "",
        "",
        f"{kind} ({end:%Y.%m})",
        date.fromisoformat(row["filed_on"]),
        "",
        "",
    )
    start = date.fromisoformat(row["start"])
    document = f"""<DOCUMENT><DOCUMENT-NAME ACODE="{row["report"]}">{kind}</DOCUMENT-NAME>
<COMPANY-NAME AREGCIK="{filing.corp_code}">{filing.corp_name}</COMPANY-NAME><BODY><COVER>
<TU AUNIT="PERIODFROM" AUNITVALUE="{start:%Y%m%d}">{start:%Y.%m.%d}</TU>
<TU AUNIT="PERIODTO" AUNITVALUE="{end:%Y%m%d}">{end:%Y.%m.%d}</TU>
</COVER>{balance or _statement(row, "bs")}{flow or _statement(row, "cf")}</BODY></DOCUMENT>"""
    return inspect_cash_report(
        filing,
        CashQuery(filing.corp_code, end),
        "standalone",
        MINIMUM,
        _archive(filing.receipt, document.encode()),
        datetime(2026, 12, 28, tzinfo=SEOUL),
        report_code=row["report"],
    )


@pytest.mark.parametrize("corp", CASES)
def test_published_closing_cells_agree_in_the_reported_fiscal_period(corp: str) -> None:
    row = CASES[corp]
    result = _inspect(row)
    pair = result.statement_comparison
    assert pair is not None and pair.status == "matched"
    assert pair.cash_flow is not None and result.value == pair.balance_sheet
    for group, cell in (("bs", pair.balance_sheet), ("cf", pair.cash_flow)):
        assert cell.as_of == date.fromisoformat(row["end"]) and cell.basis == "standalone"
        assert cell.raw_amount.unit == "원" and cell.raw_amount.raw_value == row[group + "_amount"]
        assert cell.amount_krw == Decimal(row[group + "_amount"].replace(",", ""))
        assert cell.evidence.receipt_number == row["receipt"]
        assert f"{{XBRL}}{group.upper()}_S" in cell.evidence.locator
        assert cell.evidence.locator.endswith("table[2]/tr[2]/td[2]")
    expected = Decimal(row["bs_amount"].replace(",", ""))
    assert result.status == ("document_match" if expected >= MINIMUM else "document_non_match")


@pytest.mark.parametrize(
    ("corp", "group", "old", "new"),
    [
        ("00122348", "bs", "CFY2025eFY", "PFY2025eFY"),
        ("00164706", "cf", "CFY2025eTQA", "CFY2026eTQA"),
        ("00544452", "cf", "CFY2026eHYA", "CFY2026eFQA"),
        ("01535150", "bs", "CFY2026eFY", "CFY2026eFQA"),
        ("01987779", "cf", "2026.02.06", "2026.02.01"),
        ("01987779", "cf", "제 1 기 3분기", "제 2 기 3분기"),
        ("01987779", "bs", "3분기말", "1분기말"),
        ("01987779", "cf", "SeparateMember", "ConsolidatedMember"),
        ("01987779", "bs", IFRS_CASH, "entity01987779_CustomCash"),
        ("00115676", "cf", DART_CLOSING, "ifrs-full_IncreaseDecreaseInCashAndCashEquivalents"),
        ("00115676", "cf", "Ⅳ+Ⅴ+Ⅵ", "제한된 현금"),
        ("00399694", "cf", "당분기말", "당분기초"),
        ("00399694", "cf", 'ANEGATED="N"', 'ANEGATED="Y"'),
    ],
)
def test_conflicting_cell_cannot_corroborate_the_balance(
    corp: str, group: str, old: str, new: str
) -> None:
    row = CASES[corp]
    original = _statement(row, group)
    assert old in original
    changed = original.replace(old, new)
    result = _inspect(row, balance=changed) if group == "bs" else _inspect(row, flow=changed)
    pair = result.statement_comparison
    assert pair is not None and pair.status == "not_compared" and pair.cash_flow is None


@pytest.mark.parametrize(
    ("corp", "context"),
    [("00122348", "CFY2026eFY"), ("00544452", "CFY2026eFQA"), ("01276594", "CFY2026eHYA")],
)
def test_same_context_on_both_cells_does_not_override_the_reported_period(
    corp: str, context: str
) -> None:
    result = _inspect(dict(CASES[corp], context=context))
    pair = result.statement_comparison
    assert pair is not None and pair.status == "not_compared"


def test_report_code_cannot_disagree_with_both_half_year_headers() -> None:
    result = _inspect(dict(CASES["00544452"], report="11011"))
    pair = result.statement_comparison
    assert pair is not None and pair.status == "not_compared"


def test_multiple_closing_labels_are_ambiguous_even_if_the_numbers_match() -> None:
    row = CASES["00115676"]
    flow = _statement(row, "cf")
    closing = flow[flow.rindex("<TR>") : flow.rindex("</TR>") + 5]
    duplicate = closing.replace(row["cf_label"], "기말현금및현금성자산")
    result = _inspect(row, flow=flow.replace(closing, closing + duplicate))
    pair = result.statement_comparison
    assert pair is not None and pair.status == "not_compared"


@pytest.mark.parametrize("corp", ["00122348", "00544452", "01535150", "02029258", "00115676"])
def test_one_won_discrepancy_is_a_hold_even_when_both_pass_or_both_fail(corp: str) -> None:
    row = CASES[corp]
    amount = int(row["cf_amount"].replace(",", ""))
    result = _inspect(dict(row, cf_amount=f"{amount + 1:,}"))
    assert result.status == "needs_review" and result.failure == "cash_statement_amount_mismatch"
    assert result.value is None
    pair = result.statement_comparison
    assert pair is not None and pair.status == "mismatch"
    assert pair.to_dict()["difference_krw"] == "-1"


@pytest.mark.parametrize("corp", ["01535150", "02029258", "00115676"])
def test_located_but_unreadable_closing_cell_retains_the_m1_blocking_reason(corp: str) -> None:
    row = CASES[corp]
    result = _inspect(dict(row, cf_amount=f"({row['cf_amount']})"))
    pair = result.statement_comparison
    assert pair is not None and pair.cash_flow is None
    assert pair.reason == "closing_cash_amount_unverified"
