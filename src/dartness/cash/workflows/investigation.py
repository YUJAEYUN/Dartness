"""Opt-in evidence for a held latest filing. No write access to the decision or export."""

from hashlib import sha256
from typing import TypedDict

from dartness.cash.contract import CashScope
from dartness.cash.evidence import STATEMENT_CONFLICT
from dartness.cash.extraction.candidates import StoredCashReport
from dartness.cash.extraction.xbrl import CashFacts, read_cash_facts
from dartness.cash.verification.flow_history import compare_flows
from dartness.cash.verification.statement_review import StatementReader, review_statement_conflict
from dartness.cash.workflows.financial_routing import api_report_code
from dartness.cash.workflows.latest import (
    LatestCashResult,
    _listed_archives,
    _metadata,
    periodic_candidates,
)
from dartness.disclosures.document import NativeReportMetadata
from dartness.disclosures.responses import check_provider_error
from dartness.disclosures.types import Fetch


class Investigation(TypedDict):
    status: str
    reason: str | None
    receipt: str
    current: dict[str, object]
    previous: dict[str, object] | None
    native_comparison: str
    comparison: dict[str, object] | None
    review: dict[str, object] | None


def _pinned(result: LatestCashResult) -> tuple[StoredCashReport, NativeReportMetadata]:
    validity = result.validity
    if not result.latest_period_only or result.status != "needs_review" or not validity:
        raise ValueError("verified_latest_hold_required")
    if result.reason != STATEMENT_CONFLICT and not (result.reason or "").startswith(
        "source_incomplete:"
    ):
        raise ValueError("cash_extraction_hold_required")
    archives = _listed_archives(result.request, result.history, result.inputs, True)
    receipt = validity.get("receipt")
    if not isinstance(receipt, str) or receipt not in archives:
        raise ValueError("pinned_filing_required")
    source = archives[receipt]
    meta = _metadata(source)
    if (
        source.disclosure.corp_code != result.request.key.corp_code
        or sha256(source.archive).hexdigest() != validity["archive_sha256"]
        or meta.period_end.isoformat() != validity["period_end"]
        or (result.report and result.report.disclosure != source.disclosure)
    ):
        raise ValueError("pinned_filing_mismatch")
    return source, meta


def _prior_metadata(
    result: LatestCashResult, current: NativeReportMetadata, prior: StoredCashReport
) -> NativeReportMetadata:
    meta = _metadata(prior)
    row = prior.disclosure
    if (
        meta.period_start != current.period_start
        or meta.period_end >= current.period_end
        or row.corp_code != result.request.key.corp_code
        or meta.correction
        or "정정" in row.report_name
        or "정" in row.remarks
        or "철" in row.remarks
    ):
        raise ValueError("incomparable_prior_filing")
    history = result.history.replay(result.request.run.executed_at)
    period = meta.period_end.strftime("(%Y.%m)")
    family = [d for d in periodic_candidates(history.items) if period in d.report_name]
    if family != [row]:
        raise ValueError("unverified_prior_filing")
    return meta


def _collect(
    source: StoredCashReport, meta: NativeReportMetadata, scope: CashScope, fetch: Fetch
) -> CashFacts:
    receipt = source.disclosure.receipt
    endpoint = "fnlttXbrl.xml"
    payload = fetch(endpoint, {"rcept_no": receipt, "reprt_code": api_report_code(meta)})
    check_provider_error(endpoint, payload)
    return read_cash_facts(
        payload,
        receipt=receipt,
        corp_code=source.disclosure.corp_code,
        basis=scope,
        start=meta.period_start,
        end=meta.period_end,
    )


def _agreement(result: LatestCashResult, facts: CashFacts) -> str:
    comparison = result.report.statement_comparison if result.report else None
    if not comparison or not comparison.cash_flow:
        return "not_compared"
    pairs = (
        (facts.balance, comparison.balance_sheet.amount_krw),
        (facts.closing, comparison.cash_flow.amount_krw),
    )
    if any(found is not None and found != original for found, original in pairs):
        return "mismatch"
    if any(found is None for found, _ in pairs):
        return "not_compared"
    return "matches_each_statement"


def investigate_held_cash(
    result: LatestCashResult,
    fetch: Fetch,
    *,
    previous: StoredCashReport | None = None,
    reader: StatementReader | None = None,
) -> Investigation:
    """Fetch only on explicit request. The parent provides its metered, keyed transport."""
    source, meta = _pinned(result)
    prior_meta = _prior_metadata(result, meta, previous) if previous else None
    scope: CashScope = (
        "consolidated" if result.request.key.basis == "consolidated" else "standalone"
    )
    current = _collect(source, meta, scope, fetch)
    native = _agreement(result, current)
    prior = None
    checks: dict[str, object] | None = None
    flow, previous_flow = current.flow, None
    if flow and native != "mismatch":
        if previous and prior_meta:
            prior = _collect(previous, prior_meta, scope, fetch)
            previous_flow = prior.flow
        comparison = compare_flows(flow, previous_flow)
        checks = {
            "unexplained": str(comparison.unexplained),
            "repeats_closing": comparison.repeats_closing if previous_flow else None,
            "repeats_activities": comparison.repeats_activities if previous_flow else None,
        }
    review = None
    if result.report and reader:
        review = review_statement_conflict(
            result.report, source.archive, reader, prior=previous_flow
        )
    return Investigation(
        status="needs_review",
        reason=result.reason,
        receipt=current.receipt,
        current=current.to_dict(),
        previous=prior.to_dict() if prior else None,
        native_comparison=native,
        comparison=checks,
        review=review,
    )
