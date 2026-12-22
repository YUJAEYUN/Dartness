"""Compare two independently identified closing balances, never pick one by amount."""

from dataclasses import replace
from datetime import datetime
from hashlib import sha256

from dartness.cash.contract import CashTableIssue, CashValue
from dartness.cash.evidence import StatementComparison
from dartness.cash.extraction.cash_flow import check_native_cash_attributes, read_cash_flow_cash
from dartness.disclosures.document import read_native_metadata
from dartness.disclosures.section import find_cash_flow_section

CLOSING_AMOUNT_UNVERIFIED = "closing_cash_amount_unverified"


def compare_statements(
    document: bytes, balance: CashValue, checked_at: datetime, *, report_code: str
) -> StatementComparison:
    """Compare only the cover period. The two prior columns can end on different dates."""
    if sha256(document).hexdigest() != balance.evidence.document_sha256:
        raise ValueError("cash_statement_document_mismatch")
    if balance.issuer_krw_translation is not None:
        return StatementComparison(balance, reason="issuer_reference")
    try:
        section = find_cash_flow_section(
            document, balance.query.corp_code, balance.basis, report_code=report_code
        )
        if section is None:
            return StatementComparison(balance, reason="cash_flow_group_missing")
        cover = read_native_metadata(document, periodic=True)
    except ValueError:
        return StatementComparison(balance, reason="cash_flow_or_cover_unverified")
    if balance.as_of != cover.period_end:
        return StatementComparison(balance, reason="not_current_balance")
    try:
        if {"acode", "acontext", "adecimal", "anegated"}.intersection(
            dict(balance.cell_attributes)
        ):
            check_native_cash_attributes(
                balance.cell_attributes, cover.period_start, cover.period_end, balance.basis
            )
    except ValueError:
        return StatementComparison(balance, reason="balance_cell_unverified")
    evidence = replace(balance.evidence, locator=section.locator)
    flow = read_cash_flow_cash(
        balance.query,
        section.text,
        balance.basis,
        evidence,
        checked_at,
        comparison_start=cover.period_start,
    )
    if not isinstance(flow, CashValue):
        reason = (
            CLOSING_AMOUNT_UNVERIFIED
            if flow.table_issue == CashTableIssue.AMOUNT_UNIT
            else "closing_cash_unverified"
        )
        return StatementComparison(balance, reason=reason)
    if flow.raw_amount.unit != balance.raw_amount.unit:
        return StatementComparison(balance, reason="different_display_units")
    return StatementComparison(balance, flow)
