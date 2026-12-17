"""Native host handoff only: this module never starts agents, tools or model API calls."""

import argparse
import hashlib
import json
from dataclasses import dataclass
from pathlib import Path

from dartness.review.interpretation import (
    AgentExecutionError,
    AgentRole,
    AgentRun,
    InterpretationTask,
    review_interpretation,
)

_CHUNK_CHARACTERS = 4096


def _unique_fields(pairs: list[tuple[str, object]]) -> dict[str, object]:
    fields: dict[str, object] = {}
    for key, value in pairs:
        if key in fields:
            raise ValueError("duplicate_task_field")
        fields[key] = value
    return fields


def load_task(raw: str) -> InterpretationTask:
    """Load an exported fixed task; reject coercion, duplicate or unknown metadata."""
    if len(raw.encode()) > 2 * 1024 * 1024:
        raise ValueError("bounded_task_required")
    try:
        data: object = json.loads(raw, object_pairs_hook=_unique_fields)
    except (ValueError, RecursionError):
        raise ValueError("invalid_task_json") from None
    names = (
        "query_type",
        "contract_id",
        "question",
        "source_url",
        "document_sha256",
        "source_text",
    )
    if not isinstance(data, dict) or set(data) != {*names, "context", "source_characters"}:
        raise ValueError("invalid_task_fields")
    strings: list[str] = []
    for name in names:
        value = data[name]
        if not isinstance(value, str):
            raise ValueError("task_text_required")
        strings.append(value)
    context = data["context"]
    if not isinstance(context, dict):
        raise ValueError("task_context_required")
    entries: list[tuple[str, str]] = []
    for key, value in context.items():
        if not isinstance(key, str) or not isinstance(value, str):
            raise ValueError("task_context_text_required")
        entries.append((key, value))
    if type(data["source_characters"]) is not int or data["source_characters"] != len(strings[5]):
        raise ValueError("task_source_length_mismatch")
    return InterpretationTask(
        strings[0], strings[1], strings[2], strings[3], strings[4], strings[5], tuple(entries)
    )


def source_chunks(text: str) -> list[str]:
    """Use the same bounded Unicode transport for supported native packets."""
    return [text[i : i + _CHUNK_CHARACTERS] for i in range(0, len(text), _CHUNK_CHARACTERS)]


def _chunks(task: InterpretationTask) -> list[str]:
    return source_chunks(task.source_text)


def _role_index(task: InterpretationTask, role: AgentRole) -> str:
    metadata = task.to_dict()
    del metadata["source_text"]
    prompt: dict[str, object] = json.loads(task.prompt(role))
    prompt["task"] = metadata
    prompt["source_transport"] = {
        "format": "source-chunks-v1",
        "instructions": (
            "task.source_text is the ordered concatenation of all listed UTF-8 chunks. "
            "Load every chunk during input delivery, at most two chunks per tool output. "
            "If any input is truncated or missing, abstain. Character offsets remain global."
        ),
        "chunks": [
            {
                "file": f"source/{i:04}.txt",
                "start": i * _CHUNK_CHARACTERS,
                "end": i * _CHUNK_CHARACTERS + len(text),
                "sha256": hashlib.sha256(text.encode()).hexdigest(),
            }
            for i, text in enumerate(_chunks(task))
        ],
    }
    return json.dumps(prompt, ensure_ascii=False, indent=2) + "\n"


