"""One bounded exchange per role with the trusted parent. Never starts a model."""

import json
import math
import os
import re
import secrets
import select
import shutil
import stat
import time
from collections.abc import Iterator
from contextlib import ExitStack, contextmanager
from pathlib import Path
from typing import TextIO

from dartness.cash.stored_json import CheckpointError, decode_cash_object
from dartness.cash.verification.cell_review import CellTask
from dartness.cash.verification.statement_review import StatementReviewTask
from dartness.review.cash_cell_handoff import _catalogue, _index
from dartness.review.interpretation import AgentExecutionError, AgentRole, AgentRun
from dartness.subagent_handoff import source_chunks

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


type _Inputs = dict[str, bytes | _Inputs]


@contextmanager
def _role_folder(directory: Path) -> Iterator[tuple[int, str]]:
    # Keep cleanup anchored to the supplied directory even if a parent path changes.
    with ExitStack() as stack:
        flags = os.O_DIRECTORY | os.O_NOFOLLOW
        root = os.open(directory.anchor, flags)
        stack.callback(os.close, root)
        for component in directory.parts[1:]:
            root = os.open(component, flags, dir_fd=root)
            stack.callback(os.close, root)
        name = secrets.token_hex(16)
        os.mkdir(name, mode=0o700, dir_fd=root)
        try:
            yield root, name
        finally:
            if stat.S_ISDIR(os.lstat(name, dir_fd=root).st_mode):
                shutil.rmtree(name, dir_fd=root)
            else:
                os.unlink(name, dir_fd=root)


def _verify_file(directory: int, name: str, expected: bytes) -> None:
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    with os.fdopen(os.open(name, flags, dir_fd=directory), "rb") as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise AgentExecutionError("output_invalid")
        if stream.read(len(expected) + 1) != expected:
            raise AgentExecutionError("output_invalid")


def _packet(parent: int, path: str, inputs: _Inputs, *, write: bool) -> None:
    """Create or check the exact tree, opening one component at a time without following links."""
    directory = os.open(path, os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent)
    try:
        if not write and set(os.listdir(directory)) != inputs.keys():
            raise AgentExecutionError("output_invalid")
        for name, payload in inputs.items():
            if isinstance(payload, dict):
                if write:
                    os.mkdir(name, mode=0o700, dir_fd=directory)
                _packet(directory, name, payload, write=write)
            elif write:
                flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW
                with os.fdopen(os.open(name, flags, 0o600, dir_fd=directory), "wb") as stream:
                    stream.write(payload)
            else:
                _verify_file(directory, name, payload)
    finally:
        os.close(directory)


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

    def cell_reader(self, task: CellTask, role: AgentRole) -> AgentRun:
        if role not in ("proposer", "reviewer"):
            raise AgentExecutionError("output_invalid")
        index = f"{role}-index.json"
        inputs: _Inputs = {index: _index(task, role).encode()}
        for name, payload in (("source", task.task.source_text), ("nodes", _catalogue(task))):
            inputs[name] = {
                f"{i:04}.txt": chunk.encode() for i, chunk in enumerate(source_chunks(payload))
            }
        return self._request(inputs, index, role, task.fingerprint)

    def statement_reader(self, task: StatementReviewTask) -> AgentRun:
        pin = task.fingerprint
        name = f"{pin}-statement.json"
        return self._request({name: task.prompt().encode()}, name, "statement", pin)

    def _request(self, inputs: _Inputs, name: str, role: str, pin: str) -> AgentRun:
        try:
            with _role_folder(self._directory) as (root, packet):
                _packet(root, packet, inputs, write=True)
                _packet(root, packet, inputs, write=False)
                result = self._exchange(self._directory / packet / name, role, pin)
                _packet(root, packet, inputs, write=False)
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
