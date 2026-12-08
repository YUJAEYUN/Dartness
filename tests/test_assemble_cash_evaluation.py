"""Offline assembler tests through the root and slice runners with synthetic DART data."""

import hashlib
import json
import os
import shutil
from dataclasses import dataclass
from datetime import date
from pathlib import Path

import pytest
from openpyxl import load_workbook
from test_cash_checkpoint import ThreeCompanies
from test_checkpoint_runner import configure

from dartness import universe_cash_runner as runner
from scripts.assemble_cash_evaluation import assemble_cash_evaluation


class WithNoFiling(ThreeCompanies):
    def fetch(self, endpoint: str, params: dict[str, str]) -> bytes:
        if endpoint == "list.json" and params["corp_code"] == "00000003":
            self.calls.append((endpoint, dict(params)))
            return b'{"status":"013"}'
        return super().fetch(endpoint, params)


@dataclass(frozen=True)
class _Inputs:
    root: Path
    pin: str
    history_start: date
    first: Path
    second: Path


@pytest.fixture
def inputs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> _Inputs:
    source = WithNoFiling()
    root = tmp_path / "root"
    configure(monkeypatch, source, root)
    config = json.loads(os.environ["UNIVERSE_CASH_CONFIG"])
    config["execution"].update(max_api_requests=None, max_web_requests=None)
    monkeypatch.setenv("UNIVERSE_CASH_CONFIG", json.dumps(config))
    assert runner.main() == 0
    pin = json.loads((root / "report.json").read_text())["checkpoint"]["sha256"]
    slices = []
    for index in (1, 2):
        folder = tmp_path / f"part-{index}"
        config["slice"] = {"roster_sha256": pin, "start_index": index, "max_batches": 1}
        monkeypatch.setenv("UNIVERSE_CASH_CONFIG", json.dumps(config))
        monkeypatch.setenv("OUTPUT_DIR", str(folder))
        monkeypatch.setenv("REUSE_DIR", str(root))
        assert runner.main() == 0
        slices.append(folder)
    return _Inputs(root, pin, source.today.replace(day=1), slices[0], slices[1])


def test_joins_exact_company_prefix_and_keeps_workbook_evidence(
    inputs: _Inputs, tmp_path: Path
) -> None:
    partial_path = tmp_path / "partial"
    assemble_cash_evaluation(
        inputs.root, inputs.pin, inputs.history_start, (inputs.first,), partial_path
    )
    partial = json.loads((partial_path / "report.json").read_text())
    assert partial["survey"]["all_targets_processed"] is False
    assert partial["survey"]["counts"] == {
        "document_match": 2,
        "document_non_match": 0,
        "needs_review": 0,
        "not_processed": 1,
    }

    final = tmp_path / "complete"
    assemble_cash_evaluation(
        inputs.root, inputs.pin, inputs.history_start, (inputs.first, inputs.second), final
    )
    report = json.loads((final / "report.json").read_text())
    assert report["selected_codes"] == ["00000001", "00000002", "00000003"]
    assert report["survey"]["all_targets_processed"] is True
    assert report["survey"]["all_values_verified"] is False
    assert report["survey"]["counts"] == {
        "document_match": 2,
        "document_non_match": 0,
        "needs_review": 1,
        "not_processed": 0,
    }
    assert report["api_requests"] == 9
    book = load_workbook(final / "matches.xlsx")
    worker_book = load_workbook(inputs.first / "batches/000001/matches.xlsx")
    try:
        assert book.sheetnames == ["현금 조건 조회"]
        sheet = book["현금 조건 조회"]
        worker = worker_book["현금 조건 조회"]
        assert (sheet.max_row, sheet.max_column) == (4, 3)
        assert sheet["A4"].hyperlink.target == worker["A3"].hyperlink.target
        assert sheet["B4"].value == worker["B3"].value
        assert sheet["B4"].comment.text == worker["B3"].comment.text
        assert sheet["C4"].value == worker["C3"].value
        assert sheet.freeze_panes == "A3" and sheet["A4"].font.sz == 10
        assert sheet["A4"].alignment.horizontal == "left"
    finally:
        book.close()
        worker_book.close()


def test_rejects_gaps_overlap_conditions_and_bad_pins_before_output(
    inputs: _Inputs, tmp_path: Path
) -> None:
    output = tmp_path / "rejected"
    with pytest.raises(ValueError, match="slice_scope_or_prefix_mismatch"):
        assemble_cash_evaluation(
            inputs.root, inputs.pin, inputs.history_start, (inputs.second,), output
        )
    with pytest.raises(ValueError, match="duplicate_slice_folder"):
        assemble_cash_evaluation(
            inputs.root, inputs.pin, inputs.history_start, (inputs.first, inputs.first), output
        )
    with pytest.raises(ValueError, match="root_pin_mismatch"):
        assemble_cash_evaluation(inputs.root, "0" * 64, inputs.history_start, (), output)
    with pytest.raises(ValueError, match="listing_scope_mismatch"):
        assemble_cash_evaluation(
            inputs.root, inputs.pin, inputs.history_start.replace(day=2), (), output
        )
    assert not output.exists()


