"""A paired-statement disagreement survives source selection and cannot become a sale row."""

from dataclasses import replace
from decimal import Decimal
from pathlib import Path

import pytest
from openpyxl import load_workbook

from dartness.cash.contract import CashQuery, FinancialApiConfig
from dartness.cash.workbook import write_cash_report_workbook
from dartness.cash.workflows.financial_api import query_cash_financial_api
from dartness.cash.workflows.latest import latest_cell_task, query_latest_cash
from tests.cash.verification.test_cash_statement_comparison import AS_OF, inspect, paired_report
from tests.cash.workflows.test_latest_cash import CORP, NOW, body, history_for, request

REASON = "cash_statement_amount_mismatch"


def no_fetch(endpoint: str, parameters: dict[str, str]) -> bytes:
    raise AssertionError("The API cannot resolve a conflict within this filing.")


@pytest.mark.parametrize("minimum", ["1", "250000000", "50000000000"])
def test_latest_conflict_does_not_depend_on_the_threshold(minimum: str) -> None:
    stored = paired_report()
    observations = (body(stored),)
    result = query_latest_cash(
        request(None),
        CORP,
        "standalone",
        Decimal(minimum),
        history_for((stored.disclosure,)),
        (stored,),
        observations,
        latest_period_only=True,
        financial_api=FinancialApiConfig("2026", no_fetch),
    )
    assert result.status == "needs_review" and result.reason == REASON
    assert result.report is not None and result.report.disclosure == stored.disclosure
    assert result.report.value is None and result.report.failure == REASON
    assert result.financial_api is None
    assert latest_cell_task(result, "standalone", observations) is None
    assert (
        result.report.to_dict()["statement_comparison"]
        == inspect(stored).to_dict()["statement_comparison"]
    )


def test_conflict_stops_direct_api_and_remains_out_of_workbook(tmp_path: Path) -> None:
    source = paired_report()
    report = query_cash_financial_api(
        source.disclosure,
        CashQuery(CORP, AS_OF),
        "standalone",
        Decimal(1),
        "2026",
        source.archive,
        NOW,
        fetch=no_fetch,
        report_code="11014",
    ).report
    assert report.status == "needs_review" and report.failure == REASON
    assert report.document_value is not None
    assert report.value is None
    with pytest.raises(ValueError):
        replace(report, failure=None, value=report.document_value)
    path = tmp_path / "matches.xlsx"
    write_cash_report_workbook(report, path)
    sheet = load_workbook(path).active
    assert sheet is not None and sheet["B3"].value is None
    assert sheet["A3"].hyperlink is None and sheet["A3"].value != source.disclosure.corp_name
