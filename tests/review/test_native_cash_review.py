"""Offline parent protocol with synthetic disclosures and local stream descriptors."""

import json
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from io import StringIO
from pathlib import Path
from socket import socketpair
from threading import Timer

import pytest

from dartness.cash.verification.statement_review import statement_review_task
from dartness.review.interpretation import AgentExecutionError, AgentRun
from dartness.review.native_cash_review import NativeCashReview
from tests.cash.verification.test_cash_cell_review import prepared
from tests.cash.verification.test_cash_statement_comparison import inspect, paired_report

type Event = dict[str, str]
RAW = '  {"answer": "원문 그대로"}\n'


def reply(event: Event, **changes: object) -> bytes:
    fields: dict[str, object] = {k: event[k] for k in ("role", "task_sha256", "request_id")}
    fields.update(provider="codex", session_id="/root/" + event["role"], response=RAW)
    fields.update(changes)
    return (json.dumps(fields, ensure_ascii=False) + "\n").encode()


@contextmanager
def connected(
    directory: Path, respond: Callable[[Event], bytes], *, timeout: float = 1
) -> Iterator[NativeCashReview]:
    # The parent can only reply once a complete request has been flushed.
    class Output(StringIO):
        def flush(self) -> None:
            if line := self.getvalue():
                assert line.endswith("\n") and line.count("\n") == 1
                self.seek(0)
                self.truncate()
                parent.sendall(respond(json.loads(line)))

    reader, parent = socketpair()
    with reader, parent:
        yield NativeCashReview(
            directory, input_fd=reader.fileno(), output=Output(), timeout=timeout
        )


def test_one_fresh_request_per_role_only_exposes_its_own_input(tmp_path: Path) -> None:
    task, _, _ = prepared()
    source = paired_report()
    statement = statement_review_task(inspect(source), source.archive)
    assert statement is not None
    requests: list[str] = []

    def respond(event: Event) -> bytes:
        assert event["event"] == "cash_review"
        assert event["request_id"] and event["request_id"] not in requests
        requests.append(event["request_id"])
        path = Path(event["input"])
        assert path.is_absolute() and path.is_relative_to(tmp_path)
        text = path.read_text()
        assert "answer" not in json.dumps(event) and "원문 그대로" not in text
        role = event["role"]
        if role == "statement":
            assert event["task_sha256"] == statement.fingerprint
            assert text == statement.prompt()
            return reply(event, provider="claude-code")
        index = json.loads(text)
        assert index["role"] == role
        assert index["task_sha256"] == event["task_sha256"] == task.fingerprint
        return reply(event)

    with connected(tmp_path, respond) as review:
        assert review.cell_reader(task, "proposer") == AgentRun("/root/proposer", RAW, "codex")
        assert review.cell_reader(task, "reviewer") == AgentRun("/root/reviewer", RAW, "codex")
        assert review.statement_reader(statement) == AgentRun("/root/statement", RAW, "claude-code")
    assert len(requests) == 3


@pytest.mark.parametrize(
    "respond",
    [
        lambda e: reply(e, role="reviewer"),
        lambda e: reply(e, task_sha256="0" * 64),
        lambda e: reply(e, request_id="stale"),
        lambda e: reply(e, extra=True),
        lambda e: reply(e, provider="synthetic"),
        lambda e: reply(e, session_id=""),
        lambda e: reply(e, response={"decision": "select"}),
        lambda e: b'{"provider":"codex",' + reply(e)[1:],
        lambda e: reply(e).replace(b"answer", b"\xff"),
        lambda e: reply(e, response="가" * 5500),
        lambda e: b"{}\n",
        lambda e: b"[]\n",
    ],
    ids=[
        "role",
        "task",
        "request",
        "extra",
        "provider",
        "session",
        "response-type",
        "duplicate-key",
        "utf8",
        "byte-limit",
        "missing-fields",
        "not-object",
    ],
)
def test_reject_invalid_parent_line(tmp_path: Path, respond: Callable[[Event], bytes]) -> None:
    task, _, _ = prepared()
    with connected(tmp_path, respond) as review, pytest.raises(AgentExecutionError):
        review.cell_reader(task, "proposer")


def test_reject_reused_parent_session(tmp_path: Path) -> None:
    task, _, _ = prepared()
    with connected(tmp_path, lambda e: reply(e, session_id="same")) as review:
        review.cell_reader(task, "proposer")
        with pytest.raises(AgentExecutionError):
            review.cell_reader(task, "reviewer")


@pytest.mark.parametrize("role", ["proposer", "statement"])
def test_recheck_delivered_files_before_accepting_reply(tmp_path: Path, role: str) -> None:
    def tamper(event: Event) -> bytes:
        path = Path(event["input"])
        if role == "proposer":
            path = path.parent / "nodes/0000.txt"
        path.write_text("changed")
        return reply(event)

    with connected(tmp_path, tamper) as review:
        if role == "proposer":
            task, _, _ = prepared()
            with pytest.raises(AgentExecutionError):
                review.cell_reader(task, "proposer")
        else:
            source = paired_report()
            statement = statement_review_task(inspect(source), source.archive)
            assert statement is not None
            with pytest.raises(AgentExecutionError):
                review.statement_reader(statement)


@pytest.mark.parametrize("partial", [False, True])
def test_eof_or_stalled_partial_line(tmp_path: Path, partial: bool) -> None:
    task, _, _ = prepared()
    reader, parent = socketpair()
    with reader, parent:
        review = NativeCashReview(
            tmp_path, input_fd=reader.fileno(), output=StringIO(), timeout=0.1
        )
        if partial:
            parent.sendall(b'{"role":"proposer"')
        else:
            parent.close()
        # Unblock a regressed blocking readline even if it ignores the configured timeout.
        guard = Timer(2, parent.close)
        guard.start()
        try:
            with pytest.raises(AgentExecutionError, match="timeout" if partial else None):
                review.cell_reader(task, "proposer")
        finally:
            guard.cancel()
