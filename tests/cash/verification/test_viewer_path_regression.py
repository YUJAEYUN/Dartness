"""Check the hold policy with stored development filings and modified viewer responses."""

import json
import sys
from dataclasses import replace
from decimal import Decimal
from pathlib import Path

import pytest
from openpyxl import load_workbook

from dartness.cash.contract import FinancialApiConfig
from dartness.cash.extraction.candidates import StoredCashReport
from dartness.cash.workbook import write_cash_report_workbook
from dartness.cash.workflows.latest import BodyObservation, query_latest_cash
from dartness.cash.workflows.survey import attach_cash_table
from dartness.cash_report import main
from tests.cash.test_cash_workbook import cli_args
from tests.cash.workflows.test_cash_financial_api import RAW
from tests.cash.workflows.test_cash_report import ARCHIVE, D
from tests.cash.workflows.test_latest_cash import body, history_for, request


@pytest.mark.parametrize("route", ["specified", "survey"])
@pytest.mark.parametrize("mode", ["document", "api", "fallback"])
@pytest.mark.parametrize("minimum", ["40000000000", "50000000000"])
@pytest.mark.parametrize("viewer", ["valid", "unsupported", "lower", "higher"])
def test_viewer_paths_preserve_amount_conflict_and_link_behavior(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    route: str,
    mode: str,
    minimum: str,
    viewer: str,
) -> None:
    output = tmp_path / "result.json"
    args = cli_args(tmp_path, output)
    section = (tmp_path / "balance.html").read_bytes()
    if viewer == "unsupported":
        section = b"<html>no balance sheet</html>"
    elif viewer in ("lower", "higher"):
        replacement = b"1" if viewer == "lower" else b"99,999,999,999"
        assert b"43,972,786,132" in section
        section = section.replace(b"43,972,786,132", replacement)
    (tmp_path / "balance.html").write_bytes(section)
    payload = b'{"status":"013"}' if mode == "fallback" else RAW

    def forbidden(*args: object) -> bytes:
        pytest.fail("stored regression must not make network requests")

    monkeypatch.setattr("dartness.cash_report.fetch_bytes", forbidden)
    monkeypatch.setattr("dartness.cash_report.fetch_dart_viewer", forbidden)
    if route == "specified":
        args[args.index("--minimum-krw") + 1] = minimum
        if mode != "document":
            api_path = tmp_path / "api.json"
            api_path.write_bytes(payload)
            args += ["--financial-api-json", str(api_path), "--business-year", "2025"]
        monkeypatch.setattr(sys, "argv", args)
        exit_code = main()
        record = json.loads(output.read_text())
    else:
        source = StoredCashReport(replace(D, report_name="사업보고서 (2025.12)"), ARCHIVE)
        run = request()
        selected = query_latest_cash(
            run,
            D.corp_code,
            "individual",
            Decimal(minimum),
            history_for((source.disclosure,), corp_code=D.corp_code),
            (source,),
            (body(source),),
            financial_api=FinancialApiConfig("2025", lambda endpoint, params: payload)
            if mode != "document"
            else None,
        )
        result = attach_cash_table(
            selected,
            (BodyObservation(D.receipt, (tmp_path / "main.html").read_bytes(), run.executed_at),),
            section,
        )
        assert result.report is not None
        if result.financial_api is not None:
            assert result.report == result.financial_api.report
        record = result.report.to_dict()
        if result.financial_api is not None:
            record["financial_api"] = result.financial_api.to_dict()["financial_api"]
        write_cash_report_workbook(result.report, output.with_suffix(".xlsx"))
        exit_code = 2 if result.status == "needs_review" else 0
        if mode == "api" and viewer in ("lower", "higher"):
            assert result.reason == "api_viewer_amount_mismatch"

    conflict = viewer in ("lower", "higher")
    reason = "api_viewer_amount_mismatch" if mode == "api" else "document_viewer_amount_mismatch"
    matched = minimum == "40000000000"
    assert exit_code == (2 if conflict else 0)
    assert record["status"] == (
        "needs_review" if conflict else "document_match" if matched else "document_non_match"
    )
    assert record["amount_krw"] == (None if conflict else "43972786132")
    assert record["failure"] == (reason if conflict else None)
    assert record["table_link"]["status"] == (
        "verified_table_section" if viewer == "valid" else "unverified"
    )
    if conflict:
        assert record["table_link"]["failure"] == reason
    if conflict and mode == "api":
        assert record["financial_api"]["review_reason"] == "api_viewer_amount_mismatch"
        assert record["financial_api"]["conflicting_amounts_krw"] == {
            "api": "43972786132",
            "document": "1" if viewer == "lower" else "99999999999",
        }
        assert record["financial_api"]["difference_krw"] == (
            "43972786131" if viewer == "lower" else "-56027213867"
        )
    elif conflict:
        assert record["viewer_conflict"] == {
            "document_krw": "43972786132",
            "viewer_krw": "1" if viewer == "lower" else "99999999999",
            "difference_krw": "43972786131" if viewer == "lower" else "-56027213867",
        }
        if mode == "fallback":
            assert record["financial_api"]["review_reason"] == reason
            assert record["financial_api"]["conflicting_amounts_krw"] is None
    elif viewer != "valid":
        assert record["table_link"]["failure"]
    sheet = load_workbook(output.with_suffix(".xlsx")).worksheets[0]
    if matched and not conflict:
        assert sheet["A3"].value == D.corp_name
        assert Decimal(str(sheet["B3"].value)) == Decimal("439.72786132")
    else:
        assert sheet["B3"].value is None
        assert D.corp_name not in [cell.value for row in sheet for cell in row]
