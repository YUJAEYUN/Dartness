"""Exercise the command boundary and keep even short review waits inside the run."""

import json
import sys
from datetime import datetime, time, timedelta
from io import StringIO
from pathlib import Path
from socket import socketpair

import pytest

from dartness import universe_cash_runner as runner
from dartness.cash.verification.cell_review import CellTask
from dartness.cash.workflows.full_evaluation import CashSliceOptions, run_cash_slice
from dartness.query.contract import SEOUL
from dartness.review.interpretation import AgentExecutionError, AgentRole, AgentRun
from tests.cash.verification.test_cash_cell_review import prepared
from tests.cash.workflows.test_checkpoint_runner import configure
from tests.evaluation.test_full_cash_evaluation import NOW, PIN, bound, pinned_setup
from tests.review.test_cash_batch_review import _merged_archive
from tests.review.test_native_cash_review import connected, reply
from tests.review.test_native_cash_runner import ParentReview, ReviewSources


def test_native_option_delivers_only_the_first_role_on_disconnect(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = ReviewSources()
    configure(monkeypatch, source, tmp_path / "results")
    # A real run in the last two minutes of the Korean day must not wait for a reply.
    noon = datetime.combine(source.today, time(12), SEOUL)
    monkeypatch.setattr(runner, "_now", lambda: noon)
    output = StringIO()
    reader, parent = socketpair()
    with reader, parent, reader.makefile() as stream:
        parent.close()
        monkeypatch.setattr(sys, "stdin", stream)
        monkeypatch.setattr(sys, "stdout", output)
        assert runner.run_command(["--native-reviews"]) == 1
        assert runner.run_command(["--native-review"]) == 0
    events = [json.loads(line) for line in output.getvalue().splitlines() if line.startswith("{")]
    assert [e["role"] for e in events] == ["proposer"]
    assert not Path(events[0]["input"]).exists()
    side = json.loads((tmp_path / "results/cell-reviews.json").read_bytes())
    assert side["companies"][0]["reason"] == "cell_execution_unavailable"
    assert side["tool_permission_isolation"] == "not_attested"


def test_midnight_during_review_cannot_be_reported_as_success(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "run"
    source = ReviewSources()
    configure(monkeypatch, source, root)
    current = runner._now()

    class Late(ParentReview):
        def cell_reader(self, task: CellTask, role: AgentRole) -> AgentRun:
            monkeypatch.setattr(runner, "_now", lambda: current + timedelta(days=1))
            return super().cell_reader(task, role)

    parent = Late(root / "report.json", root, source.today.year - 1)
    assert runner.main(review=parent) == 1
    assert parent.calls == ["proposer"]
    assert json.loads((root / "progress.json").read_bytes())["status"] == "failed"


def test_slice_reserves_a_whole_reply_before_starting(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    checkpoint = tmp_path / "checkpoint.json"
    execution = bound()
    provider, _ = pinned_setup(monkeypatch, checkpoint, execution)
    provider.payloads["document.xml"] = _merged_archive(provider.payloads["document.xml"])
    artifacts: dict[str, bytes] = {}

    def unexpected(task: CellTask, role: AgentRole) -> AgentRun:
        pytest.fail("Do not start a two-minute wait with only a minute left")

    run_cash_slice(
        execution,
        CashSliceOptions(PIN, 0, 1),
        checkpoint,
        fetch=provider.fetch,
        web=provider.web,
        clock=lambda: NOW
        + timedelta(minutes=48 if "batches/000000/matches.xlsx" in artifacts else 0),
        save=artifacts.__setitem__,
        cell_review=unexpected,
        review_reserve=timedelta(seconds=120),
    )
    side = json.loads(artifacts["batches/000000/cell-reviews.json"])
    assert all(row["reason"] == "cell_execution_timeout" for row in side["companies"])


def test_other_encodings_cannot_pass_as_utf8(tmp_path: Path) -> None:
    task, _, _ = prepared()
    with (
        connected(
            tmp_path, lambda e: reply(e, response="{}").decode().encode("utf-16-be")
        ) as review,
        pytest.raises(AgentExecutionError),
    ):
        review.cell_reader(task, "proposer")


def test_no_event_for_the_next_task_after_a_broken_exchange(tmp_path: Path) -> None:
    attempts: list[str] = []

    def invalid(event: dict[str, str]) -> bytes:
        attempts.append(event["role"])
        return reply(event, request_id="from_an_earlier_request")

    task, _, _ = prepared()
    with connected(tmp_path, invalid) as review:
        with pytest.raises(AgentExecutionError, match="output_invalid"):
            review.cell_reader(task, "proposer")
        with pytest.raises(AgentExecutionError, match="unavailable"):
            review.cell_reader(task, "reviewer")
    assert attempts == ["proposer"]
