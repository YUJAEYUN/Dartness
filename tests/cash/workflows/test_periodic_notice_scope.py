"""Check original OpenDART titles in synthetic cash histories, including retention."""

from datetime import date
from decimal import Decimal

import pytest

from dartness.cash.contract import CashValue
from tests.cash.workflows.test_cash_filing_notices import assert_review
from tests.cash.workflows.test_latest_cash import synthetic
from tests.cash.workflows.test_withdrawal_scope import screen

# Verbatim report_nm values from list.json on 2026-12-09, including display padding.
# LG디스플레이 20260429800268, SK 20260430800599, 본느 20260814903759.
OVERSEAS = "해외증권거래소등에신고한사업보고서등의국내신고"
DELAY = "기타경영사항(자율공시)              (2026년 반기보고서(반기검토보고서) 제출 지연)"


@pytest.mark.parametrize("latest_only", [False, True])
@pytest.mark.parametrize(
    "title",
    [
        pytest.param(OVERSEAS + " " * 14, id="20260429800268"),
        pytest.param(OVERSEAS + "(자회사의 주요경영사항)" + " " * 14, id="20260430800599"),
        pytest.param(DELAY, id="20260814903759"),
    ],
)
def test_notice_remains_in_history_without_becoming_a_report(title: str, latest_only: bool) -> None:
    # screen also verifies the entire replayed listing, including the notice.
    result = screen(title, latest_only=latest_only)
    assert result.status == "document_match" and result.reason is None
    assert result.report is not None and result.report.disclosure == synthetic(True).disclosure
    assert isinstance(result.report.value, CashValue)
    assert result.report.value.as_of == date(2026, 9, 30)
    assert result.report.value.amount_krw == Decimal(700)


@pytest.mark.parametrize(
    "title",
    [
        OVERSEAS + " 및 사업보고서 (2025.12)",
        OVERSEAS + "(자회사의 주요경영사항 및 분기보고서)",
        "[첨부추가]" + OVERSEAS,
        DELAY.replace("2026", "0000"),
        DELAY.replace("2026", "20 26"),
        DELAY.replace("제출 지연", "미제출"),
        DELAY + " 및 분기보고서",
        "[첨부추가]분기보고서 (2026.09)",
    ],
)
def test_notice_cannot_clear_an_uncertain_or_same_period_filing(title: str) -> None:
    assert_review(screen(OVERSEAS, title), "unsupported_periodic_filing")


def test_notices_cannot_clear_a_withdrawn_periodic_report() -> None:
    assert_review(screen(OVERSEAS, DELAY, remarks="유철"), "withdrawal_or_order_requires_review")
