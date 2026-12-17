"""Bind cash extraction to the validated full report and its published reference."""

import re
from dataclasses import replace
from datetime import datetime

from dartness.cash.contract import (
    CashBasis,
    CashEvidence,
    CashNeedsReview,
    CashQuery,
    CashResult,
    IssuerKrwTranslation,
)
from dartness.cash.extraction.cash_flow import cash_flow_period, read_cash_flow_cash
from dartness.cash.extraction.issuer_fx import issuer_krw_reference
from dartness.cash.extraction.own_statement import read_own_statement_cell
from dartness.cash.extraction.table import (
    BalanceTable,
    balance_cash_absent,
    cash_table_dates,
    cash_table_review,
    normalize_cash_cell,
    read_cash_cell,
)
from dartness.disclosures.document import read_native_metadata
from dartness.disclosures.section import find_balance_section, find_cash_flow_section
from dartness.disclosures.types import ReportSection
from dartness.finance.amounts import AmountInput

_EXPLICIT_JPY_UNIT = re.compile(r"\(\s*(?:단위|Unit)\s*:\s*JPY\s*\)", re.IGNORECASE)


def find_cash_source(
    document: bytes, corp_code: str, basis: CashBasis, *, report_code: str
) -> ReportSection:
    balance = find_balance_section(document, corp_code, basis, report_code=report_code)
    if balance.kind != "tagged_balance" or not balance_cash_absent(balance.text, basis):
        return balance
    flow = find_cash_flow_section(document, corp_code, basis, report_code=report_code)
    if flow is None:
        return balance
    cover = read_native_metadata(document, periodic=True)
    if (
        cash_flow_period(flow.text, basis) != (cover.period_start, cover.period_end)
        or max(cash_table_dates(balance.text)) != cover.period_end
    ):
        raise ValueError("cash_flow_reporting_period_mismatch")
    return flow


def extract_document_cash(
    query: CashQuery,
    document: bytes,
    section: ReportSection,
    basis: CashBasis,
    evidence: CashEvidence,
    checked_at: datetime,
    *,
    balance_table: BalanceTable | None = None,
) -> CashResult:
    if section.kind == "cash_flow":
        return read_cash_flow_cash(query, section.text, basis, evidence, checked_at)
    if section.kind == "own_statement":
        native = read_own_statement_cell(query, section.text, evidence, checked_at)
        if isinstance(native, CashNeedsReview):
            return native
        return normalize_cash_cell(query, basis, native, evidence, checked_at)
    if balance_table is not None and balance_table.text != section.text:
        raise ValueError("balance_table_source_mismatch")
    native = read_cash_cell(query, balance_table or section.text, basis, evidence, checked_at)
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
