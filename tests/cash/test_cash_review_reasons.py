"""Cash screening reasons stay stable when the displayed diagnostic text changes."""

import json
from dataclasses import replace
from decimal import Decimal

import pytest

from dartness.cash.workflows.survey import CashSourceFailure, cash_review_row, query_cash_survey
from scripts.cash_review_output import RUN_SCOPE, render_cash_review
from tests.cash.workflows.test_cash_survey import roster, run, source
from tests.cash.workflows.test_latest_cash_guards import archive_with


def projected_reason(survey: dict[str, object]) -> str:
    report = {"run_scope": RUN_SCOPE, "survey": survey}
    payload = render_cash_review(
        report, json.dumps(report).encode(), b"workbook", binding="matching_rows"
    )
    return str(json.loads(payload)["survey"]["companies"][0]["review_reason"])


@pytest.mark.parametrize(
    ("reason", "message"),
    [
        ("no_data", "DART에서 요청한 자료를 찾지 못했습니다."),
        ("missing_file", "DART에서 공시 원문 파일을 찾지 못했습니다."),
    ],
)
def test_provider_absence_remains_specific_in_review(reason: str, message: str) -> None:
    universe = roster()
    result = query_cash_survey(
        run(latest=True),
        universe,
        "standalone",
        Decimal(500),
        {universe.companies[0].corp_code: CashSourceFailure(reason)},
        max_companies=1,
    )
    entry = result.entries[0]
    assert cash_review_row(entry.company.name, entry.status, entry.reason)[2] == message
    assert projected_reason(result.to_dict()) == reason


@pytest.mark.parametrize(
    ("before", "after", "reason"),
    [
        ("현금및현금성자산", "다른계정", "cash_account_unresolved"),
        ("<TD>700</TD>", "<TD>-</TD>", "cash_amount_unit_unresolved"),
        ("<TH>제9기말</TH>", "<TH>제8기말</TH>", "cash_column_unresolved"),
    ],
)
def test_source_failure_keeps_its_category_when_diagnostic_changes(
    before: str, after: str, reason: str
) -> None:
    universe = roster()
    company = universe.companies[0]
    original = source(company)
    changed = archive_with(original.reports[0], before.encode(), after.encode())
    result = query_cash_survey(
        run(latest=True),
        universe,
        "standalone",
        Decimal(500),
        {company.corp_code: replace(original, reports=(changed,))},
        max_companies=1,
    )
    row = result.entries[0].to_dict()
    assert row["status"] == "needs_review"
    assert row["review_reason"] == reason
    survey = result.to_dict()
    survey["companies"] = [row, *(entry.to_dict() for entry in result.entries[1:])]
    row["reason"] = "원문을 확인해 주세요."
    assert projected_reason(survey) == reason


@pytest.mark.parametrize(
    ("detail", "expected"),
    [
        ("현금 행이 없거나 중복됩니다", "cash_account_unresolved"),
        ("현금 금액이나 적용 단위를 해석할 수 없습니다", "cash_amount_unit_unresolved"),
    ],
)
def test_old_reports_keep_their_original_categories(detail: str, expected: str) -> None:
    legacy = f"source_incomplete:cash_column_unavailable:2026-09-30:extraction_failed:{detail}"
    survey = {
        "run_scope": "provided_universe_and_captured_reports",
        "query_type": "cash",
        "target_count": 1,
        "companies": [
            {
                "corp_code": "00000001",
                "current_name": "예시",
                "status": "needs_review",
                "reason": legacy,
            }
        ],
        "counts": {
            "document_match": 0,
            "document_non_match": 0,
            "needs_review": 1,
            "not_processed": 0,
        },
    }
    assert projected_reason(survey) == expected
