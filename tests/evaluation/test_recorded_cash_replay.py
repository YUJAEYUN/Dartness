"""Replay plumbing with synthetic sessions and modified real-dev source, not model evaluation."""

import json
import sys
from dataclasses import replace
from decimal import Decimal
from pathlib import Path

import pytest
from openpyxl import load_workbook

from dartness.cash.contract import CashQuery
from dartness.cash_report import inspect_cash_report, main
from dartness.review.interpretation import AgentRole, AgentRun, InterpretationTask
from dartness.subagent_handoff import (
    RecordedSubagents,
    load_recorded_subagents,
    read_recorded_subagents,
)
from tests.cash.test_cash_workbook import cli_args
from tests.cash.verification.test_cash_interpretation import (
    choose_original_tables,
    modified_archive,
)
from tests.cash.workflows.test_cash_report import ARCHIVE, NOW, QUERY, D


def records(archive: bytes, query: CashQuery = QUERY) -> RecordedSubagents:
    tasks: list[InterpretationTask] = []
    runs: dict[AgentRole, AgentRun] = {}

    def capture(task: InterpretationTask, role: AgentRole) -> AgentRun:
        tasks.append(task)
        runs[role] = choose_original_tables(task, role)
        return runs[role]

    inspect_cash_report(
        D, query, "individual", Decimal("40000000000"), archive, NOW, interpreter=capture
    )
    assert len(tasks) == 2
    return RecordedSubagents(tasks[0].fingerprint, runs["proposer"], runs["reviewer"])


def replay_args(tmp_path: Path, archive: bytes, pair: RecordedSubagents) -> tuple[list[str], Path]:
    output = tmp_path / "replay.json"
    args = cli_args(tmp_path, output)
    (tmp_path / "source.zip").write_bytes(archive)
    saved = tmp_path / "recorded.json"
    saved.write_text(json.dumps(pair.to_dict()), encoding="utf-8")
    return [*args, "--recorded-interpretation", str(saved)], output


def forbid_network(url: str) -> bytes:
    raise AssertionError("recorded replay must never fetch a viewer or call a model")


def test_envelope_roundtrip_is_not_an_execution_attestation() -> None:
    pair = records(modified_archive())
    assert load_recorded_subagents(json.dumps(pair.to_dict())) == pair
    assert pair.proposer.provider == pair.reviewer.provider == "synthetic"


@pytest.mark.parametrize("kind", ["extra", "type", "hash", "role-extra", "role-type", "large"])
def test_invalid_envelope_is_rejected(kind: str) -> None:
    pair = records(modified_archive()).to_dict()
    if kind == "extra":
        pair["amount_krw"] = "999999999999"
    elif kind == "type":
        pair["format"] = True
    elif kind == "hash":
        pair["task_sha256"] = "unbound"
    elif kind == "role-extra":
        pair["proposer"] = {
            "session_id": "p",
            "provider": "synthetic",
            "response": "{}",
            "match": True,
        }
    elif kind == "role-type":
        pair["reviewer"] = {"session_id": "r", "provider": "synthetic", "response": 5}
    else:
        pair["reviewer"] = {"session_id": "r", "provider": "synthetic", "response": "x" * 65537}
    with pytest.raises(ValueError):
        load_recorded_subagents(json.dumps(pair))


@pytest.mark.parametrize(
    "raw", ['{"format":0,"format":1}', "[" * 16000 + "]" * 16000, "x" * (1024 * 1024 + 1)]
)
def test_duplicate_deep_or_oversized_replay_is_rejected(raw: str) -> None:
    with pytest.raises(ValueError):
        load_recorded_subagents(raw)


def test_symlink_is_not_a_replay_file(tmp_path: Path) -> None:
    source = tmp_path / "data"
    source.write_text(json.dumps(records(modified_archive()).to_dict()))
    link = tmp_path / "link"
    link.symlink_to(source)
    with pytest.raises(ValueError, match="regular_handoff_file"):
        read_recorded_subagents(link)


