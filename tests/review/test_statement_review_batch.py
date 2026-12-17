"""A statement review is an optional side record. It never advances the survey result."""

import json
from datetime import timedelta
from pathlib import Path

import pytest

from dartness.cash.verification.statement_review import StatementReviewTask
from dartness.cash.workflows.full_evaluation import CashSliceOptions, run_cash_slice
from dartness.disclosures.responses import ProviderStopped
from dartness.review.interpretation import AgentRun
from tests.evaluation.test_assemble_cash_evaluation import WithNoFiling
from tests.evaluation.test_assembly_statement_conflict import _with_closing_cash
from tests.evaluation.test_full_cash_evaluation import NOW, PIN, bound, pinned_setup


@pytest.mark.parametrize("mode", ["off", "once", "late", "provider_stop", "agree"])
def test_batch_reviews_only_conflicts_after_persist_and_never_promotes_them(
    mode: str, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    checkpoint = tmp_path / "root.json"
    request = bound(max_companies=3)
    pinned_setup(monkeypatch, checkpoint, request)
    provider = WithNoFiling()
    _with_closing_cash(monkeypatch, 700 if mode == "agree" else 599)
    calls: list[str] = []
    artifacts: dict[str, bytes] = {}

    def fetch(endpoint: str, parameters: dict[str, str]) -> bytes:
        if mode == "provider_stop" and parameters.get("corp_code") == "00000003":
            raise ProviderStopped("rate_limit")
        return provider.fetch(endpoint, parameters)

    def review(task: StatementReviewTask) -> AgentRun:
        assert artifacts["batches/000000/matches.xlsx"]
        assert json.loads(artifacts["slice.json"])["next_index"] == 3
        calls.append(task.corp_code)
        return AgentRun(
            "test",
            json.dumps(
                {
                    "task_sha256": task.fingerprint,
                    "decision": "abstain",
                    "balance_sheet": None,
                    "cash_flow": None,
                }
            ),
            "synthetic",
        )

    stop = run_cash_slice(
        request,
        CashSliceOptions(PIN, 0, 1),
        checkpoint,
        fetch=fetch,
        web=provider.web,
        clock=lambda: NOW + timedelta(minutes=49 if calls and mode == "late" else 0),
        save=artifacts.__setitem__,
        statement_review=review if mode != "off" else None,
    )
    assert stop == {"late": "cash_slice_time_budget", "provider_stop": "rate_limit"}.get(mode)
    company = json.loads(artifacts["slice.json"])["companies"][1]
    if mode != "agree":
        assert company["reason"] == "cash_statement_amount_mismatch"
        assert company["status"] == "needs_review"
    path = "batches/000000/statement-reviews.json"
    if mode in {"once", "late"}:
        assert calls == ["00000002"]
        side = json.loads(artifacts[path])
        assert side["tool_permission_isolation"] == "not_attested"
        (entry,) = side["companies"]
        assert entry["corp_code"] == "00000002"
        assert entry["status"] == ("timeout" if mode == "late" else "abstained")
    else:
        assert not calls and path not in artifacts
