"""API integration after source selection; stored real development data and synthetic guards."""

import json
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pytest
from test_cash_financial_api import RAW, cash_row
from test_cash_report import ARCHIVE, D
from test_latest_cash import body, history_for, request, synthetic
from test_universe_cash import Sources
from test_universe_cash_runner import config

from dartness.cash.contract import FinancialApiConfig
from dartness.cash.extraction.candidates import StoredCashReport
from dartness.cash.workflows.latest import query_latest_cash
from dartness.cash.workflows.universe import collect_universe_cash
from dartness.disclosures.responses import CollectionError
from dartness.universe_cash_runner import parse_plan


def stored() -> StoredCashReport:
    return StoredCashReport(replace(D, report_name="사업보고서 (2025.12)"), ARCHIVE)


def test_selected_real_report_calls_api_once_and_keeps_gold() -> None:
    source = stored()
    calls: list[tuple[str, dict[str, str]]] = []

    def fetch(endpoint: str, params: dict[str, str]) -> bytes:
        calls.append((endpoint, dict(params)))
        return RAW

    result = query_latest_cash(
        request(),
        D.corp_code,
        "standalone",
        Decimal("40000000000"),
        history_for((source.disclosure,), corp_code=D.corp_code),
        (source,),
        (body(source),),
        financial_api=FinancialApiConfig("2025", fetch),
    )
    assert result.status == "document_match" and result.financial_api is not None
    assert result.report is not None and result.report.value is not None
    assert result.report.to_dict()["amount_krw"] == "43972786132"
    assert len(calls) == 1 and calls[0][1]["fs_div"] == "OFS"
    assert result.to_dict()["latest_correction_verified"] is True
    audit = result.financial_api.to_dict()["financial_api"]
    assert isinstance(audit, dict) and audit["path"] == "financial_api"


def test_selection_failure_spends_no_api_requests() -> None:
    def forbidden(endpoint: str, params: dict[str, str]) -> bytes:
        pytest.fail("unverified source must not call API")

    source = stored()
    result = query_latest_cash(
        request(),
        D.corp_code,
        "standalone",
        Decimal(0),
        history_for((source.disclosure,), corp_code=D.corp_code),
        (),
        (),
        financial_api=FinancialApiConfig("2025", forbidden),
    )
    assert result.report is None and result.status == "needs_review"
    audit = result.to_dict()["financial_api"]
    assert isinstance(audit, dict) and audit["path"] == "not_requested"


def test_operational_api_errors_escape_latest_selection() -> None:
    source = stored()

    def failed(endpoint: str, params: dict[str, str]) -> bytes:
        raise CollectionError("rate_limit")

    with pytest.raises(CollectionError, match="rate_limit"):
        query_latest_cash(
            request(),
            D.corp_code,
            "standalone",
            Decimal(0),
            history_for((source.disclosure,), corp_code=D.corp_code),
            (source,),
            (body(source),),
            financial_api=FinancialApiConfig("2025", failed),
        )


def test_api_conflict_keeps_selected_receipt_and_is_not_a_lead(tmp_path: Path) -> None:
    source = stored()
    data = json.loads(RAW)
    cash_row(data)["thstrm_amount"] = "1"

    def fetch(endpoint: str, params: dict[str, str]) -> bytes:
        return json.dumps(data).encode()

    result = query_latest_cash(
        request(),
        D.corp_code,
        "standalone",
        Decimal(0),
        history_for((source.disclosure,), corp_code=D.corp_code),
        (source,),
        (body(source),),
        financial_api=FinancialApiConfig("2025", fetch),
    )
    assert result.report is not None and result.report.value is None
    assert result.status == "needs_review" and result.reason == "api_document_amount_mismatch"
    assert result.to_dict()["selected_receipt"] == D.receipt


def test_comparative_date_uses_document_without_requesting_current_amount() -> None:
    source = stored()

    def forbidden(endpoint: str, params: dict[str, str]) -> bytes:
        pytest.fail("comparative date must not request a current API value")

    result = query_latest_cash(
        request(date(2024, 12, 31)),
        D.corp_code,
        "standalone",
        Decimal(0),
        history_for((source.disclosure,), corp_code=D.corp_code),
        (source,),
        (body(source),),
        financial_api=FinancialApiConfig("2025", forbidden),
    )
    assert result.report is not None and result.financial_api is not None
    assert result.financial_api.fallback_reason == "api_native_period_mismatch"
    assert result.report.query.as_of == date(2024, 12, 31)


