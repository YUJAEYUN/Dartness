"""Offline workflow contracts using three synthetic 700 KRW annual statements."""

import json
from dataclasses import replace
from pathlib import Path

from openpyxl import load_workbook

from dartness.cash.workflows.survey import write_cash_survey_workbook
from dartness.cash.workflows.universe import collect_universe_cash
from dartness.disclosures.responses import CollectionError
from tests.cash.test_cash_checkpoint import ThreeCompanies


def test_final_api_pass_distinguishes_missing_data_from_another_receipt(tmp_path: Path) -> None:
    source = ThreeCompanies()
    base = source.plan()
    plan = replace(
        base,
        request=replace(base.request, include_review=True),
        max_companies=2,
        financial_api_business_year=str(source.today.year - 1),
    )

    def fetch(endpoint: str, params: dict[str, str]) -> bytes:
        payload = source.fetch(endpoint, params)
        if endpoint == "company.json":
            return json.dumps({**json.loads(payload), "corp_name": params["corp_code"]}).encode()
        if endpoint != "fnlttSinglAcntAll.json":
            return payload
        assert len(source.web_calls) == 2  # Both bodies must precede even the first API check.
        if params["corp_code"] == "00000001":
            return b'{"status":"013"}'
        response = json.loads(payload)
        response["list"][0]["rcept_no"] = source.receipt(1)
        return json.dumps(response).encode()

    result = collect_universe_cash(plan, fetch=fetch, web=source.web)
    assert result.api_requests == len(source.calls) == 10
    assert [p["corp_code"] for e, p in source.calls if e == "fnlttSinglAcntAll.json"] == [
        "00000001",
        "00000002",
    ]
    first, second, third = json.loads(json.dumps(result.survey.to_dict()))["companies"]
    assert first["query_result"]["financial_api"]["fallback_reason"] == "api_no_data"
    assert first["query_result"]["selected_report"]["amount_krw"] == "700"
    assert second["reason"] == "financial_api_selected_source_mismatch"
    assert second["query_result"]["selected_receipt"] == source.receipt(2)
    assert second["query_result"]["selected_report"]["amount_krw"] is None
    assert third["reason"] == "company_limit_reached"

    output = tmp_path / "matches.xlsx"
    write_cash_survey_workbook(result.survey, output)
    book = load_workbook(output)
    try:
        matches = book["현금 조건 조회"]
        assert matches.max_row == 3 and matches["A3"].value == "00000001"
        review = book["확인 내역"]
        assert list(review.iter_rows(min_row=3, max_col=2, values_only=True)) == [
            ("00000002", "확인 필요"),
            ("00000003", "미처리"),
        ]
    finally:
        book.close()


def test_transport_stop_keeps_prior_conflict_and_never_retries_or_falls_back() -> None:
    source = ThreeCompanies()
    plan = replace(
        source.plan(), max_companies=3, financial_api_business_year=str(source.today.year - 1)
    )
    attempted: list[str] = []

    def fetch(endpoint: str, params: dict[str, str]) -> bytes:
        if endpoint != "fnlttSinglAcntAll.json":
            return source.fetch(endpoint, params)
        attempted.append(params["corp_code"])
        if params["corp_code"] == "00000002":
            raise CollectionError("network_error")
        response = json.loads(source.fetch(endpoint, params))
        response["list"][0]["thstrm_amount"] = "701"
        return json.dumps(response).encode()

    result = collect_universe_cash(plan, fetch=fetch, web=source.web)
    assert attempted == ["00000001", "00000002"]
    assert result.api_requests == 12 and result.stop_reason == "network_error"
    held, interrupted, remaining = result.survey.entries
    assert held.status == "needs_review" and held.reason == "api_document_amount_mismatch"
    assert held.result is not None and held.result.financial_api is not None
    assert held.result.financial_api.difference_krw == "1"
    assert interrupted.skipped == remaining.skipped == "provider_stopped"
