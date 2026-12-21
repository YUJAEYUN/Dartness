"""Synthetic offline routing. No readers, saved private data or external providers."""

import json
from dataclasses import replace
from hashlib import sha256

import pytest

from dartness.cash.verification.cell_review import CellTask
from dartness.cash.verification.statement_review import StatementReviewTask
from dartness.cash.workflows.survey import CashSurveySources, query_cash_survey
from dartness.cash.workflows.universe import UniverseCashResult
from scripts.cash_review_queue import cash_review_queue, public_review_tasks
from tests.cash.verification.test_cash_statement_comparison import paired_report
from tests.cash.workflows.test_cash_survey import roster
from tests.cash.workflows.test_latest_cash import CORP, body, history_for, request
from tests.cash.workflows.test_latest_cash_cell_review import MINIMUM
from tests.review.test_cash_batch_review import review_case


def test_queue_includes_each_open_company_once_without_copying_diagnostics() -> None:
    rows = [
        {"corp_code": "00000004", "status": "document_non_match"},
        {"corp_code": "00000002", "status": "needs_review", "reason": "private notes"},
        {"corp_code": "00000003", "status": "document_match"},
        {
            "corp_code": "00000001",
            "status": "not_processed",
            "reason": "provider_stopped",
            "current_name": "private name",
        },
    ]
    assert (
        cash_review_queue(rows)
        == cash_review_queue(reversed(rows))
        == [
            {
                "corp_code": "00000001",
                "status": "not_processed",
                "reason": "provider_stopped",
                "candidate_receipts": [],
                "action": "check_provider",
            },
            {
                "corp_code": "00000002",
                "status": "needs_review",
                "reason": "other",
                "candidate_receipts": [],
                "action": "unresolved",
            },
        ]
    )


@pytest.mark.parametrize(
    "reason,action",
    [
        ("network_error", "check_provider"),
        ("missing_file", "collect_sources"),
        ("archive_hash_mismatch", "collect_sources"),
        ("correction_binding_unresolved:private", "check_correction"),
        ("unsupported_periodic_filing", "check_filing_history"),
        ("withdrawal_or_order_requires_review", "check_filing_history"),
        ("no_periodic_sources_in_captured_history", "no_eligible_filing"),
        ("xbrl_cash_fact_conflict", "compare_evidence"),
        ("document_viewer_amount_mismatch", "compare_evidence"),
        ("source_incomplete:private", "compare_evidence"),
    ],
)
def test_next_step_is_specific_and_never_exposes_free_text(reason: str, action: str) -> None:
    (row,) = cash_review_queue([{"corp_code": CORP, "status": "needs_review", "reason": reason}])
    assert row["action"] == action
    assert "private" not in json.dumps(row)


def test_only_an_archive_bound_to_its_issuer_and_official_receipt_is_listed() -> None:
    receipt = "20261116000421"
    row = {
        "corp_code": CORP,
        "receipt": receipt,
        "source_url": "https://dart.fss.or.kr/dsaf001/main.do?rcpNo=" + receipt,
    }
    archives = [
        {**row, "receipt": "private"},
        {**row, "corp_code": "00000001", "receipt": "20261116000422"},
        {**row, "source_url": "https://example.invalid/private", "receipt": "20261116000423"},
        row,
        row,
    ]
    company = {
        "corp_code": CORP,
        "status": "needs_review",
        "reason": "same_day_publication_ambiguous",
        "query_result": {"input_archives": archives, "selected_receipt": "private"},
    }
    (item,) = cash_review_queue([company])
    assert item["candidate_receipts"] == [receipt] and "private" not in json.dumps(item)
    for bad in (company, {**company, "corp_code": "private"}, {**company, "status": "private"}):
        with pytest.raises(ValueError, match="cash_review_company_identity_or_status"):
            cash_review_queue([company, bad])


def batch(statement: bool) -> tuple[UniverseCashResult, dict[str, str]]:
    source = review_case()
    if statement:
        filing = paired_report()
        source = CashSurveySources(
            "separate",
            history_for((filing.disclosure,)),
            (filing,),
            (body(filing),),
            latest_period_only=True,
        )
    survey = query_cash_survey(
        request(None), roster(), "standalone", MINIMUM, {CORP: source}, max_companies=1
    )
    archive = source.reports[0]
    public = {archive.disclosure.receipt: sha256(archive.archive).hexdigest()}
    return UniverseCashResult(survey, (CORP,), 0, 0, ((CORP, source),)), public


@pytest.mark.parametrize("statement", [True, False])
def test_only_approved_sources_can_prepare_blind_tasks_without_changing_results(
    statement: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    result, pins = batch(statement)
    before = result.to_dict()
    rows = cash_review_queue(entry.to_dict() for entry in result.survey.entries)
    (held,) = [r for r in rows if r["corp_code"] == CORP]
    assert held["action"] == ("check_statement_review" if statement else "check_cell_review")
    assert held["candidate_receipts"] == list(pins)
    tasks = public_review_tasks(result, public_archives=pins)
    assert list(tasks) == [CORP]
    task = tasks[CORP]
    assert isinstance(task, StatementReviewTask if statement else CellTask)
    prompt = task.prompt() if isinstance(task, StatementReviewTask) else task.prompt("proposer")
    assert "minimum_krw" not in prompt and "needs_review" not in prompt
    assert result.to_dict() == before
    assert public_review_tasks(result, public_archives={}) == {}
    assert public_review_tasks(result, public_archives=dict.fromkeys(pins, "0" * 64)) == {}
    assert (
        public_review_tasks(replace(result, stop_reason="rate_limit"), public_archives=pins) == {}
    )
    assert public_review_tasks(replace(result, collected_sources=()), public_archives=pins) == {}
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    assert public_review_tasks(result, public_archives=pins) == {}


@pytest.mark.parametrize("statement", [True, False])
def test_an_approved_zip_does_not_authorize_a_changed_main_page(
    statement: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    result, pins = batch(statement)
    ((code, source),) = result.collected_sources
    (original,) = source.bodies
    changed = replace(source, bodies=(replace(original, payload=original.payload + b" "),))
    result = replace(result, collected_sources=((code, changed),))
    assert not public_review_tasks(result, public_archives=pins)
