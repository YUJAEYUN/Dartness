"""Offline assembler tests through the root and slice runners with synthetic DART data."""

import hashlib
import json
import os
import shutil
import subprocess
import sys
from copy import copy
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path
from urllib.parse import urlsplit

import pytest
from openpyxl import Workbook, load_workbook
from openpyxl.worksheet.worksheet import Worksheet

from dartness import universe_cash_runner as runner
from dartness.cash.workbook import _save_cash_sheet
from dartness.disclosures.listing import month_windows
from scripts import assemble_cash_evaluation as assembly
from scripts.assemble_cash_evaluation import assemble_cash_evaluation
from scripts.export_cash_run_review import export_cash_run_review
from tests import ROOT
from tests.cash.test_cash_checkpoint import ThreeCompanies
from tests.cash.workflows.test_checkpoint_runner import configure
from tests.cash.workflows.test_intake_cash_execution import intake
from tests.companies.test_listed_universe import REGISTRATIONS, archive


class WithNoFiling(ThreeCompanies):
    def fetch(self, endpoint: str, params: dict[str, str]) -> bytes:
        if endpoint == "list.json" and params["corp_code"] == "00000003":
            self.calls.append((endpoint, dict(params)))
            return b'{"status":"013"}'
        return super().fetch(endpoint, params)

    def web(self, url: str) -> bytes:
        receipt = self.receipt(2)
        if urlsplit(url).path == "/report/viewer.do":
            self.web_calls.append(url)
            return (
                '<p class="table-group-xbrl">4-1. 재무상태표</p>'
                "<table><tr><td>재무상태표</td></tr>"
                f"<tr><td>제9기 {self.today.year - 1}.12.31 현재</td></tr>"
                f"<tr><td>제8기 {self.today.year - 2}.12.31 현재</td></tr>"
                "<tr><td>(단위:원)</td></tr></table>"
                "<table><tr><th></th><th>제9기</th><th>제8기</th></tr>"
                "<tr><td>현금및현금성자산</td><td>700</td><td>600</td></tr></table>"
            ).encode()
        main = super().web(url)
        if not url.endswith(f"rcpNo={receipt}"):
            return main
        return (
            main
            + (
                "<script>var node1 = {};"
                "node1['text'] = \"4-1. 재무상태표\";"
                f"node1['rcpNo'] = \"{receipt}\";"
                "node1['dcmNo'] = \"1\";node1['eleId'] = \"2\";node1['offset'] = \"0\";"
                "node1['length'] = \"3\";node1['dtd'] = \"dart4.xsd\";</script>"
            ).encode()
        )


@dataclass(frozen=True)
class _Inputs:
    root: Path
    pin: str
    history_start: date
    execution_date: date
    first: Path
    second: Path


@pytest.fixture
def inputs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> _Inputs:
    return _run_inputs(tmp_path, monkeypatch, include_review=False)


def _run_inputs(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    *,
    include_review: bool,
    source: ThreeCompanies | None = None,
    minimum: str | None = None,
) -> _Inputs:
    if source is None:
        source = WithNoFiling()
    root = tmp_path / "root"
    history_start = configure(monkeypatch, source, root)
    config = json.loads(os.environ["UNIVERSE_CASH_CONFIG"])
    if minimum is not None:
        config["intake"] = json.loads(intake(minimum=minimum))
    if include_review:
        config["intake"]["answers"]["include_review"] = True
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
    return _Inputs(root, pin, history_start, source.today, slices[0], slices[1])


