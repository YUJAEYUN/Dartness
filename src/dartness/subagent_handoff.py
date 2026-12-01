"""Native host handoff only: this module never starts agents, tools or model API calls."""

import argparse
import json
from dataclasses import dataclass
from pathlib import Path

from dartness.interpretation import (
    AgentExecutionError,
    AgentRole,
    AgentRun,
    InterpretationTask,
    review_interpretation,
)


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


def prepare_handoff(task: InterpretationTask, directory: Path) -> None:
    """Create a new packet, never overwrite a previous task or expose an answer."""
    directory.mkdir()
    (directory / "task.json").write_text(
        json.dumps(task.to_dict(), ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    for role in ("proposer", "reviewer"):
        (directory / f"{role}.json").write_text(task.prompt(role) + "\n", encoding="utf-8")


@dataclass(frozen=True)
class RecordedSubagents:
    """The trusted parent supplies actual platform identities, separately from model JSON."""

    task_sha256: str
    proposer: AgentRun
    reviewer: AgentRun

    def __call__(self, task: InterpretationTask, role: AgentRole) -> AgentRun:
        if task.fingerprint != self.task_sha256:
            raise AgentExecutionError("output_invalid")
        return self.proposer if role == "proposer" else self.reviewer


def _read(path: Path, maximum: int) -> str:
    if not path.is_file():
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
    review.add_argument("--task", type=Path, required=True)
    for role in ("proposer", "reviewer"):
        review.add_argument(f"--{role}-response", type=Path, required=True)
        review.add_argument(f"--{role}-session", required=True)
    review.add_argument("--host", choices=["codex", "claude-code"], required=True)
    review.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    try:
        task = load_task(_read(args.task, 2 * 1024 * 1024))
        if args.command == "prepare":
            prepare_handoff(task, args.output)
            return 0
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
        }
        with args.output.open("x", encoding="utf-8") as stream:
            stream.write(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
        return 0 if audit.selection is not None else 1
    except (OSError, ValueError, UnicodeError):
        # Do not echo raw model responses, source paths or OS diagnostics.
        parser.exit(2, "handoff_input_or_output_invalid\n")


if __name__ == "__main__":
    raise SystemExit(main())
