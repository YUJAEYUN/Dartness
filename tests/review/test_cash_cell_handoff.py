"""Offline cell handoff integration; modified source and synthetic responses, not model accuracy."""

import json
from dataclasses import replace
from decimal import Decimal
from pathlib import Path
from typing import Literal, Never

import pytest
from openpyxl import load_workbook

from dartness import cash_report
from dartness.cash.contract import CashNeedsReview, CashTableIssue
from dartness.disclosures.section import find_balance_section
from dartness.review.cash_cell_handoff import prepare_cell_handoff, verify_cell_handoff
from dartness.subagent_handoff import RecordedSubagents
from tests.cash.verification.test_cash_cell_review import HTML, archive_for, choose, prepared
from tests.cash.workflows.test_cash_report import ARCHIVE, NOW, QUERY, D, main_bytes


@pytest.mark.parametrize("kind", ["chunk", "index", "pin", "symlink", "extra"])
def test_cell_packet_cannot_accept_incomplete_changed_or_rebound_delivery(
    tmp_path: Path, kind: str
) -> None:
    task, _, _ = prepared()
    folder = tmp_path / "packet"
    prepare_cell_handoff(task, folder)
    assert verify_cell_handoff(folder, task.fingerprint).to_dict() == task.to_dict()
    pin = task.fingerprint
    if kind == "chunk":
        p = folder / "source/0000.txt"
        p.write_text(p.read_text() + "changed")
    if kind == "index":
        (folder / "reviewer-index.json").write_text("{}")
    if kind == "pin":
        pin = "0" * 64
    if kind == "symlink":
        p = folder / "nodes/0000.txt"
        target = tmp_path / "other.txt"
        target.write_text(p.read_text())
        p.unlink()
        p.symlink_to(target)
    if kind == "extra":
        (folder / "source/9999.txt").write_text("extra")
    with pytest.raises(ValueError):
        verify_cell_handoff(folder, pin)


def invoke(monkeypatch: pytest.MonkeyPatch, archive: Path, output: Path, extra: list[str]) -> int:
    monkeypatch.setattr(
        "sys.argv",
        [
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
            D.filed_on.isoformat(),
            "--as-of",
            QUERY.as_of.isoformat(),
            "--basis",
            "individual",
            "--minimum-krw",
            "50000000000",
            "--checked-at",
            NOW.isoformat(),
            "--output",
            str(output),
            *extra,
        ],
    )
    return cash_report.main()


