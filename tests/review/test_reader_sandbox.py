"""Contract checks use fake Docker responses; real isolation is evaluated separately."""

import subprocess
from collections.abc import Callable
from pathlib import Path

import pytest

from dartness.review.reader_sandbox import ReaderIsolationError, read_isolated, sandbox_command
from tests.review.test_interpretation import task

_IMAGE = "sha256:" + "a" * 64
_NAME = "dartness-reader-" + "b" * 32


@pytest.mark.parametrize(
    "filename",
    [
        "../secret",
        "/etc/passwd",
        "source/../task.json",
        "reviewer-index.json",
        "--privileged",
        "source/0000.txt,readonly=false",
    ],
)
def test_only_index_or_exact_source_chunk_is_accepted(tmp_path: Path, filename: str) -> None:
    with pytest.raises(ValueError, match="invalid_reader_file"):
        sandbox_command(_IMAGE, tmp_path, _NAME, filename)


def test_runtime_is_immutable_and_not_an_option(tmp_path: Path) -> None:
    for image in ("python:latest", "--privileged", "sha256:123"):
        with pytest.raises(ValueError, match="immutable_local_image_required"):
            sandbox_command(image, tmp_path, _NAME, "index.json")
    command = sandbox_command(_IMAGE, tmp_path, _NAME, "index.json")
    assert command[:3] == ["docker", "--host=unix:///var/run/docker.sock", "run"]
    for option in (
        "--read-only",
        "--network=none",
        "--cap-drop=ALL",
        "--security-opt=no-new-privileges",
        "--user=65534:65534",
        "--pids-limit=16",
        "--memory=64m",
        "--cpus=1",
        "--pull=never",
        "--log-driver=none",
    ):
        assert option in command
    assert command.count("--mount") == 1
    assert command[command.index("--mount") + 1].endswith(",dst=/input,readonly")
    assert command[-2:] == [_IMAGE, "/input/index.json"]


def _fake_run(
    output: bytes, *, timeout: bool = False, cleanup: str = "removed"
) -> Callable[..., subprocess.CompletedProcess[bytes]]:
    def run(command: list[str], **kwargs: object) -> subprocess.CompletedProcess[bytes]:
        if command[2] == "rm":
            return subprocess.CompletedProcess(command, 0 if cleanup == "removed" else 1, b"")
        if command[2] == "ps":
            return subprocess.CompletedProcess(
                command, 1 if cleanup == "unknown" else 0, b"id" if cleanup == "remaining" else b""
            )
        mount = command[command.index("--mount") + 1]
        directory = Path(mount.removeprefix("type=bind,src=").removesuffix(",dst=/input,readonly"))
        assert {p.name for p in directory.iterdir()} == {"index.json", "source"}
        assert '"role": "reviewer"' in (directory / "index.json").read_text()
        assert directory.stat().st_mode & 0o777 == 0o755
        assert (directory / "source/0000.txt").stat().st_mode & 0o777 == 0o444
        environment = kwargs["env"]
        assert isinstance(environment, dict)
        assert "DOCKER_CONTEXT" not in environment
        assert kwargs["timeout"] == 10
        if timeout:
            raise subprocess.TimeoutExpired(command, 10)
        return subprocess.CompletedProcess(command, 0, output)

    return run


def test_role_packet_contains_no_peer_or_legacy_files(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DOCKER_CONTEXT", "untrusted-remote")
    monkeypatch.setattr(subprocess, "run", _fake_run(task().source_text.encode(), cleanup="absent"))
    assert read_isolated(task(), "reviewer", "source/0000.txt", _IMAGE) == task().source_text


@pytest.mark.parametrize("timeout,output", [(True, b""), (False, b"wrong source")])
def test_failure_never_returns_host_source(
    monkeypatch: pytest.MonkeyPatch, timeout: bool, output: bytes
) -> None:
    monkeypatch.setattr(subprocess, "run", _fake_run(output, timeout=timeout))
    with pytest.raises(ReaderIsolationError, match="isolated_reader_failed"):
        read_isolated(task(), "reviewer", "source/0000.txt", _IMAGE)


@pytest.mark.parametrize("cleanup", ["remaining", "unknown"])
def test_cleanup_failure_is_not_success(monkeypatch: pytest.MonkeyPatch, cleanup: str) -> None:
    monkeypatch.setattr(subprocess, "run", _fake_run(task().source_text.encode(), cleanup=cleanup))
    with pytest.raises(ReaderIsolationError, match="isolated_reader_cleanup_failed"):
        read_isolated(task(), "reviewer", "source/0000.txt", _IMAGE)


def test_c_reader_compiles_and_rejects_non_packet_paths(tmp_path: Path) -> None:
    binary = tmp_path / "reader"
    subprocess.run(
        [
            "gcc",
            "-static",
            "-O2",
            "-Wall",
            "-Wextra",
            "-Werror",
            "-o",
            str(binary),
            "scripts/reader_sandbox/reader.c",
        ],
        check=True,
        capture_output=True,
        timeout=30,
    )
    for filename in ("/etc/passwd", "/input/../etc/passwd", "/input/source/0000.txt/extra"):
        result = subprocess.run([str(binary), filename], capture_output=True, timeout=2)
        assert result.returncode == 2 and result.stdout == b""
