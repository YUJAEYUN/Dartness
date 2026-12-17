"""Offline Docker security smoke test. No DART, model, package or image downloads."""

import json
import shutil
import subprocess
import tempfile
import uuid
from pathlib import Path

from dartness.review.interpretation import InterpretationTask
from dartness.review.reader_sandbox import (
    ReaderIsolationError,
    docker_environment,
    read_isolated,
    remove_container,
    sandbox_command,
)

_DOCKER = ["docker", "--host=unix:///var/run/docker.sock"]


def _run(command: list[str]) -> bytes:
    return subprocess.run(
        command, env=docker_environment(), capture_output=True, check=True, timeout=60
    ).stdout


def main() -> None:
    images: list[str] = []
    containers: list[str] = []
    existing_images = set(
        _run([*_DOCKER, "image", "ls", "--all", "--no-trunc", "--quiet"]).decode().splitlines()
    )
    run_id = uuid.uuid4().hex
    source = Path("scripts/reader_sandbox")
    try:
        with tempfile.TemporaryDirectory(prefix="dartness-isolation-check-") as temporary:
            root = Path(temporary)
            inputs = root / "input"
            inputs.mkdir(mode=0o755)
            inputs.chmod(0o755)
            (inputs / "source.txt").write_text("PUBLIC TEST SOURCE\n")
            (inputs / "source.txt").chmod(0o444)
            sentinel = root / "host-only.txt"
            sentinel.write_text("HOST ONLY TEST\n")
            for name in ("reader", "probe"):
                command = ["gcc", "-static", "-O2", "-Wall", "-Wextra", "-Werror"]
                if name == "probe":
                    command.append(f"-DHOST_SENTINEL={json.dumps(str(sentinel))}")
                _run([*command, "-o", str(root / name), str(source / f"{name}.c")])
                dockerfile = "Dockerfile" if name == "reader" else "Dockerfile.probe"
                shutil.copyfile(source / dockerfile, root / "Dockerfile")
                image = (
                    _run(
                        [
                            *_DOCKER,
                            "build",
                            "--quiet",
                            "--network=none",
                            "--pull=false",
                            "--label",
                            f"dartness.probe-run={run_id}",
                            str(root),
                        ]
                    )
                    .decode()
                    .strip()
                )
                images.append(image)
            name = f"dartness-reader-{uuid.uuid4().hex}"
            containers.append(name)
            result = json.loads(_run(sandbox_command(images[1], inputs, name, "index.json")))
            if result != {
                "read_bytes": 19,
                "input_write_errno": 30,
                "root_write_errno": 30,
                "host_read_errno": 2,
                "network_errno": 101,
            }:
                raise RuntimeError("container_boundary_check_failed")
            if not sentinel.is_file() or (inputs / "canary").exists():
                raise RuntimeError("host_boundary_check_failed")
            task = InterpretationTask(
                "cash",
                "reader-isolation-test",
                "Select the public source only.",
                "https://dart.fss.or.kr/dsaf001/main.do?rcpNo=20260101000001",
                "a" * 64,
                "PUBLIC TEST SOURCE\n",
                (("corp_code", "00000001"), ("receipt", "20260101000001")),
            )
            for role in ("proposer", "reviewer"):
                if read_isolated(task, role, "source/0000.txt", images[0]) != task.source_text:
                    raise RuntimeError("isolated_source_check_failed")
                if json.loads(read_isolated(task, role, "index.json", images[0]))["role"] != role:
                    raise RuntimeError("isolated_role_check_failed")

    finally:
        cleanup_failed = False
        for name in containers:
            try:
                remove_container(name)
            except ReaderIsolationError:
                cleanup_failed = True
        for image in images:
            if image in existing_images:
                continue
            try:
                removed = subprocess.run(
                    [*_DOCKER, "image", "rm", image],
                    env=docker_environment(),
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=10,
                    check=False,
                )
                if removed.returncode != 0:
                    cleanup_failed = True
            except (OSError, subprocess.TimeoutExpired):
                cleanup_failed = True
        if cleanup_failed:
            raise RuntimeError("isolation_check_cleanup_failed")
    print(
        json.dumps(
            {
                "container_checks": result,
                "role_reads": "both_exact",
                "whole_agent_isolation": "not_attested",
            }
        )
    )


if __name__ == "__main__":
    main()