def test_cli_prepare_then_replay_to_json_and_customer_workbook(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def forbidden(*args: object, **kwargs: object) -> bytes:
        pytest.fail("saved cell review must make no web/model/API calls")

    monkeypatch.setattr(cash_report, "fetch_dart_viewer", forbidden)
    archive = tmp_path / "source.zip"
    archive.write_bytes(archive_for())
    packet = tmp_path / "packet"
    before = tmp_path / "before.json"
    assert invoke(monkeypatch, archive, before, ["--prepare-cell-review", str(packet)]) == 2
    pin = json.loads(before.read_text())["cell_review_execution"]["task_sha256"]
    task = verify_cell_handoff(packet, pin)
    records = RecordedSubagents(
        task.fingerprint, choose(task, "proposer"), choose(task, "reviewer")
    )
    responses = tmp_path / "responses.json"
    responses.write_text(json.dumps(records.to_dict()))
    output = tmp_path / "after.json"
    assert invoke(monkeypatch, archive, output, ["--recorded-cell-review", str(responses)]) == 0
    data = json.loads(output.read_text())
    assert (
        Decimal(data["amount_krw"]) == Decimal("50000000000") and data["status"] == "document_match"
    )
    assert data["cell_review_audit"]["reason"] == "cell_checks_passed"
    assert data["cell_review_execution"]["model_calls"] == 0
    assert data["table_link"]["status"] == "unverified"
    sheet = load_workbook(output.with_suffix(".xlsx")).active
    assert sheet is not None and sheet.max_column == 3
    assert sheet["B3"].value == 500
    assert sheet["A3"].alignment.horizontal == "left" and sheet["A3"].font.sz == 10


def test_readable_source_needs_no_packet_or_external_lookup(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    archive = tmp_path / "source.zip"
    archive.write_bytes(ARCHIVE)
    packet = tmp_path / "packet"
    output = tmp_path / "report.json"
    assert invoke(monkeypatch, archive, output, ["--prepare-cell-review", str(packet)]) == 0
    data = json.loads(output.read_text())
    assert data["cell_review_execution"]["task_prepared"] is False
    assert not packet.exists() and "cell_review_audit" not in data


def test_cli_rejects_output_inside_packet_before_creating_files(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    archive = tmp_path / "source.zip"
    archive.write_bytes(archive_for())
    packet = tmp_path / "packet"
    with pytest.raises(SystemExit):
        invoke(monkeypatch, archive, packet / "result.json", ["--prepare-cell-review", str(packet)])
    assert not packet.exists()


def test_recursive_packet_json_is_a_validation_failure(tmp_path: Path) -> None:
    task, _, _ = prepared()
    folder = tmp_path / "packet"
    prepare_cell_handoff(task, folder)
    (folder / "task.json").write_text("[" * 4000 + "0" + "]" * 4000)
    with pytest.raises(ValueError):
        verify_cell_handoff(folder, task.fingerprint)


def test_cell_prepare_accepts_native_quarter_without_an_api_request(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from tests.cash.workflows.test_latest_cash import synthetic

    source = synthetic(True)
    archive = tmp_path / "quarter.zip"
    archive.write_bytes(source.archive)
    packet = tmp_path / "packet"
    output = tmp_path / "quarter.json"
    assert (
        invoke(
            monkeypatch,
            archive,
            output,
            [
                "--prepare-cell-review",
                str(packet),
                "--report-code",
                "11013",
                "--corp-code",
                source.disclosure.corp_code,
                "--receipt",
                source.disclosure.receipt,
                "--published-on",
                source.disclosure.filed_on.isoformat(),
                "--as-of",
                "2026-09-30",
                "--basis",
                "separate",
            ],
        )
        == 0
    )
    data = json.loads(output.read_text())
    assert data["status"] == "document_non_match"
    assert data["actual_as_of"] == "2026-09-30"
    assert data["cell_review_execution"]["task_prepared"] is False
    assert not packet.exists()


@pytest.mark.parametrize("kind", ["tagged_balance", "own_statement", "cash_flow"])
def test_ineligible_source_skips_cell_reviewer_and_packet(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    kind: Literal["tagged_balance", "own_statement", "cash_flow"],
) -> None:
    def forbidden(*args: object, **kwargs: object) -> Never:
        pytest.fail("ineligible source must not reach a cell reviewer")

    section = find_balance_section(main_bytes(), D.corp_code, "individual")
    if kind == "tagged_balance":
        # Keep the group's separate tag but contradict the title outside the table.
        source = archive_for(section.text.replace("<TABLE ", "<P>연결재무상태표</P><TABLE ", 1))
    else:
        # Isolate the kind check without inventing new filing formats.
        source = ARCHIVE
        monkeypatch.setattr(
            "dartness.cash.workflows.report.find_cash_source",
            lambda *args, **kwargs: replace(section, kind=kind),
        )

    result = cash_report.inspect_cash_report(
        D, QUERY, "individual", Decimal(0), source, NOW, cell_reviewer=forbidden
    )
    assert isinstance(result.value, CashNeedsReview)
    assert result.value.reason == "extraction_failed"
    if kind == "tagged_balance":
        assert result.value.table_issue == CashTableIssue.CONFLICT
    assert result.cell_review_audit is None

    archive = tmp_path / "source.zip"
    archive.write_bytes(source)
    packet = tmp_path / "packet"
    output = tmp_path / "report.json"
    assert invoke(monkeypatch, archive, output, ["--prepare-cell-review", str(packet)]) == 2
    data = json.loads(output.read_text())
    assert data["failure"] == "extraction_failed" and data["amount_krw"] is None
    assert data["cell_review_execution"]["task_prepared"] is False
    assert data["cell_review_execution"]["task_sha256"] is None
    assert not packet.exists()


@pytest.mark.parametrize(
    "changed",
    [
        HTML.replace("재무상태표", "연결재무상태표"),
        HTML.replace("</TABLE-GROUP>", "<P>연결재무상태표</P></TABLE-GROUP>"),
        HTML.replace('rowspan="2"', 'rowspan="0"'),
    ],
)
def test_bad_merged_group_keeps_original_hold_without_handoff(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, changed: str
) -> None:
    def forbidden(*args: object, **kwargs: object) -> Never:
        pytest.fail("a contradictory or invalid merged table cannot be sent for review")

    source = archive_for(changed)
    result = cash_report.inspect_cash_report(
        D, QUERY, "individual", Decimal(0), source, NOW, cell_reviewer=forbidden
    )
    assert isinstance(result.value, CashNeedsReview)
    assert result.value.reason == "extraction_failed"
    assert result.failure is None and result.cell_review_audit is None

    archive = tmp_path / "source.zip"
    archive.write_bytes(source)
    packet = tmp_path / "packet"
    output = tmp_path / "report.json"
    assert invoke(monkeypatch, archive, output, ["--prepare-cell-review", str(packet)]) == 2
    data = json.loads(output.read_text())
    assert data["failure"] == "extraction_failed" and data["amount_krw"] is None
    assert data["cell_review_execution"]["task_prepared"] is False
    assert not packet.exists()
