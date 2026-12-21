"""Route unresolved cash rows offline. Only a trusted parent may authorize public source tasks."""

import os
import re
from collections.abc import Iterable, Mapping
from hashlib import sha256

from dartness.cash.contract import CashTableIssue
from dartness.cash.evidence import STATEMENT_CONFLICT
from dartness.cash.verification.cell_review import CellTask
from dartness.cash.verification.statement_review import StatementReviewTask, statement_review_task
from dartness.cash.workflows.latest import LatestCashResult, latest_cell_task
from dartness.cash.workflows.survey import CashSurveySources, _held_sources
from dartness.cash.workflows.universe import UniverseCashResult
from dartness.disclosures.bundle import collection_object
from dartness.disclosures.responses import CollectionError
from scripts.cash_review_output import _candidate_receipts, _review_reason

# Only fixed codes may leave the saved report. Provider detail and parser messages stay local.
_ACTIONS = {
    "check_provider": (
        "provider_stopped",
        "authentication",
        "maintenance",
        "rate_limit",
        "ip_restricted",
        "network_error",
        "http_error",
        "viewer_rate_limit",
        "viewer_transport_error",
    ),
    "collect_sources": (
        "source_bundle_missing",
        "missing_amount_highlight",
        "company_limit_reached",
        "archive_hash_mismatch",
        "missing_file",
        "no_data",
        "universe_cash_api_budget",
        "universe_cash_web_budget",
    ),
    "check_correction": (
        "correction_pair_evidence_required",
        "unsupported_correction_family",
        "correction_unresolved",
        "same_day_publication_ambiguous",
        "attachment_history_mismatch",
    ),
    "check_filing_history": (
        "unsupported_periodic_filing",
        "withdrawal_or_order_requires_review",
        "body_listing_history_mismatch",
        "financial_api_selected_source_mismatch",
    ),
    "no_eligible_filing": ("no_periodic_sources_in_captured_history", "period_unavailable"),
    "compare_evidence": (
        "independent_evidence_missing",
        "source_incomplete",
        "document_viewer_amount_mismatch",
        "api_viewer_amount_mismatch",
        "balance_group_unresolved",
        "issuer_reference_unverified",
        "xbrl_unresolved",
        "xbrl_cash_fact_conflict",
        "xbrl_duplicate_cash_facts",
        "xbrl_no_corresponding_krw_fact",
        "xbrl_native_pair_unverified",
        "xbrl_native_pair_unit_conflict",
        CashTableIssue.CONFLICT,
        CashTableIssue.AMOUNT_UNIT,
        CashTableIssue.ACCOUNT,
    ),
    "check_statement_review": (STATEMENT_CONFLICT,),
    "check_cell_review": (CashTableIssue.COLUMN,),
}
_ACTION = {reason: action for action, reasons in _ACTIONS.items() for reason in reasons}


def _reason(company: dict[str, object]) -> str:
    raw = company.get("reason")
    code = raw.partition(":")[0] if isinstance(raw, str) else ""
    if code in _ACTION and code != "source_incomplete":
        return code
    if code.startswith("xbrl_"):
        return "xbrl_unresolved"
    if raw == "source_incomplete:병합 셀은 지원하지 않습니다" and "review_reason" not in company:
        return CashTableIssue.COLUMN.value
    known = _review_reason(company)
    return code if known == "other" and code == "source_incomplete" else known


def cash_review_queue(companies: Iterable[object]) -> list[dict[str, object]]:
    """Build a diagnostic queue, never a reader prompt or a replacement financial result."""
    seen: set[str] = set()
    queue: dict[str, dict[str, object]] = {}
    for item in companies:
        company = collection_object(item)
        code, status = company.get("corp_code"), company.get("status")
        if (
            not isinstance(code, str)
            or not re.fullmatch(r"[0-9]{8}", code)
            or code in seen
            or status
            not in ("document_match", "document_non_match", "needs_review", "not_processed")
        ):
            raise ValueError("cash_review_company_identity_or_status")
        seen.add(code)
        if status in ("needs_review", "not_processed"):
            reason = _reason(company)
            queue[code] = {
                "corp_code": code,
                "status": status,
                "reason": reason,
                "candidate_receipts": sorted(_candidate_receipts(company)),
                "action": _ACTION.get(reason, "unresolved"),
            }
    return [queue[code] for code in sorted(queue)]


def _public_task(
    latest: LatestCashResult, source: CashSurveySources, pins: Mapping[str, str]
) -> CellTask | StatementReviewTask | None:
    proof = latest.validity or {}
    receipt = proof.get("receipt")
    if (
        not isinstance(receipt, str)
        or latest.financial_api_requested
        or not latest.latest_period_only
    ):
        return None
    files = [item for item in source.reports if item.disclosure.receipt == receipt]
    bodies = [item for item in source.bodies if item.receipt == receipt]
    if len(files) != 1 or len(bodies) != 1:
        return None
    archive, body = files[0], bodies[0]
    pin = sha256(archive.archive).hexdigest()
    if (
        pins.get(receipt) != pin
        or proof.get("archive_sha256") != pin
        or proof.get("body_response_sha256") != sha256(body.payload).hexdigest()
        or proof.get("body_observed_at") != body.observed_at.isoformat()
    ):
        return None
    report = latest.report
    if report is None:
        return latest_cell_task(latest, source.basis, source.bodies)
    if report.disclosure != archive.disclosure or report.failure != STATEMENT_CONFLICT:
        return None
    try:
        return statement_review_task(report, archive.archive)
    except (ValueError, CollectionError):
        # The source is unavailable or too large. Keep its hold in the diagnostic queue.
        return None


def public_review_tasks(
    result: UniverseCashResult, *, public_archives: Mapping[str, str]
) -> dict[str, CellTask | StatementReviewTask]:
    """Prepare blind tasks from public receipt-to-ZIP pins supplied separately by the parent.

    Never take authorization from queue rows. Leave session permissions, invocation and
    response validation to the existing native review workflow.
    """
    survey = result.survey
    if (
        os.environ.get("GITHUB_ACTIONS") == "true"
        or result.stop_reason is not None
        or survey.run.request.mode != "latest"
        or survey.scope != "standalone"
        or not public_archives
    ):
        return {}
    sources = dict(result.collected_sources)
    if len(sources) != len(result.collected_sources):
        raise ValueError("duplicate_cash_review_sources")
    return {
        company.corp_code: task
        for company, latest, source in _held_sources(survey, sources)
        if company.corp_code in result.selected_codes
        and (task := _public_task(latest, source, public_archives)) is not None
    }