class ApiSources(Sources):
    def fetch(self, endpoint: str, params: dict[str, str]) -> bytes:
        if endpoint != "fnlttSinglAcntAll.json":
            return super().fetch(endpoint, params)
        self.calls.append((endpoint, dict(params)))
        receipt = self.rows["list"][0]["rcept_no"]
        return json.dumps(
            {
                "status": "000",
                "list": [
                    {
                        "corp_code": "00000001",
                        "rcept_no": receipt,
                        "bsns_year": params["bsns_year"],
                        "reprt_code": params["reprt_code"],
                        "sj_div": "BS",
                        "account_id": "ifrs-full_CashAndCashEquivalents",
                        "account_nm": "현금및현금성자산",
                        "currency": "KRW",
                        "thstrm_amount": "700",
                    }
                ],
            }
        ).encode()


def test_universe_adds_one_request_to_same_budget_without_double_call() -> None:
    source = ApiSources()
    result = collect_universe_cash(
        replace(source.plan(), financial_api_business_year="2025"),
        fetch=source.fetch,
        web=source.web,
    )
    assert result.api_requests == 7
    assert len([e for e, p in source.calls if e == "fnlttSinglAcntAll.json"]) == 1
    entry = result.survey.entries[0]
    assert entry.result is not None and entry.result.financial_api is not None
    assert entry.status == "document_match"
    assert result.survey.counts["not_processed"] == 2


def test_universe_budget_exhaustion_stops_before_extra_request() -> None:
    source = ApiSources()
    with pytest.raises(CollectionError, match="budget"):
        collect_universe_cash(
            replace(source.plan(), max_api_requests=6, financial_api_business_year="2025"),
            fetch=source.fetch,
            web=source.web,
        )
    assert not any(e == "fnlttSinglAcntAll.json" for e, p in source.calls)


