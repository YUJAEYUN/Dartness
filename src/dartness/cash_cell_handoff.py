"""File delivery of cell tasks; no model/agent invocation and no isolation attestation."""

import hashlib
import json
from pathlib import Path

from dartness.cash.extraction.source_cells import source_nodes
from dartness.cash.verification.cell_review import CellTask
from dartness.interpretation import AgentRole
from dartness.subagent_handoff import load_task, source_chunks


def _catalogue(task: CellTask) -> str:
    return "\n".join(json.dumps(n.to_dict(), ensure_ascii=False) for n in task.nodes)


def _index(task: CellTask, role: AgentRole) -> str:
    data = json.loads(task.prompt(role))
    del data["task"]["source_text"]
    del data["nodes"]
    for name, payload in (("source", task.task.source_text), ("nodes", _catalogue(task))):
        data[name + "_chunks"] = [
            {
                "file": f"{name}/{i:04}.txt",
                "sha256": hashlib.sha256(chunk.encode()).hexdigest(),
                "characters": len(chunk),
            }
            for i, chunk in enumerate(source_chunks(payload))
        ]
    data["delivery"] = (
        "Read EVERY source and node chunk, one file per tool output. If any output is "
        "truncated or missing, abstain. Source is concatenated in order; nodes are JSONL "
        "after concatenation. Never read another role's answer."
    )
    return json.dumps(data, ensure_ascii=False, indent=2) + "\n"


def prepare_cell_handoff(task: CellTask, directory: Path) -> None:
    directory.mkdir()
    (directory / "task.json").write_text(
        json.dumps(task.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8"
    )
    for name, payload in (("source", task.task.source_text), ("nodes", _catalogue(task))):
        (directory / name).mkdir()
        for i, chunk in enumerate(source_chunks(payload)):
            (directory / name / f"{i:04}.txt").write_text(chunk, encoding="utf-8")
    for role in ("proposer", "reviewer"):
        (directory / f"{role}-index.json").write_text(_index(task, role), encoding="utf-8")
    verify_cell_handoff(directory, task.fingerprint)


def _read(path: Path, limit: int) -> str:
    if path.is_symlink() or not path.is_file():
        raise ValueError("regular_cell_packet_file_required")
    with path.open("rb") as stream:
        raw = stream.read(limit + 1)
    if len(raw) > limit:
        raise ValueError("cell_packet_file_size")
    return raw.decode("utf-8")


def _unique(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate_cell_packet_key")
        result[key] = value
    return result


def verify_cell_handoff(directory: Path, expected_task_sha256: str) -> CellTask:
    if directory.is_symlink():
        raise ValueError("cell_packet_directory_symlink")
    try:
        data = json.loads(
            _read(directory / "task.json", 2 * 1024 * 1024), object_pairs_hook=_unique
        )
    except (ValueError, RecursionError):
        raise ValueError("invalid_cell_packet_json") from None
    if not isinstance(data, dict) or not isinstance(data.get("task"), dict):
        raise ValueError("cell_packet_task_required")
    raw_task = load_task(json.dumps(data["task"], ensure_ascii=False))
    task = CellTask(raw_task, source_nodes(raw_task.source_text))
    if task.fingerprint != expected_task_sha256 or data != task.to_dict():
        raise ValueError("cell_packet_parent_binding_mismatch")
    for name, payload in (("source", task.task.source_text), ("nodes", _catalogue(task))):
        if (directory / name).is_symlink() or not (directory / name).is_dir():
            raise ValueError("cell_packet_chunk_directory_symlink")
        expected = source_chunks(payload)
        if sorted(p.name for p in (directory / name).iterdir()) != [
            f"{i:04}.txt" for i in range(len(expected))
        ]:
            raise ValueError("cell_packet_chunk_set_mismatch")
        actual = [_read(directory / name / f"{i:04}.txt", 16384) for i in range(len(expected))]
        if actual != expected:
            raise ValueError("cell_packet_chunks_mismatch")
    for role in ("proposer", "reviewer"):
        if _read(directory / f"{role}-index.json", 128 * 1024) != _index(task, role):
            raise ValueError("cell_packet_role_index_mismatch")
    return task
