"""Bind cash extraction to the validated full report and its published reference."""

import re
from dataclasses import replace
from datetime import datetime

from dartness.amounts import AmountInput
from dartness.cash.contract import (
    CashBasis,
    CashEvidence,
    CashNeedsReview,
    CashQuery,
    CashResult,
    IssuerKrwTranslation,
)
from dartness.cash.extraction.issuer_fx import issuer_krw_reference
from dartness.cash.extraction.own_statement import read_own_statement_cell
from dartness.cash.extraction.table import cash_table_review, normalize_cash_cell, read_cash_cell
from dartness.disclosures.types import ReportSection

_EXPLICIT_JPY_UNIT = re.compile(r"\(\s*(?:단위|Unit)\s*:\s*JPY\s*\)", re.IGNORECASE)


def extract_document_cash(
    query: CashQuery,
    document: bytes,
    section: ReportSection,
    basis: CashBasis,
    evidence: CashEvidence,
    checked_at: datetime,
) -> CashResult:
    if section.kind == "own_statement":
        native = read_own_statement_cell(query, section.text, evidence, checked_at)
        if isinstance(native, CashNeedsReview):
            return native
        return normalize_cash_cell(query, basis, native, evidence, checked_at)
    native = read_cash_cell(query, section.text, basis, evidence, checked_at)
    if isinstance(native, CashNeedsReview):
        if _EXPLICIT_JPY_UNIT.search(section.text):
            return replace(native, reason="issuer_reference_unverified")
        return native
    if native.amount.unit is None or native.amount.unit.upper() != "JPY":
        return normalize_cash_cell(query, basis, native, evidence, checked_at)
    try:
        attributes = dict(native.attributes)
        member = "ConsolidatedMember" if basis == "consolidated" else "SeparateMember"
        dimension = "_ifrs-full_ConsolidatedAndSeparateFinancialStatementsAxis_ifrs-full_"
        if (
            len(attributes) != len(native.attributes)
            or attributes.get("acode") != "ifrs-full_CashAndCashEquivalents"
            or attributes.get("anegated") != "N"
            or not (attributes.get("acontext") or "").endswith(dimension + member)
        ):
            raise ValueError("issuer_native_cash_identity_unverified")
        reference, rate = issuer_krw_reference(document, section, query.as_of)
        prefix = "CFY" if query.as_of == rate.report_period_end else "PFY"
        if not (attributes.get("acontext") or "").startswith(prefix):
            raise ValueError("issuer_native_cash_period_context_unverified")
        reference_evidence = replace(evidence, locator=reference.locator)
        cell = read_cash_cell(query, reference.text, basis, reference_evidence, checked_at)
        if isinstance(cell, CashNeedsReview) or cell.amount.unit != "KRW":
            raise ValueError("issuer_reference_cash_column_unverified")
        value = normalize_cash_cell(
            query,
            basis,
            replace(cell, amount=AmountInput(cell.amount.raw_value, "원")),
            reference_evidence,
            checked_at,
        )
        if isinstance(value, CashNeedsReview):
            raise ValueError("issuer_reference_cash_amount_unverified")
        translation = IssuerKrwTranslation(
            native.amount.raw_value,
            native.evidence.locator,
            rate.krw_per_jpy,
            rate.period,
            rate.source,
            rate.locator,
            reference.sha256,
        )
        return replace(value, issuer_krw_translation=translation)
    except ValueError as error:
        return cash_table_review(
            query,
            "issuer_reference_unverified",
            checked_at,
            evidence,
            f"회사가 공시한 원화 참고표를 확인할 수 없습니다 ({error})",
        )
