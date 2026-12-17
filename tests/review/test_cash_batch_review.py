"""Synthetic merged headings and parent runs. No live sessions or financial gold changes."""

import io
import json
from dataclasses import replace
from datetime import timedelta
from pathlib import Path
from zipfile import ZipFile

import pytest

from dartness.cash.workflows import survey
from dartness.cash.workflows.full_evaluation import CashSliceOptions, run_cash_slice
from dartness.cash.workflows.survey import CashSourceFailure, CashSurveySources, query_cash_survey
from dartness.review.cash_cell_handoff import batch_cell_reader
from dartness.review.interpretation import AgentExecutionError, AgentRole, AgentRun
from tests.cash.workflows.test_cash_survey import roster
from tests.cash.workflows.test_latest_cash import CORP, body, history_for, request, synthetic
from tests.cash.workflows.test_latest_cash_cell_review import MINIMUM, sample, selected
from tests.evaluation.test_full_cash_evaluation import NOW, PIN, bound, pinned_setup


def review_case(*, readable: bool = False) -> CashSurveySources:
    filing = synthetic(True) if readable else sample()
    return CashSurveySources(
        "separate",
        history_for((filing.disclosure,)),
        (filing,),
        (body(filing),),
        latest_period_only=True,
    )


@pytest.mark.parametrize("case", ["agree", "same_session", "wrong_period", "timeout", "tamper"])
def test_only_the_failed_table_is_sent_and_every_answer_is_rechecked(
    tmp_path: Path, case: str
) -> None:
    source = review_case()
    original = query_cash_survey(
        request(None),
        roster(),
        "standalone",
        MINIMUM,
        {CORP: source, "00000001": CashSourceFailure("no_data")},
        max_companies=2,
    )
    before = original.to_dict()
    answers = selected(source.reports[0])
    calls: list[str] = []

    def read(index: Path, role: AgentRole, pin: str) -> AgentRun:
        calls.append(role)
        data = json.loads(index.read_text())
        assert data["role"] == role and data["task_sha256"] == pin == answers.task_sha256
        assert "minimum_krw" not in index.read_text()
        run = answers.proposer if role == "proposer" else answers.reviewer
        if case == "same_session":
            return answers.proposer
        if case == "wrong_period":
            response = json.loads(run.response)
            nodes = json.loads((index.parent / "task.json").read_text())["nodes"]
            response["selection"]["value"] = next(n["id"] for n in nodes if n["text"] == "600")
            return replace(run, response=json.dumps(response))
        if case == "timeout" and role == "reviewer":
            raise AgentExecutionError("timeout")
        if case == "tamper" and role == "reviewer":
            (index.parent / "nodes/0000.txt").write_text("changed")
        return run

    checks = survey.review_survey_cells(original, {CORP: source}, batch_cell_reader(tmp_path, read))
    assert calls == ["proposer", "reviewer"]
    assert original.to_dict() == before
    assert len(checks) == 1 and checks[0].company.corp_code == CORP
    checked = checks[0]
    if case == "agree":
        assert checked.status == "document_match"
        assert checked.result is not None and checked.result.report is not None
        report = checked.result.report
        assert report.to_dict()["amount_krw"] == "700"
        assert report.cell_review_audit and report.cell_review_audit.reason == "cell_checks_passed"
        link = report.to_dict()["table_link"]
        assert isinstance(link, dict) and link["status"] == "unverified"
    else:
        assert checked.status == "needs_review"
        if case in ("same_session", "wrong_period"):
            assert checked.result and checked.result.failed_cell_review
            assert checked.result.report is None
        else:
            assert checked.failure == (
                "cell_execution_timeout" if case == "timeout" else "cell_execution_output_invalid"
            )


def test_batch_ignores_readable_and_unbound_sources(tmp_path: Path) -> None:
    def unexpected(index: Path, role: AgentRole, pin: str) -> AgentRun:
        pytest.fail("a readable or unbound case reached a session")

    for readable in (True, False):
        source = review_case(readable=readable)
        initial = query_cash_survey(
            request(None), roster(), "standalone", MINIMUM, {CORP: source}, max_companies=1
        )
        offered = source if readable else replace(source, bodies=())
        assert (
            survey.review_survey_cells(
                initial, {CORP: offered}, batch_cell_reader(tmp_path, unexpected)
            )
            == ()
        )
    assert not list(tmp_path.iterdir())


def _merged_archive(payload: bytes) -> bytes:
    with ZipFile(io.BytesIO(payload)) as archive:
        name = archive.namelist()[0]
        text = archive.read(name).decode()
    merged = text.replace(
        "<TH></TH><TH>제9기</TH>",
        '<TH rowspan="2">과목</TH><TH colspan="2">기간</TH></TR><TR><TH>제9기</TH>',
    )
    assert merged != text
    buffer = io.BytesIO()
    with ZipFile(buffer, "w") as archive:
        archive.writestr(name, merged)
    return buffer.getvalue()


