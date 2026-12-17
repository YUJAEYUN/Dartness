"""Synthetic full-history fallback with a conflict in the only available comparison column."""

import json
from pathlib import Path
from urllib.parse import urlsplit

import pytest

from scripts.assemble_cash_evaluation import assemble_cash_evaluation
from tests.cash.workflows import test_checkpoint_runner
from tests.cash.workflows.test_intake_cash_execution import intake
from tests.cash.workflows.test_latest_period_scope import comparison_only
from tests.evaluation.test_assemble_cash_evaluation import WithNoFiling, _run_inputs


def test_assembly_replays_the_held_comparison_column_at_its_own_date(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fetch = WithNoFiling.fetch
    web = WithNoFiling.web

    def comparison_archive(source: WithNoFiling, endpoint: str, params: dict[str, str]) -> bytes:
        payload = fetch(source, endpoint, params)
        receipt = source.receipt(2)
        if endpoint == "document.xml" and params["rcept_no"] == receipt:
            return comparison_only(payload, receipt, source.today.year - 1)
        return payload

    def comparison_viewer(source: WithNoFiling, url: str) -> bytes:
        page = web(source, url)
        if urlsplit(url).path == "/report/viewer.do":
            assert page.count(b"<td>600</td>") == 1
            return page.replace(b"<td>600</td>", b"<td>599</td>")
        return page

    monkeypatch.setattr(WithNoFiling, "fetch", comparison_archive)
    monkeypatch.setattr(WithNoFiling, "web", comparison_viewer)
    monkeypatch.setattr(test_checkpoint_runner, "intake", lambda: intake(max_age_months=36))
    monkeypatch.setattr(
        test_checkpoint_runner, "covering_history_start", lambda day: f"{day.year - 3}-01-01"
    )
    data = _run_inputs(tmp_path, monkeypatch, include_review=True)
    held = json.loads((data.first / "slice.json").read_text())["companies"][0]
    assert held["status"] == "needs_review" and held["reason"] == "document_viewer_amount_mismatch"
    assert held["query_result"]["run_scope"] == "captured_history_periodic_reports"
    selected = held["query_result"]["selected_report"]
    assert selected["amount_krw"] is None
    assert selected["viewer_conflict"] == {
        "document_krw": "600",
        "viewer_krw": "599",
        "difference_krw": "1",
    }

    output = tmp_path / "assembled"
    assemble_cash_evaluation(data.root, data.pin, data.history_start, (data.first,), output)
    survey = json.loads((output / "report.json").read_text())["survey"]
    assert survey["companies"][1] == held
    assert selected["document_amount"]["as_of"] == f"{data.execution_date.year - 2}-12-31"
    assert survey["counts"]["needs_review"] == 1
