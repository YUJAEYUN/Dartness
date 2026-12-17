"""Workbook behavior and evidence accessibility; not an Excel desktop rendering test."""

import gzip
import json
import sys
import zipfile
from dataclasses import replace
from decimal import Decimal
from pathlib import Path
from xml.etree import ElementTree as ET

import pytest
from openpyxl import load_workbook

from dartness.cash.contract import CashValue
from dartness.cash.result import CashReportResult
from dartness.cash.workbook import write_cash_report_workbook
from dartness.cash_report import inspect_cash_report, main
from dartness.finance.amounts import AmountInput
from tests import FIXTURES
from tests.cash.workflows.test_cash_report import ARCHIVE, NOW, QUERY, D


@pytest.fixture(scope="module")
def result() -> CashReportResult:
    return inspect_cash_report(D, QUERY, "individual", Decimal("40000000000"), ARCHIVE, NOW)


def test_three_columns_keep_amount_date_basis_and_accessible_source(
    tmp_path: Path, result: CashReportResult
) -> None:
    path = tmp_path / "result.xlsx"
    before = result.to_dict()
    write_cash_report_workbook(result, path)
    book = load_workbook(path)
    assert book.sheetnames == ["지정 공시 확인"]
    sheet = book[book.sheetnames[0]]
    assert sheet.max_column == 3
    assert [sheet.cell(2, i).value for i in range(1, 4)] == [
        "법인명",
        "현금및현금성자산(억원)",
        "조회 기준",
    ]
    assert sheet["A3"].value == "대한약품"
    assert sheet["A3"].hyperlink is None
    assert sheet["B3"].data_type == "n"
    assert Decimal(str(sheet["B3"].value)) == Decimal("439.72786132")
    assert sheet["C3"].value == "2025.12.31 · 법인 자체(개별)"
    assert sheet["B3"].comment is not None
    assert "43,972,786,132" in sheet["B3"].comment.text and "단위: 원" in sheet["B3"].comment.text
    assert "근거 위치 확인 필요" in sheet["B3"].comment.text
    assert before["source_url"] == D.source_url
    assert "개발용" in str(sheet["A1"].value)
    assert "SHA" not in " ".join(str(cell.value) for row in sheet for cell in row)
    assert result.to_dict() == before


@pytest.mark.parametrize("kind", ["below", "review"])
def test_nonmatching_or_unknown_companies_are_not_exported_as_leads(
    tmp_path: Path, kind: str
) -> None:
    result = inspect_cash_report(
        D,
        QUERY,
        "individual",
        Decimal("50000000000"),
        ARCHIVE if kind == "below" else b"invalid archive",
        NOW,
    )
    path = tmp_path / "result.xlsx"
    write_cash_report_workbook(result, path)
    sheet = load_workbook(path).worksheets[0]
    assert sheet["B3"].value is None
    assert "대한약품" not in [cell.value for row in sheet for cell in row]
    if kind == "review":
        assert "확인 필요" in str(sheet["A3"].value)
    else:
        assert "조건 충족 금액이 확인되지" in str(sheet["A3"].value)


def test_company_text_is_not_an_executable_formula(tmp_path: Path) -> None:
    result = inspect_cash_report(
        replace(D, corp_name='=HYPERLINK("https://example.com")'),
        QUERY,
        "individual",
        Decimal(0),
        ARCHIVE,
        NOW,
    )
    path = tmp_path / "result.xlsx"
    write_cash_report_workbook(result, path)
    cell = load_workbook(path).worksheets[0]["A3"]
    assert cell.data_type == "s" and str(cell.value).startswith("=HYPERLINK")
    with zipfile.ZipFile(path) as archive:
        root = ET.fromstring(archive.read("xl/worksheets/sheet1.xml"))
    assert root.findall(".//{http://schemas.openxmlformats.org/spreadsheetml/2006/main}f") == []


def test_precision_loss_is_rejected_instead_of_silently_changing_amount(
    tmp_path: Path, result: CashReportResult
) -> None:
    assert isinstance(result.value, CashValue)
    changed = replace(
        result.value,
        raw_amount=AmountInput("1234567890123456", "원"),
        amount_krw=Decimal("1234567890123456"),
    )
    path = tmp_path / "result.xlsx"
    # This synthetic value has no second statement. Test Excel precision in isolation.
    with pytest.raises(ValueError, match="excel_numeric_precision"):
        write_cash_report_workbook(replace(result, value=changed, statement_comparison=None), path)
    assert not path.exists()


