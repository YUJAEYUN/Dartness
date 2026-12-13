"""Compare Python function complexity between two commits (docs/guides/quality-guards.md)."""

import argparse
import ast
import json
import os
import re
import subprocess
import sys
from collections import Counter
from collections.abc import Iterator
from pathlib import Path

from scripts.check_quality_changes import ROOT, changed_pairs, commit_id, git

LIMIT = 10
type FunctionKey = tuple[str, int]


def _functions(node: ast.AST, prefix: str = "") -> Iterator[tuple[int, int, str]]:
    for child in ast.iter_child_nodes(node):
        if isinstance(child, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
            name = prefix + child.name
            if not isinstance(child, ast.ClassDef):
                yield child.lineno, child.body[0].lineno, name
            yield from _functions(child, name + ".")
        else:
            yield from _functions(child, prefix)


def _score(diagnostic: object) -> tuple[int, int]:
    if not isinstance(diagnostic, dict) or diagnostic.get("code") != "C901":
        raise ValueError("Ruff C901 결과가 필요합니다.")
    location = diagnostic.get("location")
    row = location.get("row") if isinstance(location, dict) else None
    match = re.search(r"\(([1-9][0-9]*) > 0\)$", str(diagnostic.get("message")))
    if type(row) is not int or not match:
        raise ValueError("Ruff 결과에서 함수 위치와 점수를 읽을 수 없습니다.")
    return row, int(match[1])


def _ruff_scores(source: str) -> dict[int, int]:
    # Emit every function, even one that was below the limit in the base commit.
    run = subprocess.run(
        [
            sys.executable,
            "-m",
            "ruff",
            "check",
            "--isolated",
            "--no-cache",
            "--ignore-noqa",
            "--target-version=py312",
            "--select=C901",
            "--output-format=json",
            "--config=lint.mccabe.max-complexity=0",
            "-",
        ],
        input=source,
        capture_output=True,
        text=True,
    )
    if run.returncode not in (0, 1):
        raise ValueError("Ruff 실행에 실패했습니다.")
    rows = json.loads(run.stdout)
    if not isinstance(rows, list) or bool(rows) != bool(run.returncode):
        raise ValueError("Ruff 결과와 종료 코드가 일치하지 않습니다.")
    scores = dict(_score(row) for row in rows)
    if len(scores) != len(rows):
        raise ValueError("Ruff 결과에 중복된 함수 위치가 있습니다.")
    return scores


def _measure(source: str) -> dict[FunctionKey, tuple[int, int]]:
    functions = sorted(_functions(ast.parse(source)))
    scores = _ruff_scores(source)
    seen: Counter[str] = Counter()
    result = {}
    # Ruff reports the name, Python reports the start of the (possibly multiline) header.
    for (start, body, name), (line, score) in zip(functions, sorted(scores.items()), strict=True):
        if not start <= line <= body:
            raise ValueError("Python과 Ruff가 찾은 함수 위치가 다릅니다.")
        seen[name] += 1
        result[name, seen[name]] = line, score
    return result


def _at_revision(commit: str, path: str, root: Path) -> dict[FunctionKey, tuple[int, int]]:
    try:
        source = git("show", f"{commit}:{path}", root=root).decode("utf-8-sig")
        return _measure(source)
    except (ValueError, SyntaxError) as error:
        raise ValueError(f"{path} ({commit[:12]}) · {error}") from error


def _in_scope(path: str) -> bool:
    return path.startswith(("src/", "scripts/")) and path.endswith(".py")


def _findings(base: str, head: str, root: Path) -> Iterator[str]:
    for previous, path in changed_pairs(base, head, root):
        if not path or not _in_scope(path):
            continue
        after = _at_revision(head, path, root)
        before = {}
        if previous and _in_scope(previous):
            before = _at_revision(base, previous, root)
        for key, (line, score) in after.items():
            prior = before.get(key)
            if score <= LIMIT or (prior and score <= prior[1]):
                continue
            old = str(prior[1]) if prior else "신규"
            yield f"- `{path}:{line}` · `{key[0]}` · {old} → {score}"


def _report(base: str, head: str, findings: list[str]) -> str:
    lines = [
        "## Python 함수 복잡도 변경 (Ruff C901)",
        f"`{base[:12]}` → `{head[:12]}` · 기준 {LIMIT} 초과 신규·증가 {len(findings)}건",
    ]
    if findings:
        lines.append("\n".join(findings))
        lines.append(
            "서로 다른 역할을 분리하고 기존 결과와 오류 처리가 유지되는지 테스트하세요. "
            "이미 기준을 넘은 함수는 변경 전 점수까지 허용합니다."
        )
    return "\n\n".join(lines) + "\n"


def main(root: Path = ROOT) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", required=True)
    parser.add_argument("--head", required=True)
    args = parser.parse_args()
    try:
        base = commit_id(args.base, root)
        head = commit_id(args.head, root)
        findings = list(_findings(base, head, root))
        report = _report(base, head, findings)
        print(report)
        if summary := os.environ.get("GITHUB_STEP_SUMMARY"):
            with Path(summary).open("a") as file:
                file.write(report)
        return int(bool(findings))
    except (ValueError, SyntaxError, OSError, subprocess.CalledProcessError) as error:
        print(
            f"복잡도 검사를 마칠 수 없습니다. Git·Python·Ruff를 확인하세요. {error}",
            file=sys.stderr,
        )
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
