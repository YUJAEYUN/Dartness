"""Handoff and untrusted result tests; these do not invoke or simulate model accuracy."""

import json
from dataclasses import replace
from pathlib import Path

import pytest
from test_interpretation import response, task

from dartness.interpretation import AgentRun, review_interpretation
from dartness.subagent_handoff import RecordedSubagents, load_task, main, prepare_handoff


def test_packet_roundtrip_and_blind_role_inputs(tmp_path: Path) -> None:
    t = task()
    directory = tmp_path / "packet"
    prepare_handoff(t, directory)
    assert load_task((directory / "task.json").read_text()) == t
    proposer = json.loads((directory / "proposer.json").read_text())
    reviewer = json.loads((directory / "reviewer.json").read_text())
    assert proposer["task"] == reviewer["task"] == t.to_dict()
    assert proposer["task_sha256"] == reviewer["task_sha256"] == t.fingerprint
    assert proposer["role"] == "proposer" and reviewer["role"] == "reviewer"
    assert set(reviewer) == {"role", "instructions", "task_sha256", "task"}
    with pytest.raises(FileExistsError):
        prepare_handoff(t, directory)


@pytest.mark.parametrize(
    "change",
    [
        {"source_characters": True},
        {"source_characters": 1},
        {"amount_krw": "1"},
        {"context": []},
        {"question": 1},
        {"context": {"corp_code": 123}},
    ],
)
def test_task_metadata_is_not_coerced(change: dict[str, object]) -> None:
    value = task().to_dict()
    value.update(change)
    with pytest.raises(ValueError):
        load_task(json.dumps(value))


@pytest.mark.parametrize(
    "raw", ['{"query_type":"cash","query_type":"cash"}', "[" * 16000 + "]" * 16000]
)
def test_duplicate_and_deep_json_are_rejected(raw: str) -> None:
    with pytest.raises(ValueError):
        load_task(raw)


def test_actual_native_paths_are_host_metadata_not_model_response() -> None:
    t = task()
    runs = RecordedSubagents(
        t.fingerprint,
        AgentRun("/root/native_proposer", response(t), "codex"),
        AgentRun("/root/native_reviewer", response(t), "codex"),
    )
    audit = review_interpretation(t, runs)
    assert audit.selection is not None
    assert audit.runs[0].session_id == "/root/native_proposer"
    changed = replace(t, question="different request")
    assert review_interpretation(changed, runs).reason == "proposer_execution_output_invalid"
    same = replace(runs, reviewer=runs.proposer)
    assert review_interpretation(t, same).reason == "review_session_reused"


def test_cli_review_reports_scope_and_refuses_overwrite(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    t = task()
    prepare_handoff(t, tmp_path / "packet")
    for role in ("proposer", "reviewer"):
        (tmp_path / f"{role}.json").write_text(response(t))
    output = tmp_path / "audit.json"
    command = [
        "handoff",
        "review",
        "--task",
        str(tmp_path / "packet/task.json"),
        "--proposer-response",
        str(tmp_path / "proposer.json"),
        "--proposer-session",
        "/root/a",
        "--reviewer-response",
        str(tmp_path / "reviewer.json"),
        "--reviewer-session",
        "/root/b",
        "--host",
        "codex",
        "--output",
        str(output),
    ]
    monkeypatch.setattr("sys.argv", command)
    assert main() == 0
    value = json.loads(output.read_text())
    assert value["audit"]["status"] == "grounded_selection"
    assert value["tool_permission_isolation"] == "not_attested"
    assert value["financial_validation"] == "not_performed_by_handoff"
    with pytest.raises(SystemExit) as error:
        main()
    assert error.value.code == 2


def test_cli_invalid_model_response_is_held_without_financial_result(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    t = task()
    prepare_handoff(t, tmp_path / "packet")
    (tmp_path / "response.json").write_text(response(t, amount_krw="50000000000"))
    output = tmp_path / "audit.json"
    monkeypatch.setattr(
        "sys.argv",
        [
            "handoff",
            "review",
            "--task",
            str(tmp_path / "packet/task.json"),
            "--proposer-response",
            str(tmp_path / "response.json"),
            "--proposer-session",
            "/root/a",
            "--reviewer-response",
            str(tmp_path / "response.json"),
            "--reviewer-session",
            "/root/b",
            "--host",
            "codex",
            "--output",
            str(output),
        ],
    )
    assert main() == 1
    result = json.loads(output.read_text())
    assert result["audit"]["selection"] is None
    assert result["audit"]["reason"] == "proposer_response_fields"
    assert "amount_krw" not in result


def test_saved_native_responses_replay_against_original_development_source() -> None:
    import hashlib
    from decimal import Decimal

    from test_cash_report import NOW, QUERY, D, main_bytes

    from dartness.cash_contract import CashEvidence, CashValue
    from dartness.cash_interpretation import cash_interpretation_task
    from dartness.cash_table import extract_cash_table
    from dartness.report_section import find_balance_section

    document = main_bytes()
    section = find_balance_section(document, D.corp_code, "individual")
    evidence = CashEvidence(
        D.source_url,
        hashlib.sha256(document).hexdigest(),
        section.locator,
        "replay of recorded native development handoff",
        D.receipt,
    )
    t = cash_interpretation_task(QUERY, "individual", evidence, section)
    record = json.loads(Path("docs/evidence/native-subagents-20261201.json").read_text())
    runs: list[AgentRun] = []
    for role, receipt in zip(("proposer", "reviewer"), record["audit"]["runs"], strict=True):
        raw = Path(f"docs/evidence/native-subagents-20261201-{role}.json").read_text()
        assert hashlib.sha256(raw.encode()).hexdigest() == receipt["response_sha256"]
        runs.append(AgentRun(receipt["session_id"], raw, receipt["provider"]))
    audit = review_interpretation(t, RecordedSubagents(t.fingerprint, runs[0], runs[1]))
    assert audit.task_sha256 == record["task_sha256"]
    assert audit.selection == (0, len(section.text))
    a, b = audit.selection
    value = extract_cash_table(QUERY, section.text[a:b], "individual", evidence, NOW)
    assert isinstance(value, CashValue)
    # Existing source answer; recorded model responses are not the financial oracle.
    assert value.amount_krw == Decimal("43972786132")