def test_fake_match_status_cannot_bypass_exact_condition(tmp_path: Path) -> None:
    result = inspect_cash_report(D, QUERY, "individual", Decimal("50000000000"), ARCHIVE, NOW)
    object.__setattr__(result, "status", "document_match")
    path = tmp_path / "result.xlsx"
    write_cash_report_workbook(result, path)
    sheet = load_workbook(path).worksheets[0]
    assert sheet["B3"].value is None and "대한약품" not in str(sheet["A3"].value)


def cli_args(tmp_path: Path, output: Path) -> list[str]:
    archive = tmp_path / "source.zip"
    archive.write_bytes(ARCHIVE)
    fixtures = FIXTURES / "cash/report-viewer"
    for name in ("main", "balance"):
        (tmp_path / f"{name}.html").write_bytes(
            gzip.decompress((fixtures / f"{name}.html.gz").read_bytes())
        )
    return [
        "cash_report",
        "--archive",
        str(archive),
        "--corp-code",
        D.corp_code,
        "--company-name",
        D.corp_name,
        "--receipt",
        D.receipt,
        "--published-on",
        str(D.filed_on),
        "--as-of",
        str(QUERY.as_of),
        "--basis",
        "individual",
        "--minimum-krw",
        "40000000000",
        "--checked-at",
        NOW.isoformat(),
        "--output",
        str(output),
        "--viewer-main",
        str(tmp_path / "main.html"),
        "--viewer-section",
        str(tmp_path / "balance.html"),
    ]


def test_cli_writes_audit_json_and_simple_workbook_together(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    output = tmp_path / "result.json"
    monkeypatch.setattr(sys, "argv", cli_args(tmp_path, output))
    assert main() == 0
    record = json.loads(output.read_text())
    assert record["amount_krw"] == "43972786132" and record["latest_correction_verified"] is False
    assert record["document_sha256"] and record["locator"]
    sheet = load_workbook(output.with_suffix(".xlsx")).worksheets[0]
    assert sheet["A3"].value == "대한약품" and sheet["B3"].data_type == "n"


def test_wrong_cli_output_extension_does_not_overwrite_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    output = tmp_path / "keep.xlsx"
    output.write_text("keep")
    monkeypatch.setattr(sys, "argv", cli_args(tmp_path, output))
    with pytest.raises(SystemExit) as error:
        main()
    assert error.value.code == 2 and output.read_text() == "keep"


def test_writer_requires_xlsx_extension(tmp_path: Path, result: CashReportResult) -> None:
    with pytest.raises(ValueError, match="xlsx_output_required"):
        write_cash_report_workbook(result, tmp_path / "wrong.json")


@pytest.mark.parametrize("failed", [False, True])
def test_cli_fetches_direct_link_by_default_and_marks_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, failed: bool
) -> None:
    output = tmp_path / "result.json"
    args = cli_args(tmp_path, output)
    args = args[: args.index("--viewer-main")]
    calls: list[str] = []

    def fetch(url: str) -> bytes:
        calls.append(url)
        if failed:
            raise ValueError("viewer_transport_error")
        name = "main" if "/dsaf001/" in url else "balance"
        return (tmp_path / f"{name}.html").read_bytes()

    monkeypatch.setattr("dartness.cash_report.fetch_dart_viewer", fetch)
    monkeypatch.setattr(sys, "argv", args)
    assert main() == 0
    record = json.loads(output.read_text())
    sheet = load_workbook(output.with_suffix(".xlsx")).worksheets[0]
    assert sheet["B3"].comment is not None
    assert calls[0] == D.source_url
    assert record["amount_krw"] == "43972786132" and sheet["B3"].value == 439.72786132
    if failed:
        assert len(calls) == 1
        assert record["table_link"]["status"] == "unverified"
        assert record["table_link"]["failure"] == "viewer_transport_error"
        assert sheet["A3"].hyperlink is None
        assert record["source_url"] == D.source_url
        assert "근거 위치 확인 필요" in sheet["B3"].comment.text
    else:
        assert len(calls) == 2
        assert record["table_link"]["status"] == "verified_table_section"
        assert sheet["A3"].hyperlink is not None
        assert sheet["A3"].hyperlink.target == record["table_link"]["amount_highlight"]["url"]
        assert "/report/viewer.do?" in calls[1]