def test_slice_saves_holds_before_review_and_keeps_original_workbook(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    checkpoint = tmp_path / "checkpoint.json"
    execution = bound()
    provider, _ = pinned_setup(monkeypatch, checkpoint, execution)
    provider.payloads["document.xml"] = _merged_archive(provider.payloads["document.xml"])
    artifacts: dict[str, bytes] = {}
    calls: list[str] = []

    def unavailable(index: Path, role: AgentRole, pin: str) -> AgentRun:
        assert json.loads(artifacts["slice.json"])["next_index"] == 2
        assert artifacts["batches/000000/matches.xlsx"]
        calls.append(pin)
        raise AgentExecutionError("unavailable")

    stop = run_cash_slice(
        execution,
        CashSliceOptions(PIN, 0, 1),
        checkpoint,
        fetch=provider.fetch,
        web=provider.web,
        clock=lambda: NOW,
        save=artifacts.__setitem__,
        cell_review=batch_cell_reader(tmp_path, unavailable),
    )
    assert stop is None and len(set(calls)) == len(calls) == 2
    saved = json.loads(artifacts["slice.json"])
    assert saved["counts"]["needs_review"] == 2 and saved["counts"]["document_match"] == 0
    assert saved["api_requests"] == 4 and saved["web_requests"] == 2
    side = json.loads(artifacts["batches/000000/cell-reviews.json"])
    assert side["tool_permission_isolation"] == "not_attested"
    assert [r["corp_code"] for r in side["companies"]] == ["00000001", "00000002"]
    assert all(r["reason"] == "cell_execution_unavailable" for r in side["companies"])


@pytest.mark.parametrize("case", ["abstain", "changed_source", "timeout", "extra_file"])
def test_reviews_use_frozen_input_and_preserve_only_observed_responses(
    case: str, tmp_path: Path
) -> None:
    source = review_case()
    inputs = {CORP: source}
    original = query_cash_survey(
        request(None), roster(), "standalone", MINIMUM, inputs, max_companies=1
    )
    answers = selected(source.reports[0])
    calls: list[str] = []

    def read(index: Path, role: AgentRole, pin: str) -> AgentRun:
        calls.append(role)
        if case == "abstain":
            decision = dict(task_sha256=pin, decision="abstain", selection=None, reason="no label")
            return replace(answers.proposer, response=json.dumps(decision))
        if case == "timeout" and role == "reviewer":
            raise TimeoutError()
        if case == "extra_file":
            (index.parent / "peer-answer.json").write_text("untrusted")
        inputs[CORP] = review_case(readable=True)
        return answers.proposer

    (checked,) = survey.review_survey_cells(original, inputs, batch_cell_reader(tmp_path, read))
    assert checked.status == "needs_review"
    if case in ("abstain", "extra_file"):
        assert calls == ["proposer"]
    if case == "timeout":
        audit = checked.to_dict()["cell_review_audit"]
        assert isinstance(audit, dict) and audit["task_sha256"] == answers.task_sha256
        assert audit["reason"] == "cell_execution_timeout" and len(audit["runs"]) == 1
        assert audit["runs"][0]["role"] == "proposer"


@pytest.mark.parametrize(
    "elapsed, reason",
    [(49, "cash_slice_time_budget"), (12 * 60, "cash_slice_execution_day_boundary")],
)
def test_slice_stops_starting_reviews_after_budget_expires(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, elapsed: int, reason: str
) -> None:
    checkpoint = tmp_path / "checkpoint.json"
    execution = bound()
    provider, _ = pinned_setup(monkeypatch, checkpoint, execution)
    provider.payloads["document.xml"] = _merged_archive(provider.payloads["document.xml"])
    artifacts: dict[str, bytes] = {}
    calls: list[str] = []

    def late(index: Path, role: AgentRole, pin: str) -> AgentRun:
        calls.append(pin)
        return AgentRun("late", "{}", "synthetic")

    stop = run_cash_slice(
        execution,
        CashSliceOptions(PIN, 0, 1),
        checkpoint,
        fetch=provider.fetch,
        web=provider.web,
        clock=lambda: NOW + timedelta(minutes=elapsed if calls else 0),
        save=artifacts.__setitem__,
        cell_review=batch_cell_reader(tmp_path, late),
    )
    assert stop == reason and len(calls) == 1
    saved = json.loads(artifacts["slice.json"])
    assert saved["status"] == "stopped_slice" and saved["next_index"] == 2
    assert saved["counts"]["needs_review"] == 2
    side = json.loads(artifacts["batches/000000/cell-reviews.json"])
    assert all(row["reason"] == "cell_execution_timeout" for row in side["companies"])
