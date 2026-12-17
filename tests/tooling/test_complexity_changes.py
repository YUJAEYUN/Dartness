"""Compare synthetic Python functions across two Git commits using Ruff C901."""

import sys
from pathlib import Path
from textwrap import indent

import pytest

from scripts.check_complexity import main
from tests.tooling.test_quality_changes import commit, run_git


def function(name: str, score: int) -> str:
    # Each independent if adds one to the initial path through the function.
    cases = "".join(f"    if x == {i}: return {i}\n" for i in range(score - 1))
    return f"def {name}(x):\n{cases}    return -1\n"


@pytest.fixture
def repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    run_git(tmp_path, "init", "-q")
    (tmp_path / "src").mkdir()
    (tmp_path / "scripts").mkdir()
    monkeypatch.setattr(sys, "argv", ["check", "--base", "HEAD~1", "--head", "HEAD"])
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(tmp_path / "summary.md"))
    return tmp_path


@pytest.mark.parametrize(
    ("before", "after", "status"),
    [(9, 10, 0), (10, 11, 1), (11, 11, 0), (12, 11, 0), (11, 12, 1)],
)
def test_only_an_increase_above_ten_fails_even_after_line_shift(
    repo: Path, before: int, after: int, status: int
) -> None:
    source = repo / "src/example.py"
    source.write_text(function("lookup", before))
    commit(repo)
    source.write_text("\n\n" + function("lookup", after))
    commit(repo)
    assert main(repo) == status


@pytest.mark.parametrize(("score", "status"), [(10, 0), (11, 1)])
def test_new_script_is_checked_at_the_committed_head(repo: Path, score: int, status: int) -> None:
    (repo / "README.md").write_text("base\n")
    commit(repo)
    script = repo / "scripts/tool.py"
    script.write_text(function("lookup", score))
    commit(repo)
    script.write_text("def broken(")
    assert main(repo) == status


def test_improving_one_class_cannot_offset_another_method_with_the_same_name(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    def classes(first: int, second: int) -> str:
        return (
            "class First:\n"
            + indent(function("lookup", first), "    ")
            + "class Second:\n"
            + indent(function("lookup", second), "    ")
        )

    source = repo / "src/example.py"
    source.write_text(classes(11, 14))
    commit(repo)
    source.write_text(classes(13, 11))
    commit(repo)
    assert main(repo) == 1
    for report in (capsys.readouterr().out, (repo / "summary.md").read_text()):
        finding = next(line for line in report.splitlines() if "First.lookup" in line)
        assert "src/example.py:2" in finding
        assert "11" in finding and "13" in finding
        assert "Second.lookup" not in report


def test_git_rename_preserves_existing_complexity(repo: Path) -> None:
    source = repo / "src/original.py"
    source.write_text(function("lookup", 12))
    commit(repo)
    source.rename(repo / "src/moved.py")
    commit(repo)
    assert main(repo) == 0


def test_only_src_and_scripts_python_files_are_checked(repo: Path) -> None:
    (repo / "README.md").write_text("base\n")
    commit(repo)
    (repo / "tests").mkdir()
    (repo / "tests/test_example.py").write_text(function("lookup", 12))
    (repo / "src/example.txt").write_text(function("lookup", 12))
    commit(repo)
    assert main(repo) == 0


def test_invalid_python_fails_closed(repo: Path) -> None:
    source = repo / "src/example.py"
    source.write_text("value = 1\n")
    commit(repo)
    source.write_text("def broken(")
    commit(repo)
    assert main(repo) == 2


def test_missing_git_revisions_fail_closed(repo: Path) -> None:
    assert main(repo) == 2


def test_local_ruff_configuration_and_noqa_cannot_hide_an_increase(repo: Path) -> None:
    source = repo / "scripts/tool.py"
    source.write_text(function("lookup", 10))
    commit(repo)
    (repo / "ruff.toml").write_text('exclude = ["scripts"]\n[lint.mccabe]\nmax-complexity = 50\n')
    source.write_text(function("lookup", 11).replace("(x):", "(x):  # noqa: C901"))
    commit(repo)
    assert main(repo) == 1


def test_nested_async_function_cannot_reuse_another_parents_score(repo: Path) -> None:
    source = repo / "src/nested.py"
    nested = indent("async " + function("lookup", 11), "    ")
    source.write_text("def first():\n" + nested)
    commit(repo)
    source.write_text("def second():\n" + nested)
    commit(repo)
    assert main(repo) == 1
    assert "second.lookup" in (repo / "summary.md").read_text()


def test_missing_ruff_process_fails_closed(repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    source = repo / "src/broken.py"
    source.write_text(function("lookup", 10))
    commit(repo)
    source.write_text(function("lookup", 12))
    commit(repo)
    monkeypatch.setattr(sys, "executable", str(repo / "missing-python"))
    assert main(repo) == 2


def test_repeated_names_are_compared_in_definition_order(repo: Path) -> None:
    source = repo / "src/overloads.py"
    source.write_text(function("read", 11) + function("read", 14))
    commit(repo)
    source.write_text(function("read", 12) + function("read", 13))
    commit(repo)
    assert main(repo) == 1
    summary = (repo / "summary.md").read_text()
    assert "src/overloads.py:1" in summary and "12" in summary


def test_multiline_function_header_retains_the_previous_score(repo: Path) -> None:
    source = repo / "src/multiline.py"
    source.write_text(function("lookup", 12).replace("def ", "def \\\n    "))
    commit(repo)
    source.write_text(function("lookup", 12))
    commit(repo)
    assert main(repo) == 0


def test_impossible_ruff_score_is_rejected() -> None:
    from scripts.check_complexity import _score

    with pytest.raises(ValueError):
        _score(
            {"code": "C901", "location": {"row": 1}, "message": "`check` is too complex (0 > 0)"}
        )