@pytest.mark.parametrize("problem", ["unprocessed", "no_filing", "bad_pin"])
def test_strict_cli_rejects_incomplete_or_invalid_inputs(
    inputs: _Inputs,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    problem: str,
) -> None:
    output = tmp_path / "strict"
    args = [
        "assemble_cash_evaluation",
        "--root",
        str(inputs.root),
        "--root-sha256",
        "0" * 64 if problem == "bad_pin" else inputs.pin,
        "--history-start",
        inputs.history_start.isoformat(),
        "--output",
        str(output),
        "--require-complete",
        str(inputs.first),
    ]
    if problem != "unprocessed":
        args.append(str(inputs.second))
    monkeypatch.setattr(sys, "argv", args)
    capsys.readouterr()
    with pytest.raises(SystemExit) as error:
        assembly.main()
    assert error.value.code == 1
    captured = capsys.readouterr()
    assert not captured.out and not output.exists()
    if problem == "bad_pin":
        assert json.loads(captured.err) == {
            "reason": "cash_assembly_root_pin_mismatch",
            "decision_coverage": None,
            "counts": None,
        }
        return
    assert json.loads(captured.err) == {
        "reason": "cash_assembly_incomplete_decisions",
        "decision_coverage": "partial",
        "counts": {
            "document_match": 2,
            "document_non_match": 0,
            "needs_review": int(problem == "no_filing"),
            "not_processed": int(problem == "unprocessed"),
        },
    }


def _assemble_complete(inputs: _Inputs, output: Path) -> None:
    assemble_cash_evaluation(
        inputs.root,
        inputs.pin,
        inputs.history_start,
        (inputs.first, inputs.second),
        output,
        require_complete=True,
    )


@pytest.mark.parametrize(("minimum", "matches"), [("700", 3), ("701", 0)])
def test_strict_assembly_accepts_verified_decisions_above_and_below_threshold(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, minimum: str, matches: int
) -> None:
    data = _run_inputs(
        tmp_path, monkeypatch, include_review=False, source=ThreeCompanies(), minimum=minimum
    )
    output = tmp_path / "strict"
    _assemble_complete(data, output)
    report = json.loads((output / "report.json").read_text())
    assert report["assembly"]["decision_coverage"] == "complete_within_roster"
    regular = tmp_path / "regular"
    assemble_cash_evaluation(
        data.root, data.pin, data.history_start, (data.first, data.second), regular
    )
    saved = json.loads((regular / "report.json").read_text())
    assert saved["survey"]["counts"] == report["survey"]["counts"]
    assert saved["assembly"]["decision_coverage"] == "all_decided"
    assert report["survey"]["counts"] == {
        "document_match": matches,
        "document_non_match": 3 - matches,
        "needs_review": 0,
        "not_processed": 0,
    }
    assert report["selected_codes"] == ["00000001", "00000002", "00000003"]
    export_cash_run_review(output, tmp_path / "review.json")


@pytest.mark.parametrize("wrong_code", ["00000001", "00000004"])
def test_strict_assembly_rejects_replaced_nonmatch_even_when_totals_agree(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, wrong_code: str
) -> None:
    data = _run_inputs(
        tmp_path, monkeypatch, include_review=False, source=ThreeCompanies(), minimum="701"
    )
    path = data.second / "slice.json"
    manifest = json.loads(path.read_text())
    manifest["companies"][0]["corp_code"] = wrong_code
    path.write_text(json.dumps(manifest))
    with pytest.raises(ValueError, match="cash_assembly_roster_company_mismatch"):
        _assemble_complete(data, tmp_path / "strict")
    assert not (tmp_path / "strict").exists()


