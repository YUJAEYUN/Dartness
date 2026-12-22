"""Inspect a specified report using existing source and financial checks; no CLI."""

import hashlib
import re
from dataclasses import dataclass, replace
from datetime import date, datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

from dartness.cash.contract import (
    CashBasis,
    CashEvidence,
    CashNeedsReview,
    CashQuery,
    CashResult,
    CashTableIssue,
    CashValue,
    validate_cash_minimum,
)
from dartness.cash.evidence import STATEMENT_CONFLICT, StatementComparison
from dartness.cash.extraction.document_cash import extract_document_cash, find_cash_source
from dartness.cash.extraction.own_review import (
    OWN_REVIEW_LOCATOR,
    OwnReviewArea,
    find_own_review_area,
    verify_own_cells,
)
from dartness.cash.extraction.table import cash_table_review
from dartness.cash.result import CashReportResult
from dartness.cash.verification.cell_review import (
    CellAudit,
    CellExecutor,
    CellSelection,
    CellTask,
    bound_grid,
    cell_task,
    check_cell_scope,
    review_cells,
)
from dartness.cash.verification.interpretation import interpret_cash_section
from dartness.cash.verification.statements import compare_statements
from dartness.disclosures.document import read_native_metadata
from dartness.disclosures.own_balance import MISSING_BALANCE
from dartness.disclosures.responses import CollectionError, read_archive
from dartness.disclosures.types import Disclosure, ReportSection
from dartness.review.interpretation import AgentExecutionError, AgentExecutor, AgentRole, AgentRun
from dartness.subagent_handoff import RecordedSubagents

OWN_CELL_CONTRACT = "cash-own-cell-selection-v1"
_OWN_QUESTION = (
    "Select source nodes for cash and cash equivalents at the requested date in the company's own "
    "balance sheet. account is the account-name cell of the cash row. value is its amount for the "
    "requested date. period is the node declaring the term number with that closing date. "
    "header is the heading cell directly above value that names the same term. If headings span "
    "several rows, choose the lowest one naming a term. unit is the node declaring the KRW unit. "
    "Abstain if the term numbers and dates disagree or any of these is not printed in the source."
)


@dataclass(frozen=True)
class OwnStatementReview:
    area: OwnReviewArea
    task: CellTask
    evidence: CashEvidence


def replay_cell_review(recorded: RecordedSubagents) -> CellExecutor:
    def read(task: CellTask, role: AgentRole) -> AgentRun:
        if task.fingerprint != recorded.task_sha256:
            raise AgentExecutionError("output_invalid")
        return recorded.proposer if role == "proposer" else recorded.reviewer

    return read


def pending_cell_task(
    value: CashResult | None, basis: CashBasis, section: ReportSection | None
) -> CellTask | None:
    """Only hand off a failure the native cell reviewer can actually revisit."""
    if (
        not isinstance(value, CashNeedsReview)
        or value.reason != "extraction_failed"
        or value.table_issue == CashTableIssue.CONFLICT
        or value.evidence is None
        or section is None
        or section.kind != "tagged_balance"
    ):
        return None
    try:
        task = cell_task(value.query, basis, value.evidence, section)
        check_cell_scope(task.nodes, basis)
    except ValueError:
        # An invalid grid or contradictory title cannot be repaired by selecting cells.
        return None
    return task


def own_statement_review(
    document: bytes, query: CashQuery, basis: CashBasis, evidence: CashEvidence
) -> OwnStatementReview | None:
    """Bound III.4 only when the filing publishes no tagged balance sheet at all."""
    if (
        basis != "standalone"
        or query.scope != "standalone"
        or read_native_metadata(document, periodic=True).period_end != query.as_of
        or b"{XBRL}BS_" in document
    ):
        return None
    area = find_own_review_area(document)
    if area is None:
        return None
    located = replace(evidence, locator=area.balance.locator)
    task = cell_task(
        query, basis, located, area.balance, contract=OWN_CELL_CONTRACT, question=_OWN_QUESTION
    )
    return OwnStatementReview(area, task, located)


def pending_own_task(report: CashReportResult, archive: bytes) -> CellTask | None:
    """Offer an untagged own statement only after the existing code could not read it."""
    if isinstance(report.value, CashValue) or (
        isinstance(report.value, CashNeedsReview)
        and (report.section is None or report.section.kind != "own_statement")
    ):
        return None
    if report.value is None and report.failure != MISSING_BALANCE:
        return None
    if isinstance(report.value, CashNeedsReview) and report.value.reason != "extraction_failed":
        return None
    document = read_archive(archive)[f"{report.disclosure.receipt}.xml"]
    digest = hashlib.sha256(document).hexdigest()
    evidence = _report_evidence(report.disclosure, digest, OWN_REVIEW_LOCATOR)
    review = own_statement_review(document, report.query, report.basis, evidence)
    return review.task if review else None


def _review_own_statement(
    review: OwnStatementReview,
    query: CashQuery,
    basis: CashBasis,
    previous: CashNeedsReview,
    execute: CellExecutor,
) -> tuple[CashResult, CellAudit, StatementComparison | None]:
    """The code re-reads both statements; the agent's pointer alone never confirms a value."""
    pair: list[StatementComparison] = []

    def validate(
        task: CellTask,
        selection: CellSelection,
        query: CashQuery,
        basis: CashBasis,
        evidence: CashEvidence,
    ) -> CashValue:
        bound_grid(task, query, basis, evidence)
        balance, flow = verify_own_cells(review.area, selection.to_dict(), query, basis, evidence)
        pair.append(StatementComparison(balance, flow))
        return balance

    value, audit = review_cells(
        review.task, query, basis, review.evidence, previous, execute, validate=validate
    )
    return value, audit, pair[0] if pair else None


