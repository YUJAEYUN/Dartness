"""Modified views of the stored 대한약품 2025-12-31 individual cash row, receipt 20260318001361."""

import json
import sys
from dataclasses import replace
from decimal import Decimal
from pathlib import Path

import pytest
from openpyxl import load_workbook

from dartness.cash.contract import FinancialApiConfig
from dartness.cash.workflows.latest import BodyObservation
from dartness.cash.workflows.survey import (
    CashSurveySources,
    query_cash_survey,
    write_cash_survey_workbook,
)
from dartness.cash_report import main
from tests.cash.test_cash_workbook import cli_args
from tests.cash.verification.test_cash_viewer import BALANCE, MAIN
from tests.cash.workflows.test_cash_report import D
from tests.cash.workflows.test_cash_survey import roster
from tests.cash.workflows.test_latest_cash import history_for, request
from tests.cash.workflows.test_survey_financial_api import stored

NO_API_DATA = b'{"status":"013"}'


@pytest.mark.parametrize("fallback", [False, True], ids=["document", "fallback"])
def test_one_won_difference_blocks_export_even_if_both_amounts_qualify(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fallback: bool
) -> None:
    output = tmp_path / "report.json"
    args = cli_args(tmp_path, output)
    assert BALANCE.count(b"43,972,786,132") == 1
    (tmp_path / "balance.html").write_bytes(BALANCE.replace(b"43,972,786,132", b"43,972,786,133"))
    if fallback:
        payload = tmp_path / "api.json"
        payload.write_bytes(NO_API_DATA)
        args += ["--financial-api-json", str(payload), "--business-year", "2025"]
    monkeypatch.setattr(sys, "argv", args)

    code = main()
    record = json.loads(output.read_text())
    if fallback:
        assert record["financial_api"]["fallback_reason"] == "api_no_data"
    assert record["status"] == "needs_review"
    assert code == 2 and record["amount_krw"] is None
    assert record["failure"] and record["table_link"]["status"] == "unverified"
    sheet = load_workbook(output.with_suffix(".xlsx")).worksheets[0]
    assert D.corp_name not in [cell.value for cell in sheet["A"]]
    assert sheet["B3"].value is None


def scaled_viewer(amount: bytes) -> bytes:
    # report-viewer/origin.json fixes the document answer at KRW 43,972,786,132.
    assert BALANCE.count("단위 : 원".encode()) == 1
    return BALANCE.replace("단위 : 원".encode(), "단위 : 백만원".encode()).replace(
        b"43,972,786,132", amount
    )


@pytest.mark.parametrize("fallback", [False, True], ids=["document", "fallback"])
@pytest.mark.parametrize(
    "section,conflict",
    [
        pytest.param(scaled_viewer(b"39,999.999999"), True, id="below-minimum"),
        pytest.param(scaled_viewer(b"43,972.786132"), False, id="equal-krw"),
        pytest.param(None, False, id="missing"),
        pytest.param(b"<html>no statement</html>", False, id="unreadable"),
    ],
)
def test_survey_separates_confirmed_disagreement_from_an_unverified_link(
    tmp_path: Path, fallback: bool, section: bytes | None, conflict: bool
) -> None:
    # Synthetic roster and history with the original archive and viewer index.
    universe = roster()
    first, second, last = universe.companies
    company = replace(
        second,
        corp_code=D.corp_code,
        name=D.corp_name,
        stock_code=D.stock_code,
        registry_stock_codes=(D.stock_code,),
    )
    companies = (first, company, last)
    universe = replace(
        universe,
        companies=companies,
        profile_sha256=tuple((c.corp_code, "b" * 64) for c in companies),
    )
    run = request()
    document = stored()
    source = CashSurveySources(
        "individual",
        history_for((document.disclosure,), corp_code=D.corp_code),
        (document,),
        (BodyObservation(D.receipt, MAIN, run.executed_at),),
        table_section=section,
    )
    result = query_cash_survey(
        replace(run, request=replace(run.request, include_review=True)),
        universe,
        "standalone",
        Decimal("40000000000"),
        {D.corp_code: source},
        max_companies=1,
        financial_api=FinancialApiConfig("2025", lambda endpoint, params: NO_API_DATA)
        if fallback
        else None,
    )
    entry = next(e for e in result.entries if e.company == company)
    assert entry.result is not None and entry.result.report is not None
    report = entry.result.report
    assert report.disclosure.receipt == D.receipt
    if fallback:
        assert entry.result.financial_api is not None
        assert entry.result.financial_api.fallback_reason == "api_no_data"
        assert entry.result.financial_api.report == report
    output = tmp_path / "survey.xlsx"
    write_cash_survey_workbook(result, output)
    matches, review = load_workbook(output).worksheets
    assert report.viewer_link is None and report.viewer_link_failure
    if conflict:
        assert entry.status == "needs_review" and entry.reason
        assert report.to_dict()["amount_krw"] is None
        assert result.counts["document_match"] == 0
        assert D.corp_name not in [cell.value for cell in matches["A"]]
        assert (D.corp_name, "확인 필요") in [(row[0].value, row[1].value) for row in review]
    else:
        assert entry.status == "document_match" and entry.reason is None
        assert report.to_dict()["amount_krw"] == "43972786132"
        assert matches["A3"].value == D.corp_name and matches["A3"].hyperlink is None
        assert Decimal(str(matches["B3"].value)) == Decimal("439.72786132")
        assert D.corp_name not in [cell.value for cell in review["A"]]
