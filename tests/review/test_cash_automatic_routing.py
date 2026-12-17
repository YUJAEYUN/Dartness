"""Synthetic annual filings and parent sessions. No live requests or new extraction gold."""

import json
import os
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from dartness import universe_cash_runner as runner
from dartness.cash.workflows.intake import IntakeExecution, execute_intake_cash
from tests.cash.test_cash_checkpoint import ThreeCompanies
from tests.cash.workflows.test_checkpoint_runner import configure
from tests.cash.workflows.test_intake_cash_execution import covered_fetch, prepared, settings
from tests.evaluation.test_assembly_statement_conflict import _with_closing_cash
from tests.review.test_native_cash_runner import ParentReview, ReviewSources

ENDPOINT = "fnlttSinglAcntAll.json"


def _filing(source: ThreeCompanies, number: int) -> dict[str, str]:
    return {
        "corp_code": f"{number:08}",
        "rcept_no": source.receipt(number),
        "bsns_year": str(source.today.year - 1),
        "reprt_code": "11011",
    }


def _bound(source: ThreeCompanies, filing: dict[str, str], companies: int = 1) -> IntakeExecution:
    return prepared(
        source,
        control=settings(
            max_companies=companies,
            max_api_requests=None,
            financial_api_filings=[filing],
        ),
    )


def _requests(source: ThreeCompanies) -> list[dict[str, str]]:
    return [params for endpoint, params in source.calls if endpoint == ENDPOINT]