def prepare_handoff(task: InterpretationTask, directory: Path) -> None:
    """Create a new packet, never overwrite a previous task or expose an answer."""
    directory.mkdir()
    (directory / "task.json").write_text(
        json.dumps(task.to_dict(), ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    for role in ("proposer", "reviewer"):
        (directory / f"{role}.json").write_text(task.prompt(role) + "\n", encoding="utf-8")
        (directory / f"{role}-index.json").write_text(_role_index(task, role), encoding="utf-8")
    (directory / "source").mkdir()
    for i, text in enumerate(_chunks(task)):
        (directory / "source" / f"{i:04}.txt").write_text(text, encoding="utf-8")
    verify_packet(directory, task.fingerprint)


def verify_packet(directory: Path, expected_task_sha256: str) -> InterpretationTask:
    """Check delivery against the parent's pre-run binding, not a self-approved manifest."""
    if directory.is_symlink() or (directory / "source").is_symlink():
        raise ValueError("packet_directory_symlink")
    task = load_task(_read(directory / "task.json", 2 * 1024 * 1024))
    if task.fingerprint != expected_task_sha256:
        raise ValueError("packet_task_binding_mismatch")
    for role in ("proposer", "reviewer"):
        if _read(directory / f"{role}-index.json", 65536) != _role_index(task, role):
            raise ValueError("packet_role_index_mismatch")
    expected_chunks = _chunks(task)
    delivered_chunks = [
        _read(directory / "source" / f"{i:04}.txt", 16384) for i in range(len(expected_chunks))
    ]
    if delivered_chunks != expected_chunks or "".join(delivered_chunks) != task.source_text:
        raise ValueError("packet_source_mismatch")
    return task


@dataclass(frozen=True)
class RecordedSubagents:
    """The trusted parent supplies actual platform identities, separately from model JSON."""

    task_sha256: str
    proposer: AgentRun
    reviewer: AgentRun

    def to_dict(self) -> dict[str, object]:
        """Transport records, never attest that these sessions actually executed."""
        return {
            "format": "recorded-subagents-v1",
            "task_sha256": self.task_sha256,
            "proposer": {
                "session_id": self.proposer.session_id,
                "provider": self.proposer.provider,
                "response": self.proposer.response,
            },
            "reviewer": {
                "session_id": self.reviewer.session_id,
                "provider": self.reviewer.provider,
                "response": self.reviewer.response,
            },
        }

    def __call__(self, task: InterpretationTask, role: AgentRole) -> AgentRun:
        if task.fingerprint != self.task_sha256:
            raise AgentExecutionError("output_invalid")
        return self.proposer if role == "proposer" else self.reviewer


def load_recorded_subagents(raw: str) -> RecordedSubagents:
    """Validate a bounded replay envelope; grounding still happens against the real task."""
    if len(raw.encode()) > 1024 * 1024:
        raise ValueError("bounded_recorded_runs_required")
    try:
        data: object = json.loads(raw, object_pairs_hook=_unique_fields)
    except (ValueError, RecursionError):
        raise ValueError("invalid_recorded_runs_json") from None
    if (
        not isinstance(data, dict)
        or set(data) != {"format", "task_sha256", "proposer", "reviewer"}
        or data["format"] != "recorded-subagents-v1"
    ):
        raise ValueError("invalid_recorded_runs_fields")
    pin = data["task_sha256"]
    if not isinstance(pin, str) or len(pin) != 64 or any(c not in "0123456789abcdef" for c in pin):
        raise ValueError("recorded_task_hash_required")

    def read_role(value: object) -> AgentRun:
        if not isinstance(value, dict) or set(value) != {"session_id", "provider", "response"}:
            raise ValueError("invalid_recorded_role_fields")
        session, provider, response = value["session_id"], value["provider"], value["response"]
        if (
            not isinstance(session, str)
            or not isinstance(provider, str)
            or not isinstance(response, str)
        ):
            raise ValueError("recorded_role_text_required")
        if (
            not 1 <= len(session) <= 1024
            or not 1 <= len(provider) <= 80
            or not 1 <= len(response) <= 65536
        ):
            raise ValueError("bounded_recorded_role_required")
        return AgentRun(session, response, provider)

    return RecordedSubagents(pin, read_role(data["proposer"]), read_role(data["reviewer"]))


def read_recorded_subagents(path: Path) -> RecordedSubagents:
    return load_recorded_subagents(_read(path, 1024 * 1024))


def _read(path: Path, maximum: int) -> str:
    if path.is_symlink() or not path.is_file():
        raise ValueError("regular_handoff_file_required")
    with path.open("rb") as stream:
        raw = stream.read(maximum + 1)
    if len(raw) > maximum:
        raise ValueError("bounded_handoff_file_required")
    return raw.decode("utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    prepare = commands.add_parser("prepare")
    prepare.add_argument("--task", type=Path, required=True)
    prepare.add_argument("--output", type=Path, required=True)
    review = commands.add_parser("review")
    source = review.add_mutually_exclusive_group(required=True)
    source.add_argument("--task", type=Path)
    source.add_argument("--packet", type=Path)
    review.add_argument("--expected-task-sha256")
    for role in ("proposer", "reviewer"):
        review.add_argument(f"--{role}-response", type=Path, required=True)
        review.add_argument(f"--{role}-session", required=True)
    review.add_argument("--host", choices=["codex", "claude-code"], required=True)
    review.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    try:
        if args.command == "prepare":
            task = load_task(_read(args.task, 2 * 1024 * 1024))
            prepare_handoff(task, args.output)
            print(task.fingerprint)
            return 0
        if args.packet is not None:
            if not args.expected_task_sha256:
                raise ValueError("parent_task_binding_required")
            task = verify_packet(args.packet, args.expected_task_sha256)
        else:
            task = load_task(_read(args.task, 2 * 1024 * 1024))
            if args.expected_task_sha256 and task.fingerprint != args.expected_task_sha256:
                raise ValueError("parent_task_binding_mismatch")
        runs = RecordedSubagents(
            task.fingerprint,
            AgentRun(args.proposer_session, _read(args.proposer_response, 65536), args.host),
            AgentRun(args.reviewer_session, _read(args.reviewer_response, 65536), args.host),
        )
        audit = review_interpretation(task, runs)
        result = {
            "audit": audit.to_dict(),
            "session_identity_origin": "recorded_by_parent_not_authenticated_by_file",
            "tool_permission_isolation": "not_attested",
            "financial_validation": "not_performed_by_handoff",
            "input_delivery": "chunk_packet_verified" if args.packet else "task_file_only",
        }
        with args.output.open("x", encoding="utf-8") as stream:
            stream.write(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
        return 0 if audit.selection is not None else 1
    except (OSError, ValueError, UnicodeError):
        # Do not echo raw model responses, source paths or OS diagnostics.
        parser.exit(2, "handoff_input_or_output_invalid\n")


if __name__ == "__main__":
    raise SystemExit(main())
