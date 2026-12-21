"""Separate transaction notices must not mask a withdrawn periodic filing."""

from dataclasses import replace
from datetime import date
from decimal import Decimal

import pytest

from dartness.cash.contract import CashValue
from dartness.cash.workflows.latest import LatestCashResult, query_latest_cash
from tests.cash.workflows.test_cash_filing_notices import assert_review, notice
from tests.cash.workflows.test_latest_cash import CORP, body, history_for, request, synthetic

# OpenDART list.json, 2026-12-09. Parameter IDs identify the original report_nm.
# All histories and amounts are synthetic. Only the positive titles are verbatim.
INCREASE = "기타주요경영사항              (유상증자 결정 철회)"


def screen(*titles: str, remarks: str = "", latest_only: bool = True) -> LatestCashResult:
    source = synthetic(True)
    current = replace(source, disclosure=replace(source.disclosure, remarks=remarks))
    rows = (current.disclosure, *(notice(t, i) for i, t in enumerate(titles, 1)))
    result = query_latest_cash(
        request(None),
        CORP,
        "separate",
        Decimal(650),
        history_for(rows),
        (current,),
        (body(current),),
        latest_period_only=latest_only,
    )
    assert result.history.replay(result.request.run.executed_at).items == rows
    return result


@pytest.mark.parametrize("latest_only", [False, True])
@pytest.mark.parametrize(
    "title",
    [
        pytest.param(INCREASE, id="20251210900398"),
        pytest.param(
            "기타주요경영사항              (회사합병 결정 및 임시주주총회 소집결의 철회)",
            id="20260826900701",
        ),
        pytest.param(
            "기타주요경영사항              (유상증자 및 제5,6회차 전환사채권 발행 결정 철회)",
            id="20260130901291",
        ),
        pytest.param("[기재정정]신규시설투자등(자율공시)              (철회)", id="20260917900322"),
        pytest.param("주권매매거래정지해제              (합병결정 철회)", id="20261203900687"),
        pytest.param("[정정제출요구][기재정정]증권신고서(지분증권)", id="20260915000431"),
        pytest.param("[정정명령부과][첨부정정]주요사항보고서(회사합병결정)", id="20260410002749"),
        pytest.param(
            "정정신고서제출요구( 2026.06.25. 제출 증권신고서(합병) )", id="20260706100006"
        ),
        pytest.param(
            "정정명령부과( 2026.01.16. 제출 주요사항보고서(자기주식 처분 결정) )",
            id="20260119100019",
        ),
    ],
)
def test_only_the_periodic_report_needs_a_cash_source(title: str, latest_only: bool) -> None:
    result = screen(title, latest_only=latest_only)
    assert result.status == "document_match" and result.reason is None
    assert result.report is not None and result.report.disclosure == synthetic(True).disclosure
    assert isinstance(result.report.value, CashValue)
    assert result.report.value.as_of == date(2026, 9, 30)
    assert result.report.value.amount_krw == Decimal(700)


@pytest.mark.parametrize(
    "other",
    [
        "철회신고서",
        "철회신고서(법인명)",
        "기타주요경영사항 (철회)",
        "기타주요경영사항 (기타 계약 철회)",
        "기타주요경영사항 (제3자배정 유상증자결정(주주배정증자)-철회)",
        "기타주요경영사항 (유상증자 및 분기 보고서 철회)",
        INCREASE + " 및 사업보고서 정정명령",
        "[첨부추가][기재정정]신규시설투자등 (철회)",
        "[정정제출요구]증권신고서(미상)",
        "[정정명령부과]증권신고서(합병)",
        "[정정제출요구]주요사항보고서(회사합병결정)",
        "정정신고서제출요구( 2026.02.29. 제출 증권신고서(합병) )",
        "정정명령부과( 2026.01.1 6. 제출 주요사항보고서(회사합병 결정) )",
    ],
)
def test_a_separate_transaction_does_not_clear_an_uncertain_notice(other: str) -> None:
    assert_review(screen(INCREASE, other), "withdrawal_or_order_requires_review")


def test_a_separate_transaction_does_not_clear_the_periodic_withdrawal_mark() -> None:
    assert_review(screen(INCREASE, remarks="유철"), "withdrawal_or_order_requires_review")
