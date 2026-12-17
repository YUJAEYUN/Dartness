"""Offline synthetic runtime roundtrip; these are not actual button clicks or DART queries."""

import json
import subprocess
import sys
from pathlib import Path


def invoke(
    root: Path, input_path: Path, name: str, *extra: str, execution_config: bool = False
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [
            sys.executable,
            "-m",
            "dartness.query_intake_cli",
            "--execution-config" if execution_config else "--input",
            str(input_path),
            "--executed-at",
            "2026-12-04T09:00:00+09:00",
            "--output",
            str(root / name),
            *extra,
        ],
        capture_output=True,
        text=True,
        check=False,
        env={
            "PATH": str(Path(sys.executable).parent),
            "PYTHONPATH": str(Path("src").resolve()),
        },
    )


def test_offline_question_answer_roundtrip_and_no_overwrite(tmp_path: Path) -> None:
    source = tmp_path / "request.json"
    source.write_text(
        json.dumps(
            {
                "contract_version": "query-intake-v1",
                "request": "현금 500억 이상 최신",
                "extracted": {
                    "query_type": {"value": "cash", "quote": "현금"},
                    "operator": {"value": "gte", "quote": "이상"},
                    "minimum_krw": {"value": "50000000000", "quote": "500억"},
                    "mode": {"value": "latest", "quote": "최신"},
                },
                "answers": {},
                "unresolved": [],
            }
        )
    )
    first = invoke(tmp_path, source, "question.json")
    assert first.returncode == 2, first.stdout + first.stderr
    result = json.loads((tmp_path / "question.json").read_text())
    assert result["status"] == "needs_input"
    assert result["question"]["field"] == "max_age_months"
    assert result["question"]["preselected"] is None
    state = tmp_path / "state.json"
    state.write_text(json.dumps(result["draft"]))
    final = invoke(
        tmp_path,
        state,
        "complete.json",
        "--question-sha256",
        result["question"]["sha256"],
        "--field",
        "max_age_months",
        "--value",
        "6",
    )
    assert final.returncode == 0, final.stdout + final.stderr
    complete = json.loads((tmp_path / "complete.json").read_text())
    assert complete["status"] == "conditions_complete"
    assert complete["dates"]["earliest_date"] == "2026-06-04"
    assert complete["execution_ready"] is False and complete["collection_executed"] is False
    assert not list(tmp_path.glob("*.xlsx"))
    assert invoke(tmp_path, state, "complete.json").returncode == 2
    assert json.loads((tmp_path / "complete.json").read_text()) == complete


def test_cli_rejects_invalid_json_answer_and_partial_arguments(tmp_path: Path) -> None:
    source = tmp_path / "request.json"
    source.write_text('{"request":"x"}')
    result = invoke(tmp_path, source, "bad.json")
    assert result.returncode == 1 and "intake_contract" in result.stdout
    assert not (tmp_path / "bad.json").exists()
    partial = invoke(tmp_path, source, "bad.json", "--field", "mode")
    assert partial.returncode == 2 and "required_together" in partial.stderr
