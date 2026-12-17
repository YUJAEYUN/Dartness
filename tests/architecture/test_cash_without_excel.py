"""ARCH-004. Offline intake and synthetic survey with Excel imports disabled in fresh processes."""

import json
import os
import subprocess
import sys
from pathlib import Path

from tests.query.test_query_intake import NOW, draft


def without_excel(code: str, *args: str) -> subprocess.CompletedProcess[str]:
    block = "import sys\nsys.modules['openpyxl'] = sys.modules['dartness.cash.workbook'] = None\n"
    return subprocess.run(
        [sys.executable, "-c", block + code, *args],
        env={"PYTHONPATH": os.pathsep.join(("src", "."))},
        capture_output=True,
        text=True,
        timeout=30,
    )


def test_cash_question_and_answer_without_excel(tmp_path: Path) -> None:
    request = tmp_path / "request.json"
    request.write_text(draft(mode="latest"))
    question = tmp_path / "question.json"
    answer = tmp_path / "answer.json"
    cli = "from dartness.query_intake_cli import main\nsys.exit(main())"
    args = ("--executed-at", NOW.isoformat(), "--input", str(request), "--output")
    first = without_excel(cli, *args, str(question))
    assert first.returncode == 2, first.stderr
    prompt = json.loads(question.read_text())
    assert prompt["question"]["field"] == "max_age_months"
    request.write_text(json.dumps(prompt["draft"]))
    final = without_excel(
        cli,
        *args,
        str(answer),
        "--question-sha256",
        prompt["question"]["sha256"],
        "--field",
        "max_age_months",
        "--value",
        "6",
    )
    assert final.returncode == 0, final.stderr
    assert json.loads(answer.read_text())["status"] == "conditions_complete"
    assert not list(tmp_path.glob("*.xlsx"))


def _survey_without_excel(output: Path) -> None:
    # Import the workflow only after blocking Excel in the child process.
    from decimal import Decimal

    import pytest

    from dartness.cash.workflows.survey import (
        CashSurveySources,
        query_cash_survey,
        write_cash_survey_workbook,
    )
    from dartness.companies.universe import collect_universe
    from tests.cash.workflows.test_latest_cash import (
        CORP,
        NOW,
        body,
        history_for,
        request,
        synthetic,
    )
    from tests.companies.test_listed_universe import REGISTRATIONS, FakeDart, archive, profile

    report = synthetic(True)
    fetch = FakeDart()
    fetch.registry = archive([(CORP, "267270", "20261124"), *REGISTRATIONS[1:]])
    fetch.profiles[CORP] = profile("Y", "267270")
    universe = collect_universe(NOW, max_requests=4, fetch=fetch, clock=lambda: NOW)
    sources = CashSurveySources(
        "separate", history_for((report.disclosure,)), (report,), (body(report),)
    )
    survey = query_cash_survey(
        request(), universe, "standalone", Decimal(500), {CORP: sources}, max_companies=1
    )
    assert survey.counts["document_match"] == 1
    assert survey.counts["not_processed"] == 2
    with pytest.raises(ModuleNotFoundError, match="workbook|openpyxl"):
        write_cash_survey_workbook(survey, output)
    assert not output.exists()


def test_survey_classifies_without_excel_and_export_does_not_claim_success(tmp_path: Path) -> None:
    check = without_excel(
        "from pathlib import Path\n"
        "from tests.architecture.test_cash_without_excel import _survey_without_excel\n"
        "_survey_without_excel(Path(sys.argv[1]))",
        str(tmp_path / "matches.xlsx"),
    )
    assert check.returncode == 0, check.stdout + check.stderr
