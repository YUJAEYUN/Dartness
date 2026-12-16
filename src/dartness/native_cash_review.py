"""One bounded exchange per role with the trusted parent. Never starts a model."""

import json
import math
import os
import re
import secrets
import select
import time
from pathlib import Path
from typing import TextIO

from dartness.cash.stored_json import CheckpointError, decode_cash_object
from dartness.cash.verification.cell_review import CellTask
from dartness.cash.verification.statement_review import StatementReviewTask
from dartness.cash_cell_handoff import batch_cell_reader
from dartness.interpretation import AgentExecutionError, AgentRole, AgentRun

_MAX_LINE = 16 * 1024


def _line(fd: int, deadline: float) -> bytes:
    """Even a partial reply must respect the original deadline."""
    data = bytearray()
    while len(data) <= _MAX_LINE:
        remaining = deadline - time.monotonic()
        if remaining <= 0 or not select.select([fd], [], [], remaining)[0]:
            raise AgentExecutionError("timeout")
        part = os.read(fd, _MAX_LINE + 1 - len(data))
        if not part:
            raise AgentExecutionError("unavailable")
        data.extend(part)
        if b"\n" in part:
            if len(data) > _MAX_LINE or data.index(b"\n") != len(data) - 1:
                break
            return bytes(data)
    raise AgentExecutionError("output_invalid")


def _answer(raw: bytes, expected: dict[str, str]) -> AgentRun:
    # json.loads(bytes) otherwise autodetects UTF-16/32 with interleaved NULs.
    if b"\x00" in raw:
        raise AgentExecutionError("output_invalid")
    try:
        raw.decode("utf-8")
        data = decode_cash_object(raw)
    except (CheckpointError, UnicodeError):
        raise AgentExecutionError("output_invalid") from None
    if set(data) != expected.keys() | {"provider", "session_id", "response"} or any(
        data[key] != value for key, value in expected.items()
    ):
        raise AgentExecutionError("output_invalid")
    session, provider, response = data["session_id"], data["provider"], data["response"]
    if (
        not isinstance(session, str)
        or not re.fullmatch(r"(?:[A-Za-z0-9_-]{1,128}|(?:/[A-Za-z0-9_-]+){1,8})", session)
        or not isinstance(provider, str)
        or provider not in ("codex", "claude-code")
        or not isinstance(response, str)
    ):
        raise AgentExecutionError("output_invalid")
    response.encode("utf-8")
    return AgentRun(session, response, provider)


class NativeCashReview:
    """Keep answers out of input files. Session IDs are supplied, not authenticated."""

    def __init__(
        self, directory: Path, *, input_fd: int, output: TextIO, timeout: float = 120
    ) -> None:
        if not math.isfinite(timeout) or timeout <= 0:
            raise ValueError("invalid_review_timeout")
        self._directory = directory.absolute()
        self._input_fd = input_fd
        self._output = output
        self.timeout = timeout
        self._sessions: set[str] = set()
        self._available = True
        self._cells = batch_cell_reader(self._directory, self._exchange)

    def cell_reader(self, task: CellTask, role: AgentRole) -> AgentRun:
        return self._cells(task, role)

    def statement_reader(self, task: StatementReviewTask) -> AgentRun:
        prompt = task.prompt().encode()
        pin = task.fingerprint
        path = self._directory / f"{pin}-statement.json"
        try:
            with path.open("xb") as stream:
                stream.write(prompt)
            result = self._exchange(path, "statement", pin)
            if path.is_symlink() or not path.is_file():
                raise AgentExecutionError("output_invalid")
            with path.open("rb") as stream:
                if stream.read(len(prompt) + 1) != prompt:
                    raise AgentExecutionError("output_invalid")
            return result
        except OSError:
            raise AgentExecutionError("output_invalid") from None

    def _exchange(self, path: Path, role: str, pin: str) -> AgentRun:
        if not self._available:
            raise AgentExecutionError("unavailable")
        # Never resynchronize on a late line or guess which role it belongs to.
        self._available = False
        binding = {"role": role, "task_sha256": pin, "request_id": secrets.token_hex(16)}
        event = {"event": "cash_review", **binding, "input": str(path)}
        deadline = time.monotonic() + self.timeout
        try:
            print(json.dumps(event), file=self._output, flush=True)
            run = _answer(_line(self._input_fd, deadline), binding)
        except (OSError, ValueError, OverflowError):
            raise AgentExecutionError("output_invalid") from None
        if time.monotonic() >= deadline:
            raise AgentExecutionError("timeout")
        if run.session_id in self._sessions:
            raise AgentExecutionError("output_invalid")
        self._sessions.add(run.session_id)
        self._available = True
        return run