def test_universe_api_crossing_day_does_not_return_completed_result(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    source = ApiSources()
    base = datetime.combine(source.today, datetime.min.time(), UTC)
    changed = False

    import dartness.cash.workflows.universe as module
    from dartness.disclosures.client import Fetch
    from dartness.disclosures.collection import collect_history as original
    from dartness.disclosures.listing import ListRequest

    def captured_history(
        fetch: Fetch, request: ListRequest, *, max_requests: int = 10
    ) -> tuple[dict[str, object], dict[str, bytes]]:
        manifest, files = original(fetch, request, max_requests=max_requests)
        manifest.update(started_at=base.isoformat(), collected_at=base.isoformat())
        return manifest, files

    monkeypatch.setattr(module, "collect_history", captured_history)

    def fetch(endpoint: str, params: dict[str, str]) -> bytes:
        nonlocal changed
        payload = source.fetch(endpoint, params)
        if endpoint == "fnlttSinglAcntAll.json":
            changed = True
        return payload

    with pytest.raises(CollectionError, match="execution_day_changed"):
        collect_universe_cash(
            replace(source.plan(), financial_api_business_year="2025"),
            fetch=fetch,
            web=source.web,
            clock=lambda: base + timedelta(days=int(changed)),
        )


def test_runner_year_is_optional_explicit_and_validated() -> None:
    raw = config()
    raw["financial_api_business_year"] = "2025"
    assert parse_plan(json.dumps(raw), "2026-03-18").financial_api_business_year == "2025"
    raw["financial_api_business_year"] = True
    with pytest.raises(ValueError):
        parse_plan(json.dumps(raw), "2026-03-18")


def test_newer_comparative_source_is_not_replaced_by_current_api_or_old_annual() -> None:
    a, b = synthetic(False), synthetic(True)

    def forbidden(endpoint: str, params: dict[str, str]) -> bytes:
        pytest.fail("a comparative column must use its source, not the API current column")

    result = query_latest_cash(
        request(),
        a.disclosure.corp_code,
        "separate",
        Decimal(640),
        history_for((a.disclosure, b.disclosure)),
        (a, b),
        (body(b),),
        financial_api=FinancialApiConfig("2026", forbidden),
    )
    assert result.report is not None and result.financial_api is not None
    assert result.report.disclosure.receipt == b.disclosure.receipt
    assert result.report.to_dict()["amount_krw"] == "600"
    assert result.status == "document_non_match"
    assert result.financial_api.fallback_reason == "api_native_period_mismatch"


def test_latest_quarter_is_bound_to_api_third_quarter_code_once() -> None:
    a, b = synthetic(False), synthetic(True)
    calls: list[dict[str, str]] = []

    def fetch(endpoint: str, params: dict[str, str]) -> bytes:
        calls.append(dict(params))
        return json.dumps(
            {
                "status": "000",
                "list": [
                    {
                        "corp_code": b.disclosure.corp_code,
                        "rcept_no": b.disclosure.receipt,
                        "bsns_year": "2026",
                        "reprt_code": "11014",
                        "sj_div": "BS",
                        "account_id": "ifrs-full_CashAndCashEquivalents",
                        "account_nm": "현금및현금성자산",
                        "currency": "KRW",
                        "thstrm_amount": "700",
                    }
                ],
            }
        ).encode()

    result = query_latest_cash(
        request(None),
        b.disclosure.corp_code,
        "separate",
        Decimal(640),
        history_for((a.disclosure, b.disclosure)),
        (a, b),
        (body(b),),
        financial_api=FinancialApiConfig("2026", fetch),
    )
    assert len(calls) == 1 and calls[0]["reprt_code"] == "11014"
    assert result.financial_api is not None and result.financial_api.fallback_reason is None
    assert result.report is not None and result.report.query.as_of == date(2026, 9, 30)
    assert result.report.to_dict()["amount_krw"] == "700"


def test_api_different_receipt_cannot_certify_latest_source() -> None:
    source = stored()
    data = json.loads(RAW)
    for row in data["list"]:
        row["rcept_no"] = "20261120000001"

    def fetch(endpoint: str, params: dict[str, str]) -> bytes:
        return json.dumps(data).encode()

    result = query_latest_cash(
        request(),
        D.corp_code,
        "standalone",
        Decimal(0),
        history_for((source.disclosure,), corp_code=D.corp_code),
        (source,),
        (body(source),),
        financial_api=FinancialApiConfig("2025", fetch),
    )
    assert result.status == "needs_review"
    assert result.reason == "financial_api_selected_source_mismatch"
    assert result.report is not None and result.report.value is None
    assert result.to_dict()["latest_correction_verified"] is False


def test_batch_api_audit_and_workbook_keep_only_verified_leads(tmp_path: Path) -> None:
    from openpyxl import load_workbook

    from dartness.cash.workflows.survey import write_cash_survey_workbook

    source = ApiSources()
    result = collect_universe_cash(
        replace(source.plan(), financial_api_business_year="2025"),
        fetch=source.fetch,
        web=source.web,
    )
    output = tmp_path / "leads.xlsx"
    write_cash_survey_workbook(result.survey, output)
    workbook = load_workbook(output)
    assert workbook.active is not None
    assert workbook.active.max_column == 3
    assert workbook.active.max_row == 3
    entry = result.survey.entries[0]
    assert entry.result is not None and entry.result.financial_api is not None
    assert entry.result.report == entry.result.financial_api.report
    audit = entry.result.to_dict()["financial_api"]
    assert isinstance(audit, dict) and audit["responses_received"] == 1


def test_bundle_cli_opt_in_calls_api_once_and_writes_matching_json_workbook(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from openpyxl import load_workbook
    from test_collection_bundle import bundle
    from test_latest_cash import NOW

    from dartness import cash_bundle_runner

    history, sources, main, selected = bundle(tmp_path)
    calls: list[dict[str, str]] = []

    def fetch(endpoint: str, params: dict[str, str], key: str) -> bytes:
        assert endpoint == "fnlttSinglAcntAll.json"
        calls.append(dict(params))
        return json.dumps(
            {
                "status": "000",
                "list": [
                    {
                        "corp_code": selected.disclosure.corp_code,
                        "rcept_no": selected.disclosure.receipt,
                        "bsns_year": "2026",
                        "reprt_code": "11014",
                        "sj_div": "BS",
                        "account_id": "ifrs-full_CashAndCashEquivalents",
                        "account_nm": "현금및현금성자산",
                        "currency": "KRW",
                        "thstrm_amount": "700",
                    }
                ],
            }
        ).encode()

    monkeypatch.setattr(cash_bundle_runner, "fetch_bytes", fetch)
    monkeypatch.setenv("DART_API_KEY", "x" * 40)
    output = tmp_path / "result.json"
    monkeypatch.setattr(
        "sys.argv",
        [
            "cash_bundle_runner",
            "--history-dir",
            str(history),
            "--source-dir",
            str(sources),
            "--corp-code",
            selected.disclosure.corp_code,
            "--mode",
            "latest",
            "--max-age-months",
            "12",
            "--basis",
            "separate",
            "--minimum-krw",
            "640",
            "--checked-at",
            NOW.isoformat(),
            "--body",
            selected.disclosure.receipt,
            str(main),
            NOW.isoformat(),
            "--output",
            str(output),
            "--financial-api-business-year",
            "2026",
        ],
    )
    assert cash_bundle_runner.main() == 0
    data = json.loads(output.read_text())
    assert len(calls) == 1 and calls[0]["reprt_code"] == "11014"
    assert data["status"] == "document_match" and data["selected_report"]["amount_krw"] == "700"
    assert data["financial_api"]["path"] == "financial_api"
    assert "x" * 40 not in output.read_text()
    workbook = load_workbook(output.with_suffix(".xlsx"))
    assert workbook.active is not None and workbook.active.max_column == 3


def test_batch_api_conflict_is_held_in_json_and_excluded_from_workbook(tmp_path: Path) -> None:
    from openpyxl import load_workbook

    from dartness.cash.workflows.survey import write_cash_survey_workbook

    source = ApiSources()

    def conflicting(endpoint: str, params: dict[str, str]) -> bytes:
        payload = source.fetch(endpoint, params)
        if endpoint == "fnlttSinglAcntAll.json":
            data = json.loads(payload)
            data["list"][0]["thstrm_amount"] = "1"
            return json.dumps(data).encode()
        return payload

    result = collect_universe_cash(
        replace(source.plan(), financial_api_business_year="2025"),
        fetch=conflicting,
        web=source.web,
    )
    entry = result.survey.entries[0]
    assert entry.status == "needs_review" and result.survey.counts["document_match"] == 0
    assert entry.result is not None and entry.result.financial_api is not None
    assert entry.result.report is not None and entry.result.report.value is None
    assert entry.result.report == entry.result.financial_api.report
    audit = entry.result.to_dict()["financial_api"]
    assert isinstance(audit, dict) and audit["path"] == "needs_review"
    output = tmp_path / "held.xlsx"
    write_cash_survey_workbook(result.survey, output)
    workbook = load_workbook(output)
    assert workbook.active is not None
    assert all(
        cell.value != entry.company.name
        for row in workbook.active.iter_rows(min_row=3)
        for cell in row
    )


def test_runner_api_response_is_preserved_with_hash_without_credentials(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import hashlib

    from dartness import universe_cash_runner as runner

    source = ApiSources()
    target = tmp_path / "run"
    raw = config()
    raw["financial_api_business_year"] = "2025"
    monkeypatch.setattr(runner, "fetch_bytes", lambda e, p, key: source.fetch(e, p))
    monkeypatch.setattr(runner, "fetch_dart_viewer", source.web)
    monkeypatch.setenv("DART_API_KEY", "A" * 40)
    monkeypatch.setenv("OUTPUT_DIR", str(target))
    monkeypatch.setenv("UNIVERSE_CASH_CONFIG", json.dumps(raw))
    monkeypatch.setenv("HISTORY_START", source.today.replace(day=1).isoformat())
    assert runner.main() == 0
    progress = json.loads((target / "progress.json").read_text())
    records = [r for r in progress["requests"] if r.get("endpoint") == "fnlttSinglAcntAll.json"]
    assert len(records) == 1
    record = records[0]
    payload = (target / record["file"]).read_bytes()
    assert hashlib.sha256(payload).hexdigest() == record["sha256"]
    assert b"A" * 40 not in payload
    report = json.loads((target / "report.json").read_text())
    assert report["api_requests"] == 7
    assert report["survey"]["all_values_verified"] is False
