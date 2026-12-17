"""Inspect the files available during each synthetic native review request."""

import hashlib
import json
from pathlib import Path

import pytest

from dartness.cash.verification.statement_review import statement_review_task
from dartness.review.interpretation import AgentExecutionError
from tests.cash.verification.test_cash_cell_review import prepared
from tests.cash.verification.test_cash_statement_comparison import inspect, paired_report
from tests.review.test_native_cash_review import RAW, Event, connected, reply


def test_only_current_role_and_referenced_chunks_exist(tmp_path: Path) -> None:
    task, _, _ = prepared()
    source = paired_report()
    statement = statement_review_task(inspect(source), source.archive)
    assert statement is not None
    folders: set[Path] = set()

    def respond(event: Event) -> bytes:
        path = Path(event["input"])
        packet = path.parent
        assert list(tmp_path.iterdir()) == [packet]
        assert packet not in folders and packet.stat().st_mode & 0o077 == 0
        folders.add(packet)
        if event["role"] == "statement":
            assert list(packet.iterdir()) == [path]
            assert path.read_bytes() == statement.prompt().encode()
            return reply(event)
        assert path.name == f"{event['role']}-index.json"
        index = json.loads(path.read_bytes())
        assert index["role"] == event["role"]
        assert RAW not in path.read_text()
        expected = {path, packet / "source", packet / "nodes"}
        for name in ("source", "nodes"):
            chunks = []
            for entry in index[name + "_chunks"]:
                chunk = packet / entry["file"]
                expected.add(chunk)
                content = chunk.read_bytes()
                assert hashlib.sha256(content).hexdigest() == entry["sha256"]
                chunks.append(content.decode())
            text = "".join(chunks)
            if name == "source":
                assert text == task.task.source_text
            else:
                assert [json.loads(line) for line in text.splitlines()] == [
                    node.to_dict() for node in task.nodes
                ]
        assert set(packet.rglob("*")) == expected
        return reply(event)

    with connected(tmp_path, respond) as review:
        review.cell_reader(task, "proposer")
        review.cell_reader(task, "reviewer")
        review.statement_reader(statement)
        assert len(folders) == 3
        assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("tamper", ["extra", "removed", "changed", "file_link", "dir_link"])
def test_reject_cell_packet_tampering_and_remove_packet(tmp_path: Path, tamper: str) -> None:
    task, _, _ = prepared()
    root = tmp_path / "inputs"
    root.mkdir()
    outside = tmp_path / "original"

    def respond(event: Event) -> bytes:
        path = Path(event["input"])
        chunk = path.parent / "source/0000.txt"
        if tamper == "extra":
            (chunk.parent / "answer").write_text(RAW)
        elif tamper == "removed":
            chunk.unlink()
        elif tamper == "changed":
            path.write_text("{}")
        else:
            target = chunk if tamper == "file_link" else chunk.parent
            target.rename(outside)
            target.symlink_to(outside)
        return reply(event)

    with (
        connected(root, respond) as review,
        pytest.raises(AgentExecutionError, match="output_invalid"),
    ):
        review.cell_reader(task, "proposer")
    assert not list(root.iterdir())
    if tamper in ("file_link", "dir_link"):
        assert outside.exists()


def test_reject_extra_statement_file(tmp_path: Path) -> None:
    source = paired_report()
    statement = statement_review_task(inspect(source), source.archive)
    assert statement is not None

    def respond(event: Event) -> bytes:
        Path(event["input"]).with_name("answer").write_text(RAW)
        return reply(event)

    with (
        connected(tmp_path, respond) as review,
        pytest.raises(AgentExecutionError, match="output_invalid"),
    ):
        review.statement_reader(statement)
    assert not list(tmp_path.iterdir())


def test_clean_up_before_returning_timeout(tmp_path: Path) -> None:
    task, _, _ = prepared()
    with connected(tmp_path, lambda event: b"{", timeout=0.05) as review:
        with pytest.raises(AgentExecutionError, match="timeout"):
            review.cell_reader(task, "proposer")
        assert not list(tmp_path.iterdir())


def test_do_not_create_inputs_under_symlink(tmp_path: Path) -> None:
    task, _, _ = prepared()
    target = tmp_path / "private"
    target.mkdir()
    link = tmp_path / "link"
    link.symlink_to(tmp_path)
    with (
        connected(link / target.name, lambda event: pytest.fail("unexpected event")) as review,
        pytest.raises(AgentExecutionError, match="output_invalid"),
    ):
        review.cell_reader(task, "proposer")
    assert not list(target.iterdir())
