"""One blind reader can flag displaced cells but never certify a conflicting filing."""

import json

import pytest
from test_cash_statement_comparison import FLOW, inspect, paired_report

from dartness.cash.verification.statement_review import (
    StatementReviewTask,
    review_statement_conflict,
    statement_review_task,
)
from dartness.interpretation import AgentExecutionError, AgentRun


def answer(task: StatementReviewTask, balance: int = 8, flow: int = 11) -> AgentRun:
    return AgentRun(
        "/root/check",
        json.dumps(
            {
                "task_sha256": task.fingerprint,
                "decision": "select",
                "balance_sheet": balance,
                "cash_flow": flow,
            }
        ),
        "codex",
    )


@pytest.mark.parametrize(
    ("flow", "status"),
    [(11, "same_cells"), (12, "different_cells"), (10, "invalid_response")],
)
def test_blind_reader_sees_both_tables_once_and_cannot_change_amount(
    flow: int, status: str
) -> None:
    source = paired_report()
    result = inspect(source)
    before = result.to_dict()
    calls = []

    def read(task: StatementReviewTask) -> AgentRun:
        calls.append(task.fingerprint)
        prompt = task.prompt()
        assert "기초현금" in prompt and "6,850,340,611" in prompt
        assert "제10기3분기말" in prompt and "단위" in prompt
        assert "주석 6" not in prompt and "cash_statement_amount_mismatch" not in prompt
        assert "difference_krw" not in prompt and "50000000000" not in prompt
        return answer(task, flow=flow)

    audit = review_statement_conflict(result, source.archive, read)
    assert audit and audit["status"] == status
    assert calls == [audit["task_sha256"]]
    assert audit["session_id"] == "/root/check"
    assert audit["semantic_truth_guaranteed"] is False
    assert result.to_dict() == before and result.status == "needs_review"
    assert result.value is None


def test_no_agent_on_agreement_missing_counterpart_or_swapped_document() -> None:
    def forbidden(task: StatementReviewTask) -> AgentRun:
        raise AssertionError("no review permitted")

    conflict = inspect(paired_report())
    for flow in ("", FLOW.replace("292,306,395", "232,751,377")):
        other = paired_report(flow)
        assert review_statement_conflict(inspect(other), other.archive, forbidden) is None
        audit = review_statement_conflict(conflict, other.archive, forbidden)
        assert audit and audit["status"] == "invalid_source"


def test_an_abstention_timeout_and_no_reader_are_distinct() -> None:
    source = paired_report()
    result = inspect(source)
    task = statement_review_task(result, source.archive)
    assert task is not None

    def abstain(item: StatementReviewTask) -> AgentRun:
        assert task == item
        return AgentRun(
            "reader",
            json.dumps(
                {
                    "task_sha256": item.fingerprint,
                    "decision": "abstain",
                    "balance_sheet": None,
                    "cash_flow": None,
                }
            ),
            "codex",
        )

    def failed(item: StatementReviewTask) -> AgentRun:
        raise AgentExecutionError("timeout")

    for reader, status in [(None, "unavailable"), (abstain, "abstained"), (failed, "timeout")]:
        audit = review_statement_conflict(result, source.archive, reader)
        assert audit and audit["status"] == status
        assert audit["task_sha256"] == task.fingerprint


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ('"balance_sheet": 8', '"balance_sheet": true'),
        ('"balance_sheet": 8', '"balance_sheet": -1'),
        ('"balance_sheet": 8', '"balance_sheet": 11111111'),
        ('"balance_sheet": 8', '"balance_sheet": 8, "balance_sheet": 9'),
        ('"decision"', '"amount": 292306395, "decision"'),
        ('"task_sha256": "', '"task_sha256": "other'),
    ],
)
def test_unbound_or_invented_agent_evidence_is_rejected(old: str, new: str) -> None:
    source = paired_report()

    def bad(task: StatementReviewTask) -> AgentRun:
        return AgentRun("reader", answer(task).response.replace(old, new), "codex")

    audit = review_statement_conflict(inspect(source), source.archive, bad)
    assert audit and audit["status"] == "invalid_response"