def test_only_selected_readable_filing_uses_api_while_parent_reviews_failed_table(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = ReviewSources()
    folder = tmp_path / "mixed"
    configure(monkeypatch, source, folder)
    plan = json.loads(os.environ["UNIVERSE_CASH_CONFIG"])
    # Deliberately distinct synthetic year to detect guesses from title, receipt or period.
    year = str(source.today.year - 2)
    filings = [_filing(source, 1), dict(_filing(source, 2), bsns_year=year)]
    plan["execution"].update(max_companies=2, financial_api_filings=filings)
    monkeypatch.setenv("UNIVERSE_CASH_CONFIG", json.dumps(plan))
    parent = ParentReview(folder / "report.json", folder, source.today.year - 1)

    assert runner.main(review=parent) == 0
    assert _requests(source) == [
        {"corp_code": "00000002", "bsns_year": year, "reprt_code": "11011", "fs_div": "OFS"}
    ]
    report = json.loads(parent.report.read_bytes())
    assert report["api_requests"] == len(source.calls)
    first, second, _ = report["survey"]["companies"]
    assert first["status"] == "needs_review" and parent.calls == ["proposer", "reviewer"]
    (review,) = json.loads((folder / "cell-reviews.json").read_bytes())["companies"]
    assert review["corp_code"] == "00000001"
    assert review["query_result"]["selected_report"]["amount_krw"] == "700"
    query = second["query_result"]
    assert query["selected_receipt"] == source.receipt(2)
    assert query["financial_api"]["path"] == "financial_api"
    assert query["selected_report"]["amount_krw"] == "700"


@pytest.mark.parametrize(
    "change", [{"corp_code": "00000002"}, {"rcept_no": "20260318009999"}, {"reprt_code": "11014"}]
)
def test_unmatched_settings_keep_selected_document_without_call(change: dict[str, str]) -> None:
    source = ThreeCompanies()
    bound = _bound(source, _filing(source, 1) | change)
    result = execute_intake_cash(
        bound, fetch=covered_fetch(source), web=source.web, clock=lambda: datetime.now(UTC)
    )
    assert not _requests(source)
    selected = result.survey.entries[0].result
    assert selected is not None and selected.report is not None
    assert selected.report.disclosure.receipt == source.receipt(1)
    assert selected.report.to_dict()["amount_krw"] == "700"


def test_exact_binding_does_not_override_statement_conflict(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _with_closing_cash(monkeypatch, 599)
    source = ReviewSources()
    bound = _bound(source, _filing(source, 2), companies=2)
    result = execute_intake_cash(
        bound, fetch=covered_fetch(source), web=source.web, clock=lambda: datetime.now(UTC)
    )
    assert not _requests(source)
    held = result.survey.entries[1]
    assert held.status == "needs_review" and held.reason == "cash_statement_amount_mismatch"
    assert held.result and held.result.report and held.result.report.value is None


@pytest.mark.parametrize(
    "conflict,reason",
    [
        ("receipt", "financial_api_selected_source_mismatch"),
        ("amount", "api_document_amount_mismatch"),
    ],
)
def test_conflicting_response_cannot_certify_selected_amount(conflict: str, reason: str) -> None:
    source = ThreeCompanies()
    original = covered_fetch(source)

    def fetch(endpoint: str, params: dict[str, str]) -> bytes:
        payload = original(endpoint, params)
        if endpoint != ENDPOINT:
            return payload
        row = json.loads(payload)
        if conflict == "receipt":
            row["list"][0]["rcept_no"] = source.receipt(2)
        else:
            row["list"][0]["thstrm_amount"] = "699"
        return json.dumps(row).encode()

    result = execute_intake_cash(
        _bound(source, _filing(source, 1)),
        fetch=fetch,
        web=source.web,
        clock=lambda: datetime.now(UTC),
    )
    assert len(_requests(source)) == 1
    held = result.survey.entries[0]
    assert held.status == "needs_review" and held.reason == reason
    assert held.result and held.result.report and held.result.report.value is None
    assert held.result.report.disclosure.receipt == source.receipt(1)
    if conflict == "receipt":
        assert held.result.to_dict()["latest_correction_verified"] is False


def test_provider_stop_at_second_company_also_stops_unbound_third_company() -> None:
    source = ThreeCompanies()
    original = covered_fetch(source)

    def fetch(endpoint: str, params: dict[str, str]) -> bytes:
        payload = original(endpoint, params)
        return b'{"status":"020"}' if endpoint == ENDPOINT else payload

    result = execute_intake_cash(
        _bound(source, _filing(source, 2), companies=3),
        fetch=fetch,
        web=source.web,
        clock=lambda: datetime.now(UTC),
    )
    assert [p["corp_code"] for p in _requests(source)] == ["00000002"]
    assert result.stop_reason == "rate_limit"
    first, second, third = result.survey.entries
    assert first.status == "document_match"
    assert second.status == third.status == "not_processed"
    assert second.reason == third.reason == "provider_stopped"


def test_api_crossing_korean_midnight_cannot_complete() -> None:
    source = ThreeCompanies()
    now = datetime.now(UTC)
    with pytest.raises(ValueError, match="intake_execution_day_changed"):
        execute_intake_cash(
            _bound(source, _filing(source, 1)),
            fetch=covered_fetch(source),
            web=source.web,
            clock=lambda: now + timedelta(days=len(_requests(source))),
        )
    assert len(_requests(source)) == 1


VALID = {
    "corp_code": "00000001",
    "rcept_no": "20260318001192",
    "bsns_year": "2025",
    "reprt_code": "11011",
}


@pytest.mark.parametrize(
    "filings,extra",
    [
        ([VALID, VALID], {}),
        ([VALID, dict(VALID, bsns_year="2024")], {}),
        ([VALID], {"financial_api_business_year": "2025"}),
        ([dict(VALID, report_code="11011")], {}),
        ([dict(VALID, bsns_year=2025)], {}),
        ([dict(VALID, reprt_code="11015")], {}),
        ([dict(VALID, corp_code="1")], {}),
        ([dict(VALID, rcept_no="20260318")], {}),
        (VALID, {}),
    ],
)
def test_ambiguous_or_malformed_settings_fail_before_collection(
    filings: object, extra: dict[str, str]
) -> None:
    source = ThreeCompanies()
    prepared(source, control=settings(financial_api_filings=[VALID]))
    with pytest.raises(ValueError):
        prepared(source, control=settings(financial_api_filings=filings, **extra))
