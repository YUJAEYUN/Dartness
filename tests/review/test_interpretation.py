"""Synthetic adversarial responses, not a model accuracy evaluation."""

import json
from dataclasses import replace

import pytest

from dartness.review.interpretation import (
    AgentExecutionError,
    AgentRole,
    AgentRun,
    InterpretationTask,
    review_interpretation,
)


def task() -> InterpretationTask:
    return InterpretationTask(
        "cash",
        "cash-table-region-v1",
        "Find the requested table",
        "https://dart.fss.or.kr/dsaf001/main.do?rcpNo=20260318001361",
        "a" * 64,
        "현금및현금성자산 123 원 / 전기 456 원",
        (("corp_code", "00113128"), ("receipt", "20260318001361")),
    )


def response(t: InterpretationTask, **changes: object) -> str:
    value: dict[str, object] = {
        "task_sha256": t.fingerprint,
        "decision": "select",
        "start": 0,
        "end": len(t.source_text),
        "anchor": t.source_text[:10],
        "reason": "source region",
    }
    value.update(changes)
    return json.dumps(value, ensure_ascii=False)


def test_separate_sessions_receive_only_the_same_immutable_task() -> None:
    t = task()
    calls: list[AgentRole] = []

    def execute(given: InterpretationTask, role: AgentRole) -> AgentRun:
        assert given is t
        calls.append(role)
        return AgentRun(role, response(given), "test")

    audit = review_interpretation(t, execute)
    assert calls == ["proposer", "reviewer"]
    assert audit.selection == (0, len(t.source_text))
    assert audit.to_dict()["semantic_truth_guaranteed"] is False
    assert "source region" not in json.dumps(audit.to_dict())


@pytest.mark.parametrize(
    "changes",
    [
        {"amount_krw": "50000000000"},
        {"matches": True},
        {"task_sha256": "b" * 64},
        {"anchor": "invented source"},
        {"start": True},
        {"start": -1},
        {"end": 10000},
        {"decision": "abstain"},
        {"reason": ""},
    ],
)
def test_invalid_model_data_never_becomes_a_selection(changes: dict[str, object]) -> None:
    t = task()
    audit = review_interpretation(
        t, lambda given, role: AgentRun(role, response(given, **changes), "test")
    )
    assert audit.selection is None
    assert len(audit.runs) == 1


def test_duplicate_keys_are_rejected() -> None:
    t = task()
    raw = response(t)[:-1] + ', "start": 0}'
    assert (
        review_interpretation(t, lambda given, role: AgentRun(role, raw, "test")).selection is None
    )


def test_reused_session_is_not_independent_review() -> None:
    audit = review_interpretation(
        task(), lambda given, role: AgentRun("same", response(given), "test")
    )
    assert audit.selection is None and audit.reason == "review_session_reused"


def test_disagreement_abstention_and_execution_failure_hold() -> None:
    def disagree(t: InterpretationTask, role: AgentRole) -> AgentRun:
        return AgentRun(role, response(t, end=len(t.source_text) - (role == "reviewer")), "test")

    assert review_interpretation(task(), disagree).reason == "agents_disagree"
    audit = review_interpretation(
        task(),
        lambda t, role: AgentRun(
            role, response(t, decision="abstain", start=None, end=None, anchor=None), "test"
        ),
    )
    assert audit.selection is None and audit.reason == "proposer_abstained"

    def fail(t: InterpretationTask, role: AgentRole) -> AgentRun:
        raise AgentExecutionError("unavailable")

    assert review_interpretation(task(), fail).reason == "proposer_execution_unavailable"


@pytest.mark.parametrize(
    "context", [(), (("other", "value"),), (("corp_code", "bad"), ("receipt", "20260318001361"))]
)
def test_source_identity_is_required(context: tuple[tuple[str, str], ...]) -> None:
    with pytest.raises(ValueError, match="identity"):
        replace(task(), context=context)


def test_every_source_or_context_change_invalidates_old_response() -> None:
    original = task()
    changed = replace(original, source_text=original.source_text + " changed")
    audit = review_interpretation(
        changed, lambda given, role: AgentRun(role, response(original), "test")
    )
    assert audit.reason == "proposer_response_task_mismatch"


def test_missing_receipt_and_credentials_cannot_be_sent_to_model() -> None:
    with pytest.raises(ValueError):
        replace(task(), source_url="https://opendart.fss.or.kr/api/document.xml?crtfc_key=secret")


def test_deeply_nested_json_holds_instead_of_crashing_query() -> None:
    raw = "[" * 16000 + "]" * 16000
    audit = review_interpretation(task(), lambda t, role: AgentRun(role, raw, "synthetic"))
    assert audit.selection is None and audit.reason == "proposer_response_json"
