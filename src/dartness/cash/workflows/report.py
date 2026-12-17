"""Inspect a specified report using existing source and financial checks; no CLI."""

import hashlib
import re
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
from dartness.cash.evidence import STATEMENT_CONFLICT
from dartness.cash.extraction.document_cash import extract_document_cash, find_cash_source
from dartness.cash.result import CashReportResult
from dartness.cash.verification.cell_review import (
    CellExecutor,
    CellTask,
    cell_task,
    check_cell_scope,
    review_cells,
)
from dartness.cash.verification.interpretation import interpret_cash_section
from dartness.cash.verification.statements import compare_statements
from dartness.disclosures.responses import CollectionError, read_archive
from dartness.disclosures.types import Disclosure, ReportSection
from dartness.review.interpretation import AgentExecutionError, AgentExecutor, AgentRole, AgentRun
from dartness.subagent_handoff import RecordedSubagents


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
    section, value, digest, failure, interpretation = None, None, None, None, None
    cell_audit = None
    comparison = None
    held_balance = None
    try:
        files = read_archive(archive)
        main_name = f"{disclosure.receipt}.xml"
        if main_name not in files:
            raise CollectionError("main_document_missing")
        document = files[main_name]
        digest = hashlib.sha256(document).hexdigest()
        section = find_cash_source(document, query.corp_code, basis, report_code=report_code)
        evidence = CashEvidence(
            disclosure.source_url,
            digest,
            section.locator,
            "지정 공시 본문의 명시적 재무상태표 구역",
            disclosure.receipt,
        )
        value = extract_document_cash(query, document, section, basis, evidence, checked_at)
        if isinstance(value, CashNeedsReview) and cell_reviewer is not None:
            task = pending_cell_task(value, basis, section)
            if task is not None:
                value, cell_audit = review_cells(task, query, basis, evidence, value, cell_reviewer)
        elif (
            interpreter is not None
            and isinstance(value, CashNeedsReview)
            and section.kind == "tagged_balance"
            and value.table_issue != CashTableIssue.CONFLICT
            and value.reason != "issuer_reference_unverified"
        ):
            value, section, interpretation = interpret_cash_section(
                query, basis, evidence, section, value, checked_at, interpreter
            )
        if isinstance(value, CashValue) and value.source_statement == "balance_sheet":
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