def _validate_inspection(
    disclosure: Disclosure, query: CashQuery, minimum_krw: Decimal, checked_at: datetime
) -> None:
    if not isinstance(disclosure, Disclosure) or not isinstance(query, CashQuery):
        raise ValueError("disclosure_and_cash_query_required")
    if disclosure.corp_code != query.corp_code:
        raise ValueError("request_company_mismatch")
    if not isinstance(checked_at, datetime) or checked_at.utcoffset() is None:
        raise ValueError("aware_check_time_required")
    validate_cash_minimum(minimum_krw)
    if not isinstance(disclosure.receipt, str) or not re.fullmatch(
        r"[0-9]{14}", disclosure.receipt
    ):
        raise ValueError("fourteen_digit_receipt_required")
    if type(disclosure.filed_on) is not date:
        raise ValueError("publication_date_required")
    cutoff = checked_at.astimezone(ZoneInfo("Asia/Seoul")).date()
    if max(disclosure.filed_on, query.as_of) > cutoff:
        raise ValueError("future_publication_or_financial_date")


def _report_evidence(disclosure: Disclosure, digest: str, locator: str) -> CashEvidence:
    return CashEvidence(
        disclosure.source_url,
        digest,
        locator,
        "지정 공시 본문의 명시적 재무상태표 구역",
        disclosure.receipt,
    )


def _find_source(
    document: bytes,
    disclosure: Disclosure,
    digest: str,
    query: CashQuery,
    basis: CashBasis,
    report_code: str,
    reviewing: bool,
) -> ReportSection | OwnStatementReview:
    """Fall back to an untagged own statement only when a reviewer can point at its cells."""
    try:
        return find_cash_source(document, query.corp_code, basis, report_code=report_code)
    except ValueError as error:
        if not reviewing or str(error) != MISSING_BALANCE:
            raise
        evidence = _report_evidence(disclosure, digest, OWN_REVIEW_LOCATOR)
        own = own_statement_review(document, query, basis, evidence)
        if own is None:
            raise
        return own


def _review_held(
    document: bytes,
    source: ReportSection | OwnStatementReview,
    query: CashQuery,
    basis: CashBasis,
    evidence: CashEvidence,
    held: CashNeedsReview,
    execute: CellExecutor,
) -> tuple[ReportSection, CashResult, CellAudit | None, StatementComparison | None]:
    """Choose the review contract for a held amount; an unsupported hold stays unchanged."""
    if isinstance(source, ReportSection):
        own = None
        if source.kind == "own_statement" and held.reason == "extraction_failed":
            own = own_statement_review(document, query, basis, evidence)
        if own is None:
            task = pending_cell_task(held, basis, source)
            if task is None:
                return source, held, None, None
            value, audit = review_cells(task, query, basis, evidence, held, execute)
            return source, value, audit, None
        source = own
    value, own_audit, pair = _review_own_statement(source, query, basis, held, execute)
    return source.area.balance, value, own_audit, pair


def inspect_cash_report(
    disclosure: Disclosure,
    query: CashQuery,
    basis: CashBasis,
    minimum_krw: Decimal,
    archive: bytes,
    checked_at: datetime,
    *,
    report_code: str = "11011",
    interpreter: AgentExecutor | None = None,
    cell_reviewer: CellExecutor | None = None,
) -> CashReportResult:
    if interpreter is not None and cell_reviewer is not None:
        raise ValueError("choose_one_interpretation_contract")
    _validate_inspection(disclosure, query, minimum_krw, checked_at)
    section, digest, failure, interpretation = None, None, None, None
    value: CashResult | None = None
    cell_audit = None
    comparison = None
    held_balance = None
    reviewing = cell_reviewer is not None
    try:
        files = read_archive(archive)
        main_name = f"{disclosure.receipt}.xml"
        if main_name not in files:
            raise CollectionError("main_document_missing")
        document = files[main_name]
        digest = hashlib.sha256(document).hexdigest()
        source = _find_source(document, disclosure, digest, query, basis, report_code, reviewing)
        if isinstance(source, OwnStatementReview):
            evidence = source.evidence
            value = cash_table_review(
                query, "extraction_failed", checked_at, evidence, MISSING_BALANCE
            )
        else:
            section = source
            evidence = _report_evidence(disclosure, digest, section.locator)
            value = extract_document_cash(query, document, section, basis, evidence, checked_at)
        if cell_reviewer is not None and isinstance(value, CashNeedsReview):
            section, value, cell_audit, comparison = _review_held(
                document, source, query, basis, evidence, value, cell_reviewer
            )
        elif (
            interpreter is not None
            and section is not None
            and isinstance(value, CashNeedsReview)
            and section.kind == "tagged_balance"
            and value.table_issue != CashTableIssue.CONFLICT
            and value.reason != "issuer_reference_unverified"
        ):
            value, section, interpretation = interpret_cash_section(
                query, basis, evidence, section, value, checked_at, interpreter
            )
        if (
            comparison is None
            and isinstance(value, CashValue)
            and value.source_statement == "balance_sheet"
        ):
            comparison = compare_statements(document, value, checked_at, report_code=report_code)
            if comparison.status == "mismatch":
                held_balance, value, failure = value, None, STATEMENT_CONFLICT
    except (CollectionError, ValueError) as error:
        failure = str(error)
    return CashReportResult(
        disclosure,
        query,
        basis,
        minimum_krw,
        checked_at,
        digest,
        section,
        value,
        failure,
        interpretation_audit=interpretation,
        cell_review_audit=cell_audit,
        document_value=held_balance,
        statement_comparison=comparison,
    )
