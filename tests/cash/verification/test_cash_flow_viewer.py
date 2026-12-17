"""Verify the exact official cash-flow table and its workbook link."""

import gzip
import hashlib
import json
from dataclasses import replace
from datetime import datetime
from pathlib import Path

import pytest
from openpyxl import load_workbook

from dartness.cash.contract import CashValue
from dartness.cash.extraction.candidates import StoredCashReport
from dartness.cash.verification.viewer import verify_cash_viewer
from dartness.cash.workbook import write_cash_matches_workbook, write_cash_report_workbook
from dartness.cash.workflows.latest import BodyObservation, query_latest_cash
from dartness.cash.workflows.survey import attach_cash_table
from dartness.companies.universe import ListedCompany
from dartness.disclosures.collection import collect_history
from dartness.disclosures.history import FilingHistory, HistoryResponse
from dartness.disclosures.listing import ListRequest
from dartness.query.contract import QueryRun, SnapshotRequest
from scripts.assemble_cash_evaluation import (
    _Audit,
    _checked_row,
    _checked_workbook,
    _identity,
    _PageRecord,
    _Run,
)
from tests.cash.extraction.test_cash_flow_evidence import (
    ARCHIVE,
    CHECKED,
    DISCLOSURE,
    FIXTURE,
    MINIMUM,
    inspect,
)

VIEWER = json.loads((FIXTURE / "viewer-origin.json").read_text(encoding="utf-8"))


def official_bytes(key: str) -> bytes:
    source = VIEWER[key]
    content = gzip.decompress((FIXTURE / source["file"]).read_bytes())
    assert hashlib.sha256(content).hexdigest() == source["sha256"]
    return content


def test_official_cash_flow_section_link_and_workbook(tmp_path: Path) -> None:
    result = inspect()
    value = result.value
    assert isinstance(value, CashValue)
    source = VIEWER["cash_flow"]
    section_url: str = source["url"]

    def fetch(url: str) -> bytes:
        assert url == section_url
        return official_bytes("cash_flow")

    proof = verify_cash_viewer(
        value, official_bytes("main"), fetch, datetime.fromisoformat(source["observed_at"])
    )
    highlight = section_url + "#:~:text=1%2C663%2C409%2C515"
    assert proof.highlight_url == highlight
    result = replace(result, viewer_link=proof)
    assert result.to_dict()["source_statement"] == "cash_flow"

    output = tmp_path / "cash-flow.xlsx"
    write_cash_report_workbook(result, output)
    with output.open("rb") as workbook:
        book = load_workbook(workbook)
        sheet = book.worksheets[0]
        assert sheet["A3"].hyperlink.target == highlight
        assert "현금흐름표 기말" in str(sheet["C3"].value)
        assert "현금흐름표에서 검증한 원문 금액" in sheet["B3"].comment.text
        assert "정확한 원화 금액: 1,663,409,515,000원" in sheet["B3"].comment.text


@pytest.mark.parametrize(
    ("before", "after", "reason"),
    [
        ("4-4. 현금흐름표", "2-4. 연결 현금흐름표", "viewer_section_basis_mismatch"),
        ("1,663,409,515", "1,663,409,516", "viewer_cash_value_mismatch"),
    ],
)
def test_modified_cash_flow_viewer_does_not_yield_an_exact_link(
    before: str, after: str, reason: str
) -> None:
    value = inspect().value
    assert isinstance(value, CashValue)
    original = official_bytes("cash_flow")
    assert original.count(before.encode()) == 1
    changed = original.replace(before.encode(), after.encode())
    with pytest.raises(ValueError, match=reason):
        verify_cash_viewer(value, official_bytes("main"), lambda _: changed, CHECKED)


def test_assembler_accepts_cash_flow_row_with_verified_native_and_rendered_evidence(
    tmp_path: Path,
) -> None:
    # A small synthetic listing wraps the saved company's exact official filing and views.
    d = DISCLOSURE
    listing = json.dumps(
        {
            "status": "000",
            "page_no": 1,
            "page_count": 100,
            "total_count": 1,
            "total_page": 1,
            "list": [
                {
                    "corp_code": d.corp_code,
                    "corp_name": d.corp_name,
                    "corp_cls": d.corp_cls,
                    "stock_code": d.stock_code,
                    "report_nm": d.report_name,
                    "rcept_no": d.receipt,
                    "rcept_dt": d.filed_on.strftime("%Y%m%d"),
                    "flr_nm": d.filer_name,
                    "rm": d.remarks,
                }
            ],
        }
    ).encode()
    run = QueryRun(SnapshotRequest("cash", "latest", 12), CHECKED)
    request = ListRequest(d.filed_on, run.execution_date, d.corp_code, full_period=True)
    capture, _ = collect_history(lambda *_: listing, request)
    responses = capture["responses"]
    assert isinstance(responses, list)
    parameters = tuple(responses[0]["parameters"].items())
    listing_hash = hashlib.sha256(listing).hexdigest()
    history = FilingHistory(
        request, (HistoryResponse(parameters, listing, listing_hash),), CHECKED, CHECKED
    )
    main, rendered = official_bytes("main"), official_bytes("cash_flow")
    bodies = (BodyObservation(d.receipt, main, CHECKED),)
    result = query_latest_cash(
        run,
        d.corp_code,
        "standalone",
        MINIMUM,
        history,
        (StoredCashReport(d, ARCHIVE),),
        bodies,
        latest_period_only=True,
    )
    bound = attach_cash_table(result, bodies, rendered)
    assert bound.report is not None and bound.report.viewer_link is not None
    paths = {
        "main.html": (d.source_url, main),
        "document.zip": (d.receipt, ARCHIVE),
        "section.html": (VIEWER["cash_flow"]["url"], rendered),
        "list.json": (d.corp_code, listing),
    }
    raw = {}
    for filename, (identity, payload) in paths.items():
        (tmp_path / filename).write_bytes(payload)
        raw[identity, hashlib.sha256(payload).hexdigest()] = filename
    audit = _Audit(
        tmp_path, 2, 2, raw, {}, {d.corp_code: [_PageRecord(parameters, listing_hash, "list.json")]}
    )
    company = ListedCompany(d.corp_code, d.corp_name, d.corp_cls, d.stock_code, (d.stock_code,), ())
    source_run = _Run({}, MINIMUM, run, d.filed_on, full_period=True)
    entry = {**_identity(company), "status": bound.status, "query_result": bound.to_dict()}
    row = _checked_row(entry, company, source_run, audit)
    assert row is not None and row.cash_flow
    assert row.url == bound.report.viewer_link.highlight_url

    workbook = tmp_path / "cash-flow.xlsx"
    write_cash_matches_workbook(
        ((d.corp_name, bound.report),), workbook, run=run, minimum_krw=MINIMUM, summary="시험"
    )
    [(verified_row, note)] = _checked_workbook(workbook.read_bytes(), [row])
    assert verified_row == row
    assert "현금흐름표에서 검증한 원문 금액" in note.text