@pytest.mark.parametrize("change", ["newer", "correction", "ambiguous", "duplicate"])
def test_strict_assembly_replays_the_latest_filing_group_even_for_nonmatches(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, change: str
) -> None:
    data = _run_inputs(
        tmp_path, monkeypatch, include_review=False, source=ThreeCompanies(), minimum="701"
    )
    path = data.second / "slice.json"
    manifest = json.loads(path.read_bytes())
    result = manifest["companies"][0]["query_result"]
    if change == "duplicate":
        result["input_archives"] *= 2
    else:
        progress_path = data.second / "progress.json"
        progress = json.loads(progress_path.read_bytes())
        request = progress["requests"][0]
        page_path = data.second / request["file"]
        page = json.loads(page_path.read_bytes())
        row = page["list"][0]
        if change == "ambiguous":
            row["rm"] = "정"
        else:
            title = (
                f"분기보고서 ({data.execution_date.year}.03)"
                if change == "newer"
                else "[기재정정]" + row["report_nm"]
            )
            page["list"].append(dict(row, rcept_no="20260301001234", report_nm=title))
            page["total_count"] = 2
        payload = json.dumps(page).encode()
        page_path.write_bytes(payload)
        digest = hashlib.sha256(payload).hexdigest()
        request.update(bytes=len(payload), sha256=digest)
        progress_path.write_text(json.dumps(progress))
        result["history"]["response_sha256"] = [digest]
    path.write_text(json.dumps(manifest))
    with pytest.raises(ValueError, match="cash_assembly_latest_selection_mismatch"):
        _assemble_complete(data, tmp_path / "strict")
    assert not (tmp_path / "strict").exists()


@pytest.mark.parametrize("change", ["skipped_profile", "wrong_stock"])
def test_assembly_checks_the_pinned_roster_against_the_raw_registry(
    inputs: _Inputs, tmp_path: Path, change: str
) -> None:
    registrations = list(REGISTRATIONS)
    if change == "skipped_profile":
        registrations.append(("00000004", "400004", "20261124"))
    else:
        registrations[0] = ("00000001", "400004", "20261124")
    payload = archive(registrations)
    digest = hashlib.sha256(payload).hexdigest()
    progress_path = inputs.root / "progress.json"
    progress = json.loads(progress_path.read_bytes())
    record = progress["requests"][0]
    (inputs.root / record["file"]).write_bytes(payload)
    record.update(bytes=len(payload), sha256=digest)
    progress_path.write_text(json.dumps(progress))
    checkpoint_path = inputs.root / "checkpoint/checkpoint.json"
    checkpoint = json.loads(checkpoint_path.read_bytes())
    checkpoint["universe"]["registry_sha256"] = digest
    checkpoint_path.write_text(json.dumps(checkpoint))
    pin = hashlib.sha256(checkpoint_path.read_bytes()).hexdigest()
    report_path = inputs.root / "report.json"
    report = json.loads(report_path.read_bytes())
    report["survey"]["universe"]["registry_sha256"] = digest
    report["checkpoint"]["sha256"] = pin
    report_path.write_text(json.dumps(report))
    with pytest.raises(ValueError, match="cash_assembly_registry_coverage_mismatch"):
        assemble_cash_evaluation(inputs.root, pin, inputs.history_start, (), tmp_path / "rejected")
    assert not (tmp_path / "rejected").exists()


@pytest.mark.parametrize("change", ["missing", "duplicate", "wrong_name"])
def test_strict_assembly_rechecks_the_final_workbook_before_publication(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, change: str
) -> None:
    data = _run_inputs(tmp_path, monkeypatch, include_review=False, source=ThreeCompanies())

    def save_changed(book: Workbook, sheet: Worksheet, output: Path, *, wrap_header: bool) -> None:
        if change == "missing":
            sheet.delete_rows(5)
        elif change == "duplicate":
            # The companies share a name and amount. Their receipt numbers differ.
            sheet["B5"].comment = copy(sheet["B3"].comment)
        else:
            sheet["A5"] = "명부에 없는 법인"
        _save_cash_sheet(book, sheet, output, wrap_header=wrap_header)

    monkeypatch.setattr(assembly, "_save_cash_sheet", save_changed)
    with pytest.raises(ValueError, match="workbook_mismatch"):
        _assemble_complete(data, tmp_path / "strict")
    assert not (tmp_path / "strict").exists()


