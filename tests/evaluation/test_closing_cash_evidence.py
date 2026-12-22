"""두 별도재무제표에서 발췌한 2026년 3분기 당기 금액을 대조한다.

2026-12-09 보관한 11월 16일자 DART 분기보고서 본문 XML을 12월 21일에 다시 읽었다.
두 보고서의 4-1 재무상태표와 4-4 현금흐름표 모두 당기 값은 둘째 열, 단위는 원이다.

* 코위버(00360674) 11483행과 12305행
  https://dart.fss.or.kr/dsaf001/main.do?rcpNo=20261116000870
  aa13da679704f0a0bc633449bdc5e888f080bc9a40b1235b1d585a421a34d14b
* 텔레칩스(00423177) 17073행과 18402행
  https://dart.fss.or.kr/dsaf001/main.do?rcpNo=20261116000600
  edca2e3d9943c7000fd50c41a11a52330174a71732d7206e561e972a18a4c146

해시는 각 공시 본문 전체의 SHA-256이다. 개발용 가공 사례는 당기 금액, 현금흐름표
행 이름과 당기 칸의 계정·기간·범위를 옮겼다. 회사, 기수, 전기 값과 문서 구조는
기존 합성 보고서를 쓴다. 실제 공시 전체나 정정 이력 검증 사례로 세지 않는다.
"""

from dataclasses import replace
from datetime import date
from decimal import Decimal
from io import BytesIO
from zipfile import ZipFile

import pytest

from dartness.cash.contract import CashNeedsReview
from dartness.cash.extraction.cash_flow import read_cash_flow_cash
from tests.cash.verification.test_cash_statement_comparison import (
    BALANCE,
    DART_CLOSING,
    FLOW,
    IFRS_CASH,
    inspect,
    paired_report,
)
from tests.cash.workflows.test_latest_cash import NOW

SHORT = FLOW.replace("기말현금및현금성자산", "기말의 현금")


@pytest.mark.parametrize(
    ("label", "balance", "closing", "difference"),
    [
        pytest.param("기말의 현금", "4,118,486,520", "4,524,350,380", "-405863860", id="00360674"),
        pytest.param(
            "기말의 현금 (주5,31)", "13,793,196,013", "13,816,613,914", "-23417901", id="00423177"
        ),
    ],
)
def test_short_closing_label_exposes_discrepancy_below_threshold(
    label: str, balance: str, closing: str, difference: str
) -> None:
    source = paired_report(SHORT.replace("기말의 현금", label).replace("292,306,395", closing))
    name = source.disclosure.receipt + ".xml"
    with ZipFile(BytesIO(source.archive)) as archive:
        original = archive.read(name).decode()
    assert original.count(BALANCE) == 1
    document = original.replace(BALANCE, BALANCE.replace("232,751,377", balance))
    output = BytesIO()
    with ZipFile(output, "w") as archive:
        archive.writestr(name, document)

    result = inspect(replace(source, archive=output.getvalue()))
    comparison = result.statement_comparison
    assert comparison is not None and comparison.status == "mismatch"
    assert comparison.cash_flow is not None
    assert comparison.cash_flow.as_of == date(2026, 9, 30)
    assert comparison.cash_flow.basis == "standalone"
    assert comparison.cash_flow.raw_amount.unit == "원"
    assert comparison.cash_flow.evidence.locator.endswith("table[2]/tr[3]/td[2]")
    assert comparison.cash_flow.amount_krw == Decimal(closing.replace(",", ""))
    assert comparison.balance_sheet.amount_krw == Decimal(balance.replace(",", ""))
    assert comparison.to_dict()["difference_krw"] == difference
    assert result.status == "needs_review"
    assert result.failure == "cash_statement_amount_mismatch"
    assert result.to_dict()["amount_krw"] is None


@pytest.mark.parametrize(
    ("old", "new"),
    [
        pytest.param(DART_CLOSING, IFRS_CASH, id="generic-cash"),
        pytest.param(
            DART_CLOSING, "dart_CashAndCashEquivalentsAtBeginningOfPeriodCf", id="opening"
        ),
        pytest.param("CFY2026eTQA", "PFY2025eTQA", id="prior-period"),
        pytest.param("SeparateMember", "ConsolidatedMember", id="wrong-scope"),
        pytest.param("기말의 현금", "기초의 현금", id="wrong-label"),
    ],
)
def test_short_label_requires_the_current_closing_cell(old: str, new: str) -> None:
    # 전기 칸에 기말 전용 코드가 남아 있어도 당기 칸의 잘못된 정보를 보완할 수 없다.
    prior = f'<TE ACODE="{DART_CLOSING}">6,850,340,611</TE>'
    flow = SHORT.replace(old, new, 1).replace("<TD>6,850,340,611</TD>", prior)
    comparison = inspect(paired_report(flow)).statement_comparison
    assert comparison is not None and comparison.reason == "closing_cash_unverified"
    assert comparison.cash_flow is None


@pytest.mark.parametrize("second_label", ["기말의 현금", "기말현금및현금성자산"])
def test_duplicate_closing_rows_are_not_comparable(second_label: str) -> None:
    row = SHORT[SHORT.index("<TR><TD>기말의 현금") : SHORT.rindex("</TR>") + 5]
    flow = SHORT.replace(row, row + row.replace("기말의 현금", second_label))
    comparison = inspect(paired_report(flow)).statement_comparison
    assert comparison is not None and comparison.reason == "closing_cash_unverified"
    assert comparison.cash_flow is None


@pytest.mark.parametrize("rendered", [False, True], ids=["native", "viewer"])
def test_short_label_cannot_supply_an_independent_cash_value(rendered: bool) -> None:
    comparison = inspect(paired_report()).statement_comparison
    assert comparison is not None
    balance = comparison.balance_sheet
    section = SHORT
    if rendered:
        section = SHORT[: SHORT.index("<TE ")] + "<TD>292,306,395</TD>" + SHORT.split("</TE>")[1]
    value = read_cash_flow_cash(
        balance.query, section, balance.basis, balance.evidence, NOW, rendered=rendered
    )
    assert isinstance(value, CashNeedsReview)
    assert value.reason == "extraction_failed"
