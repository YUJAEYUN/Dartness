"""The navigation index follows actual paths, including moves between areas."""

import subprocess
from pathlib import Path

from scripts.python_map import main
from tests import ROOT


def test_committed_map_tracks_repository() -> None:
    assert main(["--check"], root=ROOT) == 0


def test_map_follows_moves_without_publishing_fixtures_or_caches(tmp_path: Path) -> None:
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    paths = (
        "src/dartness/filing_tools.py",
        "src/dartness/debt/schema.sql",
        "tests/debt/test_issue.py",
        "tests/tooling/doc_examples.py",
        "tests/fixtures/private.py",
        "tests/.hidden/private.py",
        "src/dartness/__pycache__/private.py",
    )
    for name in paths:
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch()
    subprocess.run(["git", "add", "."], cwd=tmp_path, check=True)
    (tmp_path / "tests/tooling/untracked.py").touch()
    out = tmp_path / "docs/design/python-files.md"
    out.parent.mkdir(parents=True)
    assert main(["--check"], root=tmp_path) == 1
    assert not out.exists()
    assert main([], root=tmp_path) == 0
    saved = out.read_text(encoding="utf-8")
    for name in paths[:4]:
        assert saved.count(f"/blob/main/{name})") == 1
    assert "private.py" not in saved
    assert "untracked.py" not in saved

    old = tmp_path / "tests/debt/test_issue.py"
    new = tmp_path / "tests/tooling/test_issue.py"
    old.rename(new)
    assert main(["--check"], root=tmp_path) == 0
    subprocess.run(["git", "add", "tests"], cwd=tmp_path, check=True)
    assert main(["--check"], root=tmp_path) == 1
    assert out.read_text(encoding="utf-8") == saved
    assert main([], root=tmp_path) == 0
    assert main(["--check"], root=tmp_path) == 0
    assert "tests/tooling/test_issue.py" in out.read_text(encoding="utf-8")
    assert "tests/debt/test_issue.py" not in out.read_text(encoding="utf-8")
    new.unlink()
    subprocess.run(["git", "add", "-u"], cwd=tmp_path, check=True)
    assert main(["--check"], root=tmp_path) == 1
