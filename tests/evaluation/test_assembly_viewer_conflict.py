"""Offline synthetic slices. The XML reports 700 won against a 600 won minimum."""

import hashlib
import json
from pathlib import Path
from urllib.parse import urlsplit

import pytest
from openpyxl import load_workbook

from scripts.assemble_cash_evaluation import assemble_cash_evaluation
from scripts.export_cash_run_review import export_cash_run_review
from tests.evaluation.test_assemble_cash_evaluation import (
    WithNoFiling,
    _change_batch_evidence,
    _run_inputs,
)


def _disagreeing_section(section: bytes) -> bytes:
    # Only change the current-period viewer cell. The prior-period 600 stays in place.
    assert section.count(b"<td>700</td>") == 1
    return section.replace(b"<td>700</td>", b"<td>599</td>")


def _change_current_viewer_cell(monkeypatch: pytest.MonkeyPatch) -> None:
    original_web = WithNoFiling.web

    def web(source: WithNoFiling, url: str) -> bytes:
        page = original_web(source, url)
        return _disagreeing_section(page) if urlsplit(url).path == "/report/viewer.do" else page

    monkeypatch.setattr(WithNoFiling, "web", web)


def test_slice_viewer_disagreement_stays_on_hold_through_assembly_and_export(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _change_current_viewer_cell(monkeypatch)
    data = _run_inputs(tmp_path, monkeypatch, include_review=True)
    held = json.loads((data.first / "slice.json").read_text())["companies"][0]
    assert held["corp_code"] == "00000002"
    assert held["status"] == "needs_review" and held["reason"]
    selected = held["query_result"]["selected_report"]
    assert selected["status"] == "needs_review" and selected["failure"] == held["reason"]
    assert selected["amount_krw"] is None and selected["raw_amount"] is None

    output = tmp_path / "assembled"
    assemble_cash_evaluation(data.root, data.pin, data.history_start, (data.first,), output)
    survey = json.loads((output / "report.json").read_text())["survey"]
    assert survey["counts"] == {
        "document_match": 1,
        "document_non_match": 0,
        "needs_review": 1,
        "not_processed": 1,
    }
    assert survey["companies"][1] == held
    book = load_workbook(output / "matches.xlsx")
    try:
        matches, review = book.worksheets
        assert (
            matches.max_row == 3 and matches["A3"].value == survey["companies"][0]["current_name"]
        )
        assert review["A3"].value == held["current_name"] and review["B3"].value == "확인 필요"
    finally:
        book.close()
    saved = tmp_path / "saved.json"
    export_cash_run_review(output, saved)
    for path in (output / "cash-review.json", saved):
        row = json.loads(path.read_text())["survey"]["companies"][1]
        assert row["status"] == "needs_review" and row["corp_code"] == held["corp_code"]
        assert "query_result" not in row and "amount_krw" not in row


@pytest.mark.parametrize("verified", [True, False])
def test_legacy_link_cannot_hide_a_conflicting_amount_in_the_saved_section(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, verified: bool
) -> None:
    data = _run_inputs(tmp_path, monkeypatch, include_review=False)
    url = _change_batch_evidence(data, legacy=True)
    progress_path = data.first / "progress.json"
    progress = json.loads(progress_path.read_text())
    request = next(r for r in progress["requests"] if r.get("url") == url)
    path = data.first / request["file"]
    section = _disagreeing_section(path.read_bytes())
    path.write_bytes(section)
    # Keep the stored hashes consistent so only replaying the cash cell reveals the conflict.
    digest = hashlib.sha256(section).hexdigest()
    request.update(sha256=digest, bytes=len(section))
    progress_path.write_text(json.dumps(progress))
    manifest_path = data.first / "slice.json"
    manifest = json.loads(manifest_path.read_text())
    table = manifest["companies"][0]["query_result"]["selected_report"]["table_link"]
    if verified:
        table["section_response_sha256"] = digest
    else:
        table.clear()
        table.update(status="unverified", failure="viewer_cash_value_mismatch")
    manifest_path.write_text(json.dumps(manifest))

    output = tmp_path / "rejected"
    with pytest.raises(ValueError, match="viewer_evidence_mismatch"):
        assemble_cash_evaluation(data.root, data.pin, data.history_start, (data.first,), output)
    assert not output.exists()


def test_replayed_hold_rejects_modified_difference(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _change_current_viewer_cell(monkeypatch)
    data = _run_inputs(tmp_path, monkeypatch, include_review=True)
    path = data.first / "slice.json"
    manifest = json.loads(path.read_text())
    selected = manifest["companies"][0]["query_result"]["selected_report"]
    selected["viewer_conflict"]["difference_krw"] = "0"
    path.write_text(json.dumps(manifest))
    output = tmp_path / "rejected"
    with pytest.raises(ValueError, match="viewer_evidence_mismatch"):
        assemble_cash_evaluation(data.root, data.pin, data.history_start, (data.first,), output)
    assert not output.exists()


def test_prior_workbook_api_hold_keeps_its_original_explanation() -> None:
    from scripts.cash_workbook_verification import saved_review_rows

    company: dict[str, object] = {
        "current_name": "시험법인",
        "status": "needs_review",
        "reason": "api_viewer_amount_mismatch",
    }
    assert saved_review_rows([company])[0][2] == "재무 API와 DART 화면의 현금 금액이 다릅니다."
    assert saved_review_rows([company], legacy=True)[0][2] == (
        "공시 원문의 금액·날짜·단위·정정 근거를 확인해야 합니다."
    )
