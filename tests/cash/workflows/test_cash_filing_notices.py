"""OpenDART titles in synthetic histories. No issuer's cash amount is under test."""

from dataclasses import replace
from datetime import date
from decimal import Decimal

import pytest

from dartness.cash.contract import CashValue
from dartness.cash.workflows.latest import LatestCashResult, query_latest_cash
from dartness.disclosures.types import Disclosure
from tests.cash.workflows.test_latest_cash import CORP, body, history_for, request, synthetic

# Original report_nm fields from the 2026-12-09 list captures. All other inputs are synthetic.
# 광명전기 20260323001136, run 48093033417, raw/api-00069-list.json
EXTENSION = "사업보고서제출기한연장신고서 (2025.12)"
# 현대사료 20261201900429, run 48117697010, raw/api-00353-list.json
MEETING = "[기재정정]주주총회소집결의              (임시주주총회-철회)"


def notice(title: str, index: int = 1) -> Disclosure:
    return replace(
        synthetic(True).disclosure,
        receipt=f"20261120{index:06d}",
        filed_on=date(2026, 11, 20),
        report_name=title,
    )


@pytest.mark.parametrize("latest_period_only", [False, True])
@pytest.mark.parametrize(
    "title",
    [
        EXTENSION,
        MEETING,
        "  [기재정정]사업보고서제출기한연장신고서   (2024.06)  ",
        "  [기재정정]주주총회소집결의 (임시주주총회-철회)  ",
    ],
)
def test_notice_stays_in_history_without_requiring_an_archive(
    title: str, latest_period_only: bool
) -> None:
    old, current = synthetic(False), synthetic(True)
    rows = (old.disclosure, current.disclosure, notice(title))
    result = query_latest_cash(
        request(None),
        CORP,
        "separate",
        Decimal(650),
        history_for(rows),
        (current,) if latest_period_only else (old, current),
        (body(current),),
        latest_period_only=latest_period_only,
    )
    assert result.reason is None and result.status == "document_match"
    assert result.report is not None and result.report.disclosure == current.disclosure
    assert isinstance(result.report.value, CashValue)
    assert result.report.value.as_of == date(2026, 9, 30)
    assert result.report.value.amount_krw == Decimal(700)
    assert result.history.replay(result.request.run.executed_at).items == rows


def test_notices_do_not_replace_the_requested_earlier_period() -> None:
    old, current = synthetic(False), synthetic(True)
    rows = (old.disclosure, current.disclosure, notice(EXTENSION), notice(MEETING, 2))
    result = query_latest_cash(
        request(),
        CORP,
        "separate",
        Decimal(650),
        history_for(rows),
        (old, current),
        (body(current),),
    )
    assert result.reason is None and result.status == "document_non_match"
    assert result.report is not None and result.report.disclosure == current.disclosure
    assert isinstance(result.report.value, CashValue)
    assert result.report.value.as_of == date(2025, 12, 31)
    assert result.report.value.amount_krw == Decimal(600)
    assert result.history.replay(result.request.run.executed_at).items == rows


def assert_review(result: LatestCashResult, reason: str) -> None:
    assert result.status == "needs_review" and result.reason == reason
    assert result.report is None
    payload = result.to_dict()
    assert payload["selected_receipt"] is None and payload["selected_report"] is None
    assert payload["latest_correction_verified"] is False


@pytest.mark.parametrize("latest_period_only", [False, True])
@pytest.mark.parametrize(
    ("title", "reason"),
    [
        ("철회신고서", "withdrawal_or_order_requires_review"),
        ("정정명령", "withdrawal_or_order_requires_review"),
        ("제출요구", "withdrawal_or_order_requires_review"),
        ("주주총회소집결의 (임시주주총회-철회)", "withdrawal_or_order_requires_review"),
        ("[기재정정]주주총회소집결의 (임시주주총 회-철회)", "withdrawal_or_order_requires_review"),
        (MEETING + " 및 분기보고서 철회", "withdrawal_or_order_requires_review"),
        ("[첨부정정]" + MEETING, "withdrawal_or_order_requires_review"),
        (EXTENSION + " 정정명령", "withdrawal_or_order_requires_review"),
        (EXTENSION + " 및 사업보고서", "unsupported_periodic_filing"),
        ("[첨부추가]" + EXTENSION, "unsupported_periodic_filing"),
        ("사업보고서제출기한연장신고서 (2025.13)", "unsupported_periodic_filing"),
        ("사업보고서제출기한연장신고서 (2025.00)", "unsupported_periodic_filing"),
        ("사업보고서제출기한연장신고서 (0000.12)", "unsupported_periodic_filing"),
        ("사업보고서제출기한연장신고서 (2025.1 2)", "unsupported_periodic_filing"),
        ("사업보고서제출기한연장신고서 (2025.1)", "unsupported_periodic_filing"),
        ("사업보고서제출기한연장신고서", "unsupported_periodic_filing"),
    ],
)
def test_a_notice_cannot_hide_an_ambiguous_filing(
    title: str, reason: str, latest_period_only: bool
) -> None:
    current = synthetic(True)
    rows = (current.disclosure, notice(EXTENSION), notice(MEETING, 2), notice(title, 3))
    result = query_latest_cash(
        request(None),
        CORP,
        "separate",
        Decimal(650),
        history_for(rows),
        (current,),
        (body(current),),
        latest_period_only=latest_period_only,
    )
    assert_review(result, reason)


@pytest.mark.parametrize("latest_period_only", [False, True])
@pytest.mark.parametrize(
    ("interim", "correction"),
    [(False, "[기재정정]사업보고서 (2025.12)"), (True, "[기재정정]분기보고서 (2026.09)")],
)
def test_financial_correction_still_requires_its_own_archive(
    interim: bool, correction: str, latest_period_only: bool
) -> None:
    original = synthetic(interim)
    rows = (original.disclosure, notice(EXTENSION), notice(MEETING, 2), notice(correction, 3))
    result = query_latest_cash(
        request(None),
        CORP,
        "separate",
        Decimal(650),
        history_for(rows),
        (original,),
        (body(original),),
        latest_period_only=latest_period_only,
    )
    assert_review(result, "periodic_source_set_incomplete_or_duplicate")


@pytest.mark.parametrize("latest_period_only", [False, True])
@pytest.mark.parametrize("remarks", ["철", "유철"])
def test_separate_notices_cannot_clear_a_withdrawn_periodic_report(
    latest_period_only: bool, remarks: str
) -> None:
    old, current = synthetic(False), synthetic(True)
    withdrawn = replace(current.disclosure, remarks=remarks)
    current = replace(current, disclosure=withdrawn)
    rows = (old.disclosure, withdrawn, notice(EXTENSION), notice(MEETING, 2))
    result = query_latest_cash(
        request(None),
        CORP,
        "separate",
        Decimal(650),
        history_for(rows),
        (current,) if latest_period_only else (old, current),
        (body(current),),
        latest_period_only=latest_period_only,
    )
    assert_review(result, "withdrawal_or_order_requires_review")
