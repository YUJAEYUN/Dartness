"""An optional local Docker read tool; never an agent or model launcher."""

import os
import re
import subprocess
import tempfile
import uuid
from pathlib import Path

from dartness.review.interpretation import AgentRole, InterpretationTask
from dartness.subagent_handoff import prepare_handoff

_DOCKER = ("docker", "--host=unix:///var/run/docker.sock")


class ReaderIsolationError(RuntimeError):
    """The isolated read failed; do not fall back to host file access."""


def sandbox_command(image_id: str, directory: Path, name: str, filename: str) -> list[str]:
    """The trusted parent supplies the runtime, never model-generated options."""
    if re.fullmatch(r"sha256:[a-f0-9]{64}", image_id) is None:
        raise ValueError("immutable_local_image_required")
    if re.fullmatch(r"dartness-reader-[a-f0-9]{32}", name) is None:
        raise ValueError("invalid_container_name")
    if filename != "index.json" and re.fullmatch(r"source/[0-9]{4}\.txt", filename) is None:
        raise ValueError("invalid_reader_file")
    directory = directory.resolve(strict=True)
    if not directory.is_dir() or "," in str(directory):
        raise ValueError("invalid_reader_directory")
    return [
        *_DOCKER,
        "run",
        "--rm",
        "--pull=never",
        "--name",
        name,
        "--read-only",
        "--network=none",
        "--cap-drop=ALL",
        "--security-opt=no-new-privileges",
        "--user=65534:65534",
        "--pids-limit=16",
        "--memory=64m",
        "--cpus=1",
        "--log-driver=none",
        "--env",
        "HTTP_PROXY=",
        "--env",
        "HTTPS_PROXY=",
        "--env",
        "FTP_PROXY=",
        "--env",
        "ALL_PROXY=",
        "--env",
        "NO_PROXY=",
        "--env",
        "http_proxy=",
        "--env",
        "https_proxy=",
        "--env",
        "ftp_proxy=",
        "--env",
        "all_proxy=",
        "--env",
        "no_proxy=",
        "--mount",
        f"type=bind,src={directory},dst=/input,readonly",
        image_id,
        f"/input/{filename}",
    ]


def docker_environment() -> dict[str, str]:
    # A saved remote Docker context must not redirect source mounts to another daemon.
    return {
        key: value
        for key, value in os.environ.items()
        if key
        not in {
            "DOCKER_HOST",
            "DOCKER_CONTEXT",
            "DOCKER_TLS",
            "DOCKER_TLS_VERIFY",
            "DOCKER_CERT_PATH",
        }
    }


def read_isolated(task: InterpretationTask, role: AgentRole, filename: str, image_id: str) -> str:
    """Read one regenerated, role-scoped packet file through a locked-down process."""
    if role not in ("proposer", "reviewer"):
        raise ValueError("invalid_reader_role")
    name = f"dartness-reader-{uuid.uuid4().hex}"
    with tempfile.TemporaryDirectory(prefix="dartness-reader-") as temporary:
        packet = Path(temporary) / "input"
        prepare_handoff(task, packet)
        for path in packet.glob("*.json"):
            if path.name != f"{role}-index.json":
                path.unlink()
        (packet / f"{role}-index.json").rename(packet / "index.json")
        command = sandbox_command(image_id, packet, name, filename)
        selected = packet / filename
        if not selected.is_file():
            raise ValueError("reader_file_missing")
        expected = selected.read_bytes()
        packet.chmod(0o755)
        (packet / "source").chmod(0o755)
        for path in packet.rglob("*"):
            if path.is_file():
                path.chmod(0o444)
        environment = docker_environment()
        try:
            completed = subprocess.run(
                command,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                env=environment,
                timeout=10,
                check=False,
            )
            if completed.returncode != 0 or completed.stdout != expected:
                raise ReaderIsolationError("isolated_reader_failed")
            return completed.stdout.decode("utf-8")
        except (OSError, subprocess.TimeoutExpired, UnicodeError) as error:
            raise ReaderIsolationError("isolated_reader_failed") from error
        finally:
            remove_container(name)


def remove_container(name: str) -> None:
    """Confirm absence when removal fails; a killed client is not container cleanup."""
    if re.fullmatch(r"dartness-reader-[a-f0-9]{32}", name) is None:
        raise ValueError("invalid_container_name")
    environment = docker_environment()
    try:
        removed = subprocess.run(
            [*_DOCKER, "rm", "--force", name],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            env=environment,
            timeout=5,
            check=False,
        )
        if removed.returncode != 0:
            remaining = subprocess.run(
                [*_DOCKER, "ps", "--all", "--quiet", "--filter", f"name=^{name}$"],
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                env=environment,
                timeout=5,
                check=False,
            )
            if remaining.returncode != 0 or remaining.stdout.strip():
                raise ReaderIsolationError("isolated_reader_cleanup_failed")
    except (OSError, subprocess.TimeoutExpired) as error:
        raise ReaderIsolationError("isolated_reader_cleanup_failed") from error
