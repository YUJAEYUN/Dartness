"""Second DART 2025 evaluation for issue #31: five companies not used in development.

Answers were read from the originals and committed before the extractor ran. The extractor
was not changed for these cases. Financial companies have no cash-and-cash-equivalents row
on the balance sheet, so the source-derived answer is needs_review, never another row.

All three source-derived values are regression cases. A previously readable row becoming
unreadable must fail, even when no incorrect amount is returned.
"""

import hashlib
import json
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from typing import NotRequired, TypedDict

import pytest

from dartness.amounts import AmountInput, NormalizedAmount, normalize_krw_amount
from dartness.cash.contract import (
    CashBasis,
    CashEvidence,
    CashNeedsReview,
    CashQuery,
    CashScope,
    CashValue,
)
from dartness.cash.extraction.table import extract_cash_table


class EvaluationCase(TypedDict):
    id: str
    case_status: str
    corp_code: str
    as_of: str
    scope: CashScope
    basis: CashBasis
    source_url: str
    document_sha256: str
    section_locator: str
    section_file: str
    section_sha256: str
    expected: dict[str, str]
    api_cross_check: dict[str, str]
    balance_sheet_row_not_cash: NotRequired[dict[str, str]]


FOLDER = Path(__file__).parent / "fixtures/cash/dart-2025-eval-2"
CASES: list[EvaluationCase] = json.loads((FOLDER / "cases.json").read_text())["cases"]
VALUE_CASES = [case for case in CASES if case["expected"]["outcome"] == "value"]
REVIEW_CASES = [case for case in CASES if case["expected"]["outcome"] == "needs_review"]
DEVELOPMENT_CASES = [case for case in CASES if case["case_status"] == "development_after_fix"]


def run(case: EvaluationCase) -> CashValue | CashNeedsReview:
    evidence = CashEvidence(
        case["source_url"], case["document_sha256"], case["section_locator"], "DART 원문 XML"
    )
    query = CashQuery(case["corp_code"], date.fromisoformat(case["as_of"]), case["scope"])
    html = (FOLDER / case["section_file"]).read_text()
    return extract_cash_table(
        query, html, case["basis"], evidence, datetime(2026, 11, 23, tzinfo=UTC)
    )


@pytest.mark.parametrize("case", CASES, ids=lambda case: case["id"])
def test_section_hash_and_period_match_record(case: EvaluationCase) -> None:
    data = (FOLDER / case["section_file"]).read_bytes()
    assert hashlib.sha256(data).hexdigest() == case["section_sha256"]
    assert "2025.12.31 현재" in data.decode()


@pytest.mark.parametrize("case", VALUE_CASES, ids=lambda case: case["id"])
def test_value_answer_matches_source_text_and_api(case: EvaluationCase) -> None:
    expected = case["expected"]
    html = (FOLDER / case["section_file"]).read_text()
    assert f">{expected['label']}<" in html and expected["raw_value"] in html
    assert f"(단위 : {expected['unit']})" in html
    normalized = normalize_krw_amount(AmountInput(expected["raw_value"], expected["unit"]))
    assert isinstance(normalized, NormalizedAmount)
    assert normalized.amount_krw == Decimal(expected["amount_krw"])
    assert Decimal(case["api_cross_check"]["thstrm_amount"]) == normalized.amount_krw


@pytest.mark.parametrize("case", REVIEW_CASES, ids=lambda case: case["id"])
def test_review_answer_has_no_cash_row_in_source(case: EvaluationCase) -> None:
    html = (FOLDER / case["section_file"]).read_text()
    other = case["balance_sheet_row_not_cash"]
    assert f"{other['label']}<" in html and other["raw_value"] in html
    assert "현금및현금성자산" not in html.replace(" ", "")


@pytest.mark.parametrize("case", CASES, ids=lambda case: case["id"])
def test_extractor_never_returns_a_wrong_amount(case: EvaluationCase) -> None:
    result = run(case)
    if isinstance(result, CashValue):
        assert case["expected"]["outcome"] == "value"
        assert result.amount_krw == Decimal(case["expected"]["amount_krw"])
    else:
        assert isinstance(result, CashNeedsReview) and not hasattr(result, "amount_krw")


@pytest.mark.parametrize("case", REVIEW_CASES, ids=lambda case: case["id"])
def test_cash_and_due_from_banks_is_not_used_as_cash(case: EvaluationCase) -> None:
    # CASH-002: an amount that could not be confirmed is never filled with another figure.
    result = run(case)
    assert isinstance(result, CashNeedsReview)
    assert result.reason == case["expected"]["reason"]


def test_case_status_is_recorded_for_every_case() -> None:
    assert {case["case_status"] for case in CASES} <= {"held_out", "development_after_fix"}
    assert [case["id"] for case in DEVELOPMENT_CASES] == ["023910-separate"]


@pytest.mark.parametrize("case", VALUE_CASES, ids=lambda case: case["id"])
def test_confirmed_values_stay_readable_from_the_original_text(case: EvaluationCase) -> None:
    result = run(case)
    assert isinstance(result, CashValue)
    assert result.basis == case["basis"]
    assert result.as_of == date.fromisoformat(case["as_of"])
    assert result.amount_krw == Decimal(case["expected"]["amount_krw"])
    assert result.raw_amount.raw_value == case["expected"]["raw_value"]
    assert result.raw_amount.unit == case["expected"]["unit"]