def test_assembled_workbook_keeps_requested_review_for_remaining_or_held_companies(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    data = _run_inputs(tmp_path, monkeypatch, include_review=True)
    for parts, status in [((data.first,), "미처리"), ((data.first, data.second), "확인 필요")]:
        output = tmp_path / status
        assemble_cash_evaluation(data.root, data.pin, data.history_start, parts, output)
        survey = json.loads((output / "report.json").read_text())["survey"]
        assert survey["include_review_requested"] is True
        book = load_workbook(output / "matches.xlsx")
        try:
            assert book.sheetnames == ["현금 조건 조회", "확인 내역"]
            review = book["확인 내역"]
            assert review.max_row == 3
            assert review["A3"].value == survey["companies"][2]["current_name"]
            assert review["B3"].value == status
            assert review["C3"].value
        finally:
            book.close()


@pytest.mark.parametrize("assembled", [False, True])
def test_saved_review_rejects_missing_or_changed_review_rows(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, assembled: bool
) -> None:
    data = _run_inputs(tmp_path, monkeypatch, include_review=True)
    folder = data.root
    if assembled:
        folder = tmp_path / "combined"
        assemble_cash_evaluation(
            data.root, data.pin, data.history_start, (data.first, data.second), folder
        )
    export_cash_run_review(folder, tmp_path / "before.json")
    path = folder / "matches.xlsx"
    book = load_workbook(path)
    try:
        sheet = book["확인 내역"]
        if assembled:
            sheet["C3"] = "미충족"
        else:
            sheet.delete_rows(3)
        book.save(path)
    finally:
        book.close()
    with pytest.raises(ValueError, match="workbook_mismatch"):
        export_cash_run_review(folder, tmp_path / "after.json")


@pytest.mark.parametrize("change", ["amount", "unit", "date", "locator", "translation"])
def test_assembly_replays_balance_even_if_report_and_workbook_agree(
    inputs: _Inputs, tmp_path: Path, change: str
) -> None:
    # The synthetic archive has 700 won in the current balance sheet, with no FX conversion.
    path = inputs.root / "report.json"
    report = json.loads(path.read_text())
    row = report["survey"]["companies"][0]["query_result"]["selected_report"]
    workbook = inputs.root / "matches.xlsx"
    book = load_workbook(workbook)
    try:
        sheet = book["현금 조건 조회"]
        note = sheet["B3"].comment
        if change == "amount":
            row.update(raw_amount="900", amount_krw="900")
            sheet["B3"] = 0.000009
            note.text = note.text.replace("700", "900")
        elif change == "unit":
            row.update(raw_amount="0.7", unit="천원")
            note.text = note.text.replace("숫자: 700", "숫자: 0.7").replace(
                "단위: 원", "단위: 천원"
            )
        elif change == "date":
            # The source always reports last December. The execution day is in the window
            # and never equals the source date, including runs on January 1 and December 31.
            row.update(actual_as_of=inputs.execution_date.isoformat(), is_prior=False)
            basis = sheet["C3"].value[10:].removesuffix(" · 이전 자료")
            sheet["C3"] = row["actual_as_of"].replace("-", ".") + basis
        elif change == "locator":
            row["locator"] += "/another_cell"
        else:
            row["issuer_krw_translation"] = {"original_amount": "100"}
            sheet["C3"] = sheet["C3"].value + " · 공시 원화 참고표"
        book.save(workbook)
    finally:
        book.close()
    path.write_text(json.dumps(report))
    with pytest.raises(ValueError, match="cash_assembly_confirmed_source_statement_mismatch"):
        assemble_cash_evaluation(
            inputs.root, inputs.pin, inputs.history_start, (), tmp_path / "rejected"
        )
    assert not (tmp_path / "rejected").exists()


@pytest.mark.parametrize("change", ["wrong_unit", "duplicate_amount", "extra_digit"])
def test_rejects_inconsistent_worksheet_source_notes(
    inputs: _Inputs, tmp_path: Path, change: str
) -> None:
    path = inputs.root / "matches.xlsx"
    book = load_workbook(path)
    try:
        note = book["현금 조건 조회"]["B3"].comment
        if change == "wrong_unit":
            note.text = note.text.replace("적용 단위: 원", "적용 단위: 천원")
        elif change == "duplicate_amount":
            note.text += "\n정확한 원화 금액: 900원"
        else:
            note.text = note.text.replace("\n표시는", "0\n표시는")
        book.save(path)
    finally:
        book.close()
    with pytest.raises(ValueError, match="workbook_mismatch"):
        assemble_cash_evaluation(
            inputs.root, inputs.pin, inputs.history_start, (), tmp_path / "rejected"
        )
    with pytest.raises(ValueError, match="workbook_mismatch"):
        export_cash_run_review(inputs.root, tmp_path / "rejected.json")


@pytest.mark.parametrize("change", ["number_format", "link", "counts", "source", "minimum"])
def test_saved_review_cannot_certify_a_misleading_workbook(
    inputs: _Inputs, tmp_path: Path, change: str
) -> None:
    if change in ("source", "minimum"):
        source = inputs.root / "report.json"
        report = json.loads(source.read_text())
        row = report["survey"]["companies"][0]["query_result"]["selected_report"]
        if change == "source":
            row["source_url"] = "https://dart.fss.or.kr/dsaf001/main.do?rcpNo=20010101000000"
        else:
            row["minimum_krw"] = "900"
        source.write_text(json.dumps(report))
    else:
        path = inputs.root / "matches.xlsx"
        book = load_workbook(path)
        try:
            sheet = book["현금 조건 조회"]
            if change == "number_format":
                sheet["B3"].number_format = '"1원"'
            elif change == "link":
                sheet["B3"].hyperlink = "https://dart.fss.or.kr/"
            else:
                sheet["A1"].value += " · 충족 0"
            book.save(path)
        finally:
            book.close()
    with pytest.raises(ValueError, match="mismatch"):
        export_cash_run_review(inputs.root, tmp_path / "rejected.json")


def test_joins_exact_company_prefix_and_keeps_workbook_evidence(
    inputs: _Inputs, tmp_path: Path
) -> None:
    partial_path = tmp_path / "partial"
    assemble_cash_evaluation(
        inputs.root, inputs.pin, inputs.history_start, (inputs.first,), partial_path
    )
    partial = json.loads((partial_path / "report.json").read_text())
    assert partial["assembly"]["decision_coverage"] == "partial"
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
    assert report["assembly"]["decision_coverage"] == "partial"
    assert report["selected_codes"] == ["00000001", "00000002", "00000003"]
    assert report["survey"]["all_targets_processed"] is True
    assert report["survey"]["all_values_verified"] is False
    assert report["survey"]["counts"] == {
        "document_match": 2,
        "document_non_match": 0,
        "needs_review": 1,
        "not_processed": 0,
    }
    listing_windows = len(month_windows(inputs.history_start, inputs.execution_date))
    assert report["api_requests"] == 4 + listing_windows + 1 + 2 + 1
    book = load_workbook(final / "matches.xlsx")
    worker_book = load_workbook(inputs.first / "batches/000001/matches.xlsx")
    try:
        assert book.sheetnames == ["현금 조건 조회"]
        sheet = book["현금 조건 조회"]
        worker = worker_book["현금 조건 조회"]
        assert (sheet.max_row, sheet.max_column) == (4, 3)
        assert sheet["A3"].hyperlink is None
        assert "근거 위치 확인 필요" in sheet["B3"].comment.text
        assert urlsplit(sheet["A4"].hyperlink.target).fragment == ":~:text=700"
        assert sheet["A4"].hyperlink.target == worker["A3"].hyperlink.target
        link = report["survey"]["companies"][1]["query_result"]["selected_report"]["table_link"]
        assert link["amount_highlight"]["url"] == sheet["A4"].hyperlink.target
        assert sheet["B4"].value == worker["B3"].value
        assert sheet["B4"].comment.text == worker["B3"].comment.text
        assert sheet["C4"].value == worker["C3"].value
        assert sheet.freeze_panes == "A3" and sheet["A4"].font.sz == 10
        assert sheet["A4"].alignment.horizontal == "left"
    finally:
        book.close()
        worker_book.close()

    review = json.loads((final / "cash-review.json").read_text())
    assert review["schema"] == "cash-run-review-v1"
    assert review["workbook_binding"] == "same_output"
    for label, path in (("source_report", "report.json"), ("workbook", "matches.xlsx")):
        original = (final / path).read_bytes()
        assert review[label] == {
            "bytes": len(original),
            "sha256": hashlib.sha256(original).hexdigest(),
        }
    assert review["survey"]["counts"] == report["survey"]["counts"]
    assert (
        review["survey"]["companies"][2]["review_reason"]
        == "no_periodic_sources_in_captured_history"
    )
    assert review["survey"]["companies"][1]["query_result"]["selected_report"]["table_link"] == {
        key: link[key] for key in ("status", "url", "amount_highlight")
    }
    assert "requests" not in review and "assembly" not in review

    archived = tmp_path / "archived-review.json"
    export_cash_run_review(final, archived)
    assert json.loads(archived.read_text()) == {**review, "workbook_binding": "matching_rows"}
    with pytest.raises(FileExistsError):
        export_cash_run_review(final, archived)
    assert json.loads(archived.read_text())["workbook_binding"] == "matching_rows"

    source_path = final / "report.json"
    report["survey"]["counts"]["extra"] = {"raw_error": "unused private text"}
    source_path.write_text(json.dumps(report))
    projected = tmp_path / "projected-review.json"
    export_cash_run_review(final, projected)
    assert "unused private text" not in projected.read_text()
    report["survey"]["companies"][2]["reason"] = (
        "source_incomplete:기간 설명과 금액 열의 대응이 모호합니다"
    )
    source_path.write_text(json.dumps(report))
    period_review = tmp_path / "period-review.json"
    export_cash_run_review(final, period_review)
    assert (
        json.loads(period_review.read_text())["survey"]["companies"][2]["review_reason"]
        == "cash_column_unresolved"
    )
    report["intake"] = {"source": {"raw_error": "unused private text"}, "conditions": {}}
    source_path.write_text(json.dumps(report))
    rejected = tmp_path / "invalid-review.json"
    with pytest.raises(ValueError, match="cash_review_scalar_required"):
        export_cash_run_review(final, rejected)
    assert not rejected.exists()


def test_exports_runner_report_but_rejects_replacing_its_workbook(
    inputs: _Inputs, tmp_path: Path
) -> None:
    review = tmp_path / "runner-review.json"
    export_cash_run_review(inputs.root, review)
    assert json.loads(review.read_text())["workbook_binding"] == "matching_rows"

    assembled = tmp_path / "complete"
    assemble_cash_evaluation(
        inputs.root, inputs.pin, inputs.history_start, (inputs.first, inputs.second), assembled
    )
    shutil.copyfile(assembled / "matches.xlsx", inputs.root / "matches.xlsx")
    rejected = tmp_path / "mismatched-review.json"
    with pytest.raises(ValueError, match="workbook.*mismatch"):
        export_cash_run_review(inputs.root, rejected)
    assert not rejected.exists()


def test_cash_review_export_loads_without_assembly_or_checkpoint() -> None:
    root = ROOT
    program = """
import sys
from scripts.export_cash_run_review import main

assert callable(main)
assert "scripts.assemble_cash_evaluation" not in sys.modules
assert "dartness.cash.checkpoint" not in sys.modules
"""
    subprocess.run(
        [sys.executable, "-B", "-c", program],
        cwd=root,
        env={**os.environ, "PYTHONPATH": str(root / "src")},
        check=True,
    )


def _change_batch_evidence(inputs: _Inputs, *, legacy: bool, forged: bool = False) -> str:
    manifest_path = inputs.first / "slice.json"
    manifest = json.loads(manifest_path.read_text())
    table = manifest["companies"][0]["query_result"]["selected_report"]["table_link"]
    canonical = table["url"]
    assert isinstance(canonical, str)
    if legacy:
        del table["amount_highlight"]
    if forged:
        table["amount_highlight"] = {"text": "600", "unit": "원", "url": canonical + "#:~:text=600"}
    workbook = inputs.first / "batches/000001/matches.xlsx"
    book = load_workbook(workbook)
    try:
        sheet = book["현금 조건 조회"]
        sheet["A3"].hyperlink.target = table["amount_highlight"]["url"] if forged else canonical
        if legacy:
            note = sheet["B3"].comment
            note.text = note.text.replace(
                "법인명 링크: 재무상태표에서 검증한 원문 금액을 강조합니다.\n",
                "법인명 링크: 금액·기준일·단위를 대조한 재무상태표 구간입니다.\n",
            )
        book.save(workbook)
    finally:
        book.close()
    manifest["batches"][0]["workbook_sha256"] = hashlib.sha256(workbook.read_bytes()).hexdigest()
    manifest_path.write_text(json.dumps(manifest))
    return canonical


@pytest.mark.parametrize(
    ("forged", "reason"),
    [(False, "batch_or_workbook_mismatch"), (True, "viewer_evidence_mismatch")],
)
def test_rejects_stripped_or_forged_precise_evidence_even_with_new_workbook_hash(
    inputs: _Inputs, tmp_path: Path, forged: bool, reason: str
) -> None:
    _change_batch_evidence(inputs, legacy=False, forged=forged)
    output = tmp_path / "rejected"
    with pytest.raises(ValueError, match=reason):
        assemble_cash_evaluation(
            inputs.root, inputs.pin, inputs.history_start, (inputs.first,), output
        )
    assert not output.exists()


def test_replays_legacy_table_to_recover_same_precise_link_in_report_and_workbook(
    inputs: _Inputs, tmp_path: Path
) -> None:
    canonical = _change_batch_evidence(inputs, legacy=True)
    output = tmp_path / "replayed"
    assemble_cash_evaluation(inputs.root, inputs.pin, inputs.history_start, (inputs.first,), output)
    expected = canonical + "#:~:text=700"
    book = load_workbook(output / "matches.xlsx")
    try:
        assert book["현금 조건 조회"]["A4"].hyperlink.target == expected
        assert "원문 금액을 강조합니다" in book["현금 조건 조회"]["B4"].comment.text
    finally:
        book.close()
    report = json.loads((output / "report.json").read_text())
    table = report["survey"]["companies"][1]["query_result"]["selected_report"]["table_link"]
    assert table["url"] == canonical
    assert table["amount_highlight"] == {"text": "700", "unit": "원", "url": expected}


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
            inputs.root, inputs.pin, inputs.history_start + timedelta(days=1), (), output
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


@pytest.mark.parametrize("change", ["missing", "reason"])
def test_reject_altered_batch_review_even_when_its_file_hash_was_updated(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, change: str
) -> None:
    data = _run_inputs(tmp_path, monkeypatch, include_review=True)
    slice_file = data.second / "slice.json"
    manifest = json.loads(slice_file.read_bytes())
    batch = manifest["batches"][0]
    path = data.second / batch["workbook_file"]
    book = load_workbook(path)
    try:
        review = book["확인 내역"]
        # Two firms outside this batch, followed by the firm with no filing.
        assert review.max_row == 5
        if change == "reason":
            review["C5"] = "금액 기준 미달"
        else:
            review.delete_rows(3)
        book.save(path)
    finally:
        book.close()
    batch["workbook_sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
    slice_file.write_text(json.dumps(manifest))
    with pytest.raises(ValueError, match="workbook_mismatch"):
        assemble_cash_evaluation(
            data.root, data.pin, data.history_start, (data.first, data.second), tmp_path / "wrong"
        )
    assert not (tmp_path / "wrong").exists()
