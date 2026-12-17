"""Synthetic cross-company mixups and local retries must not publish misleading cash results."""

import sys
from dataclasses import replace
from decimal import Decimal
from pathlib import Path

import pytest

from dartness.cash.contract import CashValue
from dartness.cash.workflows.latest import LatestCashResult
from dartness.cash.workflows.survey import query_cash_survey
from dartness.cash_report import main
from tests.cash.test_cash_workbook import cli_args
from tests.cash.workflows.test_cash_financial_api import query as financial_query
from tests.cash.workflows.test_cash_survey import roster, run, source


@pytest.fixture(scope="module")
def matches() -> tuple[LatestCashResult, LatestCashResult]:
    universe = roster()
    first, second, _ = universe.companies
    survey = query_cash_survey(
        run(),
        universe,
        "standalone",
        Decimal("50000000000"),
        {
            first.corp_code: source(first, "60,000,000,000"),
            second.corp_code: source(second, "99,000,000,000"),
        },
        max_companies=3,
    )
    a, b, _ = survey.entries
    assert a.result is not None and b.result is not None
    assert a.status == b.status == "document_match"
    return a.result, b.result


def test_latest_result_rejects_a_different_companys_matching_report(
    matches: tuple[LatestCashResult, LatestCashResult],
) -> None:
    first, second = matches
    assert second.report is not None
    with pytest.raises(ValueError, match="latest_cash_report_mismatch"):
        first.with_report(second.report)


def test_latest_result_rejects_a_different_threshold_for_the_same_company(
    matches: tuple[LatestCashResult, LatestCashResult],
) -> None:
    first, _ = matches
    assert first.report is not None
    with pytest.raises(ValueError, match="latest_cash_report_mismatch"):
        replace(first, report=replace(first.report, minimum_krw=Decimal(0)))


def test_report_rejects_an_unrelated_receipt_even_when_amount_matches(
    matches: tuple[LatestCashResult, LatestCashResult],
) -> None:
    report = matches[0].report
    assert report is not None and isinstance(report.value, CashValue)
    evidence = replace(report.value.evidence, receipt_number="20261116999999")
    with pytest.raises(ValueError, match="cash_value_identity_mismatch"):
        replace(report, value=replace(report.value, evidence=evidence))


def test_matching_amount_cannot_replace_non_match_under_the_same_receipt(
    matches: tuple[LatestCashResult, LatestCashResult],
) -> None:
    high = matches[0].report
    universe = roster()
    company = universe.companies[0]
    survey = query_cash_survey(
        run(),
        universe,
        "standalone",
        Decimal("50000000000"),
        {company.corp_code: source(company, "6,000,000,000")},
        max_companies=3,
    )
    low = survey.entries[0].result
    assert low is not None and low.report is not None and high is not None
    assert low.status == "document_non_match" and high.status == "document_match"
    assert low.report.disclosure.receipt == high.disclosure.receipt
    assert low.report.document_sha256 != high.document_sha256
    with pytest.raises(ValueError, match="cash_value_identity_mismatch"):
        low.with_report(replace(low.report, value=high.value))


def test_api_value_must_be_from_the_recorded_response() -> None:
    api, _ = financial_query()
    value = api.report.value
    assert isinstance(value, CashValue)
    assert value.evidence.document_sha256 == api.response_sha256 != api.report.document_sha256
    evidence = replace(value.evidence, document_sha256="0" * 64)
    with pytest.raises(ValueError, match="cash_value_identity_mismatch"):
        replace(api.report, value=replace(value, evidence=evidence))
    with pytest.raises(ValueError, match="cash_value_identity_mismatch"):
        replace(api, response_sha256="0" * 64)


def test_latest_result_rejects_a_consistent_report_from_a_different_filing(
    matches: tuple[LatestCashResult, LatestCashResult],
) -> None:
    first, _ = matches
    report = first.report
    assert report is not None and isinstance(report.value, CashValue)
    filing = replace(report.disclosure, receipt="20261116999999")
    evidence = replace(
        report.value.evidence, receipt_number=filing.receipt, source_url=filing.source_url
    )
    other = replace(report, disclosure=filing, value=replace(report.value, evidence=evidence))
    with pytest.raises(ValueError, match="latest_cash_report_mismatch"):
        first.with_report(other)


@pytest.mark.parametrize("extension", [".xlsx", ".json"])
def test_archive_retry_refuses_either_existing_output_before_writing_anything(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, extension: str
) -> None:
    output = tmp_path / "result.json"
    monkeypatch.setattr(sys, "argv", cli_args(tmp_path, output))
    existing = output.with_suffix(extension)
    existing.write_bytes(b"previous run")
    with pytest.raises(SystemExit) as error:
        main()
    assert error.value.code == 2
    assert existing.read_bytes() == b"previous run"
    assert list(tmp_path.glob("result.*")) == [existing]