def test_rejects_changed_raw_and_workbook_content_even_with_updated_hash(
    inputs: _Inputs, tmp_path: Path
) -> None:
    output = tmp_path / "rejected"
    raw = next((inputs.first / "raw").glob("*list.json"))
    saved = raw.read_bytes()
    raw.write_bytes(saved + b" ")
    with pytest.raises(ValueError, match="raw_hash_or_size_mismatch"):
        assemble_cash_evaluation(
            inputs.root, inputs.pin, inputs.history_start, (inputs.first,), output
        )
    raw.write_bytes(saved)
    workbook = inputs.first / "batches/000001/matches.xlsx"
    book = load_workbook(workbook)
    try:
        book["현금 조건 조회"]["B3"] = 999
        book.save(workbook)
    finally:
        book.close()
    manifest_path = inputs.first / "slice.json"
    manifest = json.loads(manifest_path.read_text())
    manifest["batches"][0]["workbook_sha256"] = hashlib.sha256(workbook.read_bytes()).hexdigest()
    manifest_path.write_text(json.dumps(manifest))
    with pytest.raises(ValueError, match="batch_or_workbook_mismatch"):
        assemble_cash_evaluation(
            inputs.root, inputs.pin, inputs.history_start, (inputs.first,), output
        )
    assert not output.exists()


def test_cannot_count_a_hold_without_a_captured_company_listing(
    inputs: _Inputs, tmp_path: Path
) -> None:
    manifest_path = inputs.second / "slice.json"
    manifest = json.loads(manifest_path.read_text())
    manifest["api_requests"] = manifest["batches"][0]["api_requests"] = 0
    manifest_path.write_text(json.dumps(manifest))
    progress_path = inputs.second / "progress.json"
    progress = json.loads(progress_path.read_text())
    for record in progress["requests"]:
        (inputs.second / record["file"]).unlink()
    progress["requests"] = []
    progress_path.write_text(json.dumps(progress))
    with pytest.raises(ValueError, match="company_listing_evidence_missing"):
        assemble_cash_evaluation(
            inputs.root,
            inputs.pin,
            inputs.history_start,
            (inputs.first, inputs.second),
            tmp_path / "rejected",
        )


@pytest.mark.parametrize(("key", "value"), [("last_reprt_at", "Y"), ("page_no", "2")])
def test_rejects_held_company_listing_outside_required_request_scope(
    inputs: _Inputs, tmp_path: Path, key: str, value: str
) -> None:
    progress_path = inputs.second / "progress.json"
    progress = json.loads(progress_path.read_text())
    progress["requests"][0]["parameters"][key] = value
    progress_path.write_text(json.dumps(progress))
    with pytest.raises(ValueError, match="company_listing_scope_mismatch"):
        assemble_cash_evaluation(
            inputs.root,
            inputs.pin,
            inputs.history_start,
            (inputs.first, inputs.second),
            tmp_path / "rejected",
        )


def test_rejects_copy_of_empty_stopped_slice_but_accepts_distinct_attempts(
    inputs: _Inputs, tmp_path: Path
) -> None:
    stopped = tmp_path / "stopped"
    stopped.mkdir()
    progress_path = stopped / "progress.json"
    progress_path.write_text(
        json.dumps({"status": "stopped:cash_slice_time_budget", "requests": []})
    )
    manifest_path = stopped / "slice.json"
    manifest = json.loads((inputs.first / "slice.json").read_text())
    manifest.update(
        status="stopped_slice",
        stop_reason="cash_slice_time_budget",
        next_index=1,
        remaining_after_index=2,
        processed_count=0,
        api_requests=0,
        web_requests=0,
        companies=[],
        batches=[],
        processed_market_counts={key: 0 for key in "YKN"},
        counts={
            "document_match": 0,
            "document_non_match": 0,
            "needs_review": 0,
            "not_processed": 1,
        },
    )
    manifest_path.write_text(json.dumps(manifest))
    duplicate = tmp_path / "copy"
    shutil.copytree(stopped, duplicate)
    with pytest.raises(ValueError, match="duplicate_slice_artifact"):
        assemble_cash_evaluation(
            inputs.root, inputs.pin, inputs.history_start, (stopped, duplicate), tmp_path / "bad"
        )

    manifest["stop_reason"] = "cash_slice_execution_day_boundary"
    (duplicate / "slice.json").write_text(json.dumps(manifest))
    assemble_cash_evaluation(
        inputs.root, inputs.pin, inputs.history_start, (stopped, duplicate), tmp_path / "partial"
    )
