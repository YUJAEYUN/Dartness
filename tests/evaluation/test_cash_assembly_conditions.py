"""Check the same saved fields across batch workbooks, initial reports and summaries."""

import hashlib
import json
from pathlib import Path

import pytest
from openpyxl import load_workbook

from scripts.assemble_cash_evaluation import assemble_cash_evaluation
from scripts.export_cash_run_review import export_cash_run_review
from tests.evaluation.test_assemble_cash_evaluation import _run_inputs
from tests.evaluation.test_saved_cash_consistency import _save_run


def test_slice_workbook_threshold_still_checked_when_recorded_hash_matches(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    data = _run_inputs(tmp_path, monkeypatch, include_review=False)
    manifest = data.first / "slice.json"
    contents = json.loads(manifest.read_text())
    batch = contents["batches"][0]
    path = data.first / batch["workbook_file"]
    book = load_workbook(path)
    try:
        title = book["현금 조건 조회"]["A1"]
        assert "0.000006억원" in title.value
        title.value = title.value.replace("0.000006억원", "0.000009억원")
        book.save(path)
    finally:
        book.close()
    batch["workbook_sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
    manifest.write_text(json.dumps(contents))
    with pytest.raises(ValueError, match="mismatch"):
        assemble_cash_evaluation(
            data.root, data.pin, data.history_start, (data.first,), tmp_path / "invalid"
        )


@pytest.mark.parametrize("change", ["confirmed_dates", "minimum_non_match"])
def test_saved_summary_checks_date_window_and_excluded_company_minimum(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, change: str
) -> None:
    root = tmp_path / "root"
    _save_run(root, monkeypatch, minimum="800")
    path = root / "report.json"
    report = json.loads(path.read_text())
    company = report["survey"]["companies"][0]
    assert company["status"] == "document_non_match"
    if change == "confirmed_dates":
        report["intake"]["confirmed_dates"]["earliest_date"] = "2001-01-01"
    else:
        company["query_result"]["minimum_krw"] = "600"
    path.write_text(json.dumps(report))
    with pytest.raises(ValueError, match="mismatch"):
        export_cash_run_review(root, tmp_path / "invalid.json")


def test_direct_filing_cannot_supply_a_second_display_unit_in_the_summary(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    data = _run_inputs(tmp_path, monkeypatch, include_review=False)
    path = data.root / "report.json"
    report = json.loads(path.read_text())
    row = report["survey"]["companies"][0]["query_result"]["selected_report"]
    assert (row["raw_amount"], row["unit"]) == ("700", "원")
    row["document_amount"] = {"raw_amount": "0.7", "unit": "천원", "amount_krw": "700"}
    path.write_text(json.dumps(report))
    with pytest.raises(ValueError, match="mismatch"):
        assemble_cash_evaluation(data.root, data.pin, data.history_start, (), tmp_path / "invalid")


@pytest.mark.parametrize("change", ["assembly_minimum", "requested_currency"])
def test_reexport_checks_assembly_and_requested_currency(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, change: str
) -> None:
    data = _run_inputs(tmp_path, monkeypatch, include_review=False)
    folder = tmp_path / "combined"
    assemble_cash_evaluation(data.root, data.pin, data.history_start, (data.first,), folder)
    path = folder / "report.json"
    report = json.loads(path.read_text())
    if change == "assembly_minimum":
        report["assembly"]["minimum_krw"] = "900"
    else:
        row = report["survey"]["companies"][0]["query_result"]["selected_report"]
        row["requested_currency"] = "USD"
    path.write_text(json.dumps(report))
    with pytest.raises(ValueError, match="mismatch"):
        export_cash_run_review(folder, tmp_path / "invalid.json")