def test_cli_grounded_replay_writes_existing_cash_answer_and_three_column_excel(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    archive = modified_archive()
    args, output = replay_args(tmp_path, archive, records(archive))
    monkeypatch.setattr(sys, "argv", args)
    monkeypatch.setattr("dartness.cash_report.fetch_dart_viewer", forbid_network)
    assert main() == 0
    data = json.loads(output.read_text())
    sheet = load_workbook(output.with_suffix(".xlsx")).worksheets[0]
    assert data["amount_krw"] == "43972786132"  # Existing pre-fixed source answer.
    assert data["interpretation_audit"]["status"] == "grounded_selection"
    assert data["interpretation_execution"] == {
        "mode": "recorded_response_replay",
        "attempted": True,
        "model_calls": 0,
        "session_identity_origin": "supplied_not_authenticated",
        "tool_permission_isolation": "not_attested",
    }
    assert sheet.max_column == 3 and sheet["A3"].value == "대한약품"
    assert Decimal(str(sheet["B3"].value)) == Decimal("439.72786132")
    assert data["table_link"]["status"] == "verified_table_section"


def test_replay_without_viewer_files_is_offline_and_marks_amount_location(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    archive = modified_archive()
    args, output = replay_args(tmp_path, archive, records(archive))
    before = args[: args.index("--viewer-main")]
    args = [*before, *args[args.index("--recorded-interpretation") :]]
    monkeypatch.setattr(sys, "argv", args)
    monkeypatch.setattr("dartness.cash_report.fetch_dart_viewer", forbid_network)
    assert main() == 0
    data = json.loads(output.read_text())
    assert data["table_link"]["failure"] == "offline_viewer_inputs_unavailable"
    assert data["amount_krw"] == "43972786132"
    sheet = load_workbook(output.with_suffix(".xlsx")).worksheets[0]
    assert sheet["A3"].hyperlink is None
    assert data["source_url"] == D.source_url
    assert "근거 위치 확인 필요" in sheet["B3"].comment.text


def test_code_success_never_consults_recorded_agents(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    args, output = replay_args(tmp_path, ARCHIVE, records(modified_archive()))

    def unused(self: RecordedSubagents, task: InterpretationTask, role: AgentRole) -> AgentRun:
        raise AssertionError("successful deterministic extraction must not consult a model")

    monkeypatch.setattr(RecordedSubagents, "__call__", unused)
    monkeypatch.setattr(sys, "argv", args)
    monkeypatch.setattr("dartness.cash_report.fetch_dart_viewer", forbid_network)
    assert main() == 0
    data = json.loads(output.read_text())
    assert data["amount_krw"] == "43972786132"
    assert "interpretation_audit" not in data
    assert data["interpretation_execution"]["attempted"] is False


@pytest.mark.parametrize("failure", ["binding", "same-session"])
def test_bad_task_or_reused_session_cannot_output_a_company_row(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, failure: str
) -> None:
    archive = modified_archive()
    pair = records(archive)
    pair = (
        replace(pair, task_sha256="0" * 64)
        if failure == "binding"
        else replace(pair, reviewer=replace(pair.reviewer, session_id=pair.proposer.session_id))
    )
    args, output = replay_args(tmp_path, archive, pair)
    monkeypatch.setattr(sys, "argv", args)
    monkeypatch.setattr("dartness.cash_report.fetch_dart_viewer", forbid_network)
    assert main() == 2
    data = json.loads(output.read_text())
    assert data["status"] == "needs_review" and data["amount_krw"] is None
    sheet = load_workbook(output.with_suffix(".xlsx")).worksheets[0]
    assert sheet["B3"].value is None
    assert "대한약품" not in str(sheet["A3"].value)


@pytest.mark.parametrize("missing", ["unit", "period"])
def test_agreement_cannot_fill_missing_unit_or_requested_period(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, missing: str
) -> None:
    from datetime import date

    from dartness.disclosures.section import find_balance_section
    from tests.cash.verification.test_cash_interpretation import EXTRA
    from tests.cash.workflows.test_cash_report import main_bytes, packed

    archive = modified_archive()
    query = QUERY
    if missing == "unit":
        raw = main_bytes()
        section = find_balance_section(raw, D.corp_code, "individual")
        changed = section.text.replace("(단위 : 원)", "(단위 : 미확인)").replace(
            "</TABLE-GROUP>", EXTRA + "</TABLE-GROUP>"
        )
        archive = packed(raw.replace(section.text.encode(), changed.encode()))
    else:
        query = replace(QUERY, as_of=date(2022, 12, 31))
    args, output = replay_args(tmp_path, archive, records(archive, query))
    args[args.index("--as-of") + 1] = query.as_of.isoformat()
    monkeypatch.setattr(sys, "argv", args)
    monkeypatch.setattr("dartness.cash_report.fetch_dart_viewer", forbid_network)
    assert main() == 2
    data = json.loads(output.read_text())
    assert data["interpretation_audit"]["status"] == "grounded_selection"
    assert data["status"] == "needs_review" and data["amount_krw"] is None
    assert load_workbook(output.with_suffix(".xlsx")).worksheets[0]["B3"].value is None


def test_disagreement_stops_before_financial_output(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    archive = modified_archive()
    pair = records(archive)
    changed = json.loads(pair.reviewer.response)
    changed["end"] -= 1
    pair = replace(pair, reviewer=replace(pair.reviewer, response=json.dumps(changed)))
    args, output = replay_args(tmp_path, archive, pair)
    monkeypatch.setattr(sys, "argv", args)
    monkeypatch.setattr("dartness.cash_report.fetch_dart_viewer", forbid_network)
    assert main() == 2
    data = json.loads(output.read_text())
    assert data["amount_krw"] is None and data["status"] == "needs_review"
    assert data["interpretation_execution"]["model_calls"] == 0


def test_malformed_replay_file_creates_no_outputs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    args, output = replay_args(tmp_path, ARCHIVE, records(modified_archive()))
    (tmp_path / "recorded.json").write_text('{"amount_krw":"untrusted"}')
    monkeypatch.setattr(sys, "argv", args)
    monkeypatch.setattr("dartness.cash_report.fetch_dart_viewer", forbid_network)
    with pytest.raises(SystemExit) as error:
        main()
    assert error.value.code == 2
    assert "invalid_recorded_interpretation_input" in capsys.readouterr().err
    assert not output.exists() and not output.with_suffix(".xlsx").exists()


def test_default_cli_does_not_gain_replay_metadata(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    output = tmp_path / "default.json"
    monkeypatch.setattr(sys, "argv", cli_args(tmp_path, output))
    monkeypatch.setattr("dartness.cash_report.fetch_dart_viewer", forbid_network)
    assert main() == 0
    data = json.loads(output.read_text())
    assert data["amount_krw"] == "43972786132"
    assert "interpretation_execution" not in data and "interpretation_audit" not in data
