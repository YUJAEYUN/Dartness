"""Synthetic failures at the runner, sample and cell review boundaries."""

import hashlib
import json
from dataclasses import replace
from pathlib import Path

import pytest

from dartness import universe_cash_runner as runner
from dartness.cash.contract import CashNeedsReview
from dartness.cash.verification.cell_review import CellTask, review_cells
from dartness.disclosures.responses import CollectionError
from dartness.review.interpretation import AgentExecutionError, AgentRole, AgentRun
from dartness.small_cash_e2e import run_sample
from tests.cash.test_cash_checkpoint import ThreeCompanies
from tests.cash.verification.test_cash_cell_review import choose, prepared
from tests.cash.workflows.test_checkpoint_runner import configure


def test_interrupted_body_counts_on_resume_but_is_not_a_saved_source(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = ThreeCompanies()
    parent = tmp_path / "interrupted"
    configure(monkeypatch, source, parent)

    def interrupt(url: str) -> bytes:
        raise KeyboardInterrupt

    monkeypatch.setattr(runner, "fetch_dart_viewer", interrupt)
    assert runner.main() == 130
    progress = json.loads((parent / "progress.json").read_text())
    assert progress["status"] == "interrupted"
    last = progress["requests"][-1]
    assert source.receipt(1) in last["url"] and "file" not in last
    checkpoint = progress["checkpoint"]
    assert checkpoint["web_reserved_total"] == 1
    assert checkpoint["sources_saved"] == 0 and checkpoint["sources_pending"] == 3
    assert not (parent / "report.json").exists() and not (parent / "matches.xlsx").exists()

    child = tmp_path / "resumed"
    configure(monkeypatch, source, child, pin=checkpoint["sha256"], reuse=parent)
    assert runner.main() == 0
    report = json.loads((child / "report.json").read_text())
    assert report["checkpoint"]["web_reserved_total"] == 2
    assert report["checkpoint"]["web_reserved_this_attempt"] == 1
    assert report["survey"]["counts"]["document_match"] == 1
    assert report["survey"]["counts"]["not_processed"] == 2


def test_sample_keeps_both_sources_when_first_financial_request_fails(tmp_path: Path) -> None:
    source = ThreeCompanies()

    def fetch(endpoint: str, params: dict[str, str]) -> bytes:
        if endpoint == "fnlttSinglAcntAll.json":
            assert len(source.web_calls) == 2
            raise CollectionError("rate_limit")
        payload = source.fetch(endpoint, params)
        if endpoint == "company.json":
            return json.dumps({**json.loads(payload), "corp_code": params["corp_code"]}).encode()
        return payload

    with pytest.raises(CollectionError, match="rate_limit"):
        run_sample(
            fetch,
            source.web,
            ("200002", "100001"),
            source.today.replace(day=1),
            source.today,
            output=tmp_path,
            financial_api_business_year=str(source.today.year - 1),
        )
    *completed, failed = json.loads((tmp_path / "requests.json").read_text())["requests"]
    assert len(completed) == 9  # Registry, then profile, listing, archive and body per stock.
    for row in completed:
        assert hashlib.sha256((tmp_path / row["file"]).read_bytes()).hexdigest() == row["sha256"]
    assert failed["endpoint"] == "fnlttSinglAcntAll.json"
    assert failed["parameters"]["corp_code"] == "00000002"
    assert failed["failure"] == "rate_limit" and not (tmp_path / failed["file"]).exists()
    assert not (tmp_path / "matches.xlsx").exists()


@pytest.mark.parametrize("timeout", [False, True])
def test_reviewer_failure_preserves_only_received_responses(timeout: bool) -> None:
    task, evidence, previous = prepared()
    received: list[str] = []

    def execute(current: CellTask, role: AgentRole) -> AgentRun:
        run = choose(current, role)
        if role == "reviewer":
            if timeout:
                raise AgentExecutionError("timeout")
            run = replace(run, response='{"decision":"select",' + run.response[1:])
        received.append(hashlib.sha256(run.response.encode()).hexdigest())
        return run

    value, audit = review_cells(task, previous.query, "individual", evidence, previous, execute)
    reason = "cell_execution_timeout" if timeout else "invalid_cell_agent_response"
    assert (
        isinstance(value, CashNeedsReview)
        and value.detail == f"{previous.detail};cell_review:{reason}"
    )
    assert audit.reason == reason and audit.selection is None
    outcomes = [("proposer", "selected")]
    if not timeout:
        outcomes.append(("reviewer", "invalid_response"))
    assert [(r.role, r.outcome) for r in audit.runs] == outcomes
    assert [r.response_sha256 for r in audit.runs] == received


def test_agreed_wrong_period_is_reported_before_invalid_unit() -> None:
    task, evidence, previous = prepared()
    positions = {n.text: n.id for n in task.nodes}

    def wrong_selection(current: CellTask, role: AgentRole) -> AgentRun:
        run = choose(current, role)
        reply = json.loads(run.response)
        reply["selection"].update(
            period=positions["제0기2024.12.31현재"], unit=positions["재무상태표"]
        )
        return replace(run, response=json.dumps(reply))

    value, audit = review_cells(
        task, previous.query, "individual", evidence, previous, wrong_selection
    )
    assert [r.outcome for r in audit.runs] == ["selected", "selected"]
    assert isinstance(value, CashNeedsReview)
    assert value.detail == f"{previous.detail};cell_review:cell_period_mismatch"
    assert audit.reason == "cell_period_mismatch" and audit.selection is None
