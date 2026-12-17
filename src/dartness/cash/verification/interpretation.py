"""Optional source-region interpretation inside a code-verified balance-statement group."""

import hashlib
from dataclasses import replace
from datetime import datetime

from dartness.cash.contract import CashBasis, CashEvidence, CashNeedsReview, CashQuery, CashResult
from dartness.cash.extraction.table import extract_cash_table
from dartness.disclosures.types import ReportSection
from dartness.review.interpretation import (
    AgentExecutor,
    InterpretationAudit,
    InterpretationTask,
    review_interpretation,
)


def cash_interpretation_task(
    query: CashQuery, basis: CashBasis, evidence: CashEvidence, section: ReportSection
) -> InterpretationTask:
    return InterpretationTask(
        "cash",
        "cash-table-region-v1",
        "Select the complete context and balance table for the requested cash date. "
        "Preserve period headers, original units and the cash row; never rewrite them.",
        evidence.source_url,
        evidence.document_sha256,
        section.text,
        (
            ("corp_code", query.corp_code),
            ("as_of", query.as_of.isoformat()),
            ("scope", query.scope),
            ("basis", basis),
            ("receipt", evidence.receipt_number or "unspecified"),
            ("section_locator", section.locator),
        ),
    )


def interpret_cash_section(
    query: CashQuery,
    basis: CashBasis,
    evidence: CashEvidence,
    section: ReportSection,
    previous: CashNeedsReview,
    checked_at: datetime,
    execute: AgentExecutor,
) -> tuple[CashResult, ReportSection, InterpretationAudit]:
    task = cash_interpretation_task(query, basis, evidence, section)
    audit = review_interpretation(task, execute)
    if audit.selection is None:
        return (
            replace(previous, detail=f"{previous.detail};interpretation:{audit.reason}"),
            section,
            audit,
        )
    start, end = audit.selection
    text = section.text[start:end]
    chosen = ReportSection(
        text, f"{section.locator} / chars[{start}:{end}]", hashlib.sha256(text.encode()).hexdigest()
    )
    grounded = replace(
        evidence,
        locator=chosen.locator,
        context="Code-verified report group; two-session grounded region; "
        "financial values still require deterministic extraction.",
    )
    value = extract_cash_table(query, text, basis, grounded, checked_at)
    return value, chosen, audit
