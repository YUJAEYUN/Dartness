"""Synthetic runner checks. All filing, viewer and parent session calls stay local."""

import json
import os
from pathlib import Path

import pytest

from dartness import universe_cash_runner as runner
from dartness.cash.verification.cell_review import CellTask
from dartness.cash.verification.statement_review import StatementReviewTask
from dartness.review.interpretation import AgentRole, AgentRun
from tests.cash.workflows.test_checkpoint_runner import configure
from tests.cash.workflows.test_universe_cash_runner import config
from tests.evaluation.test_assemble_cash_evaluation import WithNoFiling
from tests.evaluation.test_assembly_statement_conflict import _with_closing_cash
from tests.review.test_cash_batch_review import _merged_archive


class ReviewSources(WithNoFiling):
    def fetch(self, endpoint: str, params: dict[str, str]) -> bytes:
        if endpoint == "list.json" and params["corp_code"] == "00000003":
            return b'{"status":"020"}'
        payload = super().fetch(endpoint, params)
        if endpoint == "document.xml" and params["rcept_no"] == self.receipt(1):
            return _merged_archive(payload)
        return payload


class ParentReview:
    def __init__(self, report: Path, folder: Path, year: int) -> None:
        self.report = report
        self.workbook = folder / "matches.xlsx"
        self.year = year
        self.calls: list[str] = []
        self.original: dict[str, object] = {}
        self.workbook_bytes = b""

    def cell_reader(self, task: CellTask, role: AgentRole) -> AgentRun:
        self.calls.append(role)
        if role == "proposer":
            data = json.loads(self.report.read_bytes())
            self.original = data.get("survey", data)
            self.workbook_bytes = self.workbook.read_bytes()
        nodes = {node.text: node.id for node in task.nodes}
        response = {
            "task_sha256": task.fingerprint,
            "decision": "select",
            "selection": {
                "account": nodes["현금및현금성자산"],
                "header": nodes["제9기"],
                "value": nodes["700"],
                "period": nodes[f"제9기 {self.year}.12.31 현재"],
                "unit": nodes["(단위:원)"],
            },
            "reason": "Synthetic annual report",
        }
        return AgentRun(role, json.dumps(response), "synthetic")

    def statement_reader(self, task: StatementReviewTask) -> AgentRun:
        self.calls.append(task.corp_code)
        response = {
            "task_sha256": task.fingerprint,
            "decision": "abstain",
            "balance_sheet": None,
            "cash_flow": None,
        }
        return AgentRun("statement", json.dumps(response), "synthetic")


@pytest.mark.parametrize("sliced", [False, True])
def test_parent_readers_run_after_save_and_only_change_sidecars(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, sliced: bool
) -> None:
    _with_closing_cash(monkeypatch, 599)
    source = ReviewSources()
    root = tmp_path / "root"
    configure(monkeypatch, source, root)
    plan = json.loads(os.environ["UNIVERSE_CASH_CONFIG"])
    plan["execution"].update(max_api_requests=None, max_web_requests=None, max_companies=2)
    monkeypatch.setenv("UNIVERSE_CASH_CONFIG", json.dumps(plan))
    folder, report = root, root / "report.json"
    if sliced:
        assert runner.main() == 0
        pin = json.loads(report.read_bytes())["checkpoint"]["sha256"]
        plan["slice"] = {"roster_sha256": pin, "start_index": 0, "max_batches": 1}
        output = tmp_path / "slice"
        monkeypatch.setenv("UNIVERSE_CASH_CONFIG", json.dumps(plan))
        monkeypatch.setenv("OUTPUT_DIR", str(output))
        monkeypatch.setenv("REUSE_DIR", str(root))
        folder, report = output / "batches/000000", output / "slice.json"

    parent = ParentReview(report, folder, source.today.year - 1)
    assert runner.main(review=parent) == 0
    assert parent.calls == ["proposer", "reviewer", "00000002"]
    data = json.loads(report.read_bytes())
    survey = data.get("survey", data)
    assert survey["counts"]["needs_review"] == 2 and survey["counts"]["document_match"] == 0
    assert survey["companies"] == parent.original["companies"]
    assert survey["counts"] == parent.original["counts"]
    assert parent.workbook_bytes == parent.workbook.read_bytes()
    (cell,) = json.loads((folder / "cell-reviews.json").read_bytes())["companies"]
    assert cell["corp_code"] == "00000001" and cell["status"] == "document_match"
    assert cell["query_result"]["selected_report"]["amount_krw"] == "700"
    (statement,) = json.loads((folder / "statement-reviews.json").read_bytes())["companies"]
    assert statement["corp_code"] == "00000002" and statement["status"] == "abstained"


@pytest.mark.parametrize("mode", ["default", "actions", "stopped", "as_of", "financial"])
def test_runner_leaves_sessions_disabled_outside_eligible_runs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mode: str
) -> None:
    _with_closing_cash(monkeypatch, 599)
    source = ReviewSources()
    folder = tmp_path / "bounded"
    configure(monkeypatch, source, folder)
    year = source.today.year - 1
    plan = config()
    targets = ["00000001", "00000002"]
    if mode == "actions":
        monkeypatch.setenv("GITHUB_ACTIONS", "true")
    if mode == "stopped":
        targets.append("00000003")
    if mode == "as_of":
        plan.update(mode="as_of", as_of=f"{year}-12-31", max_age_months=0)
    if mode == "financial":
        plan.update(financial_api_business_year=str(year))
    plan.update(max_companies=len(targets), target_codes=targets)
    monkeypatch.setenv("HISTORY_START", source.today.replace(day=1).isoformat())
    monkeypatch.setenv("UNIVERSE_CASH_CONFIG", json.dumps(plan))

    parent = ParentReview(folder / "report.json", folder, year)
    status = runner.main() if mode == "default" else runner.main(review=parent)
    assert not parent.calls and not list(folder.rglob("*-reviews.json"))
    if mode == "actions":
        assert status == 1 and not source.calls and not source.web_calls
        return
    assert status == (2 if mode == "stopped" else 0)
    result = json.loads(parent.report.read_bytes())
    if mode == "stopped":
        assert result["stop_reason"] == "rate_limit"
    assert result["survey"]["companies"][1]["reason"] == "cash_statement_amount_mismatch"
