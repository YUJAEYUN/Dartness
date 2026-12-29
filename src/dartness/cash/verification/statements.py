"""Compare two independently identified closing balances, never pick one by amount."""

import re
from calendar import monthrange
from dataclasses import replace
from datetime import datetime
from hashlib import sha256

from dartness.cash.contract import CashTableIssue, CashValue
from dartness.cash.evidence import StatementComparison
from dartness.cash.extraction.cash_flow import (
    ClosingCash,
    check_native_cash_attributes,
    read_closing_cell,
)
from dartness.cash.extraction.table import BalanceTable, CashCell, read_cash_cell
from dartness.disclosures.document import read_native_metadata
from dartness.disclosures.section import find_balance_section, find_cash_flow_section

CLOSING_AMOUNT_UNVERIFIED = "closing_cash_amount_unverified"

_REGULAR_HEADERS = {
    ("11011", 12): "기",
    ("11012", 6): "기반기",
    ("11013", 3): "기1분기",
    ("11013", 9): "기3분기",
}


def matches_quarter_term(comparison: StatementComparison, term: str) -> bool:
    """Verify the explicit third-quarter term on both current columns."""
    return (
        re.fullmatch(r"[1-9][0-9]*", term) is not None
        and comparison.status == "matched"
        and comparison.cash_flow is not None
        and comparison.balance_sheet.cell_header == f"제{term}기3분기말"
        and comparison.cash_flow.cell_header == f"제{term}기3분기"
    )


def _regular_period(closing: ClosingCash, report_code: str) -> bool:
    start, end = closing.start, closing.end
    suffix = _REGULAR_HEADERS.get((report_code, end.month - start.month + 1))
    return (
        start.year == end.year
        and start.day == 1
        and suffix is not None
        and re.fullmatch(rf"제[1-9][0-9]*{suffix}말?", closing.header) is not None
        and not closing.quarterly_label
    )


def _fiscal_period(closing: ClosingCash, report_code: str) -> str | None:
    """Check the native term before interpreting the context of a shortened fiscal year."""
    start, end = closing.start, closing.end
    if end.day != monthrange(end.year, end.month)[1]:
        return None
    months = (end.year - start.year) * 12 + end.month - start.month + 1
    term = closing.header
    if report_code == "11013" and re.fullmatch(r"제[1-9][0-9]*기3분기", term):
        full = months == 9 and start.day == 1
        first = term == "제1기3분기" and 2 <= months < 9 and end.month == 9
        return "TQA" if full or first else None
    if start.day != 1:
        return None
    if report_code == "11012" and re.fullmatch(r"제[1-9][0-9]*기반기", term):
        return "HYA" if months in (3, 6) else None
    if report_code == "11011" and re.fullmatch(r"제[1-9][0-9]*기", term):
        return "FY" if months in (3, 6, 12) else None
    return None


def _label_matches_report(label: str, report_code: str) -> bool:
    if label.startswith("반기말"):
        return report_code == "11012"
    if label.startswith(("당분기말", "분기말")):
        return report_code == "11013"
    return True


def _consistent_headers(balance: CashValue, closing: ClosingCash) -> bool:
    # Some reviewed cells have only a date. Reject explicit conflicts without discarding
    # an existing comparison solely because a reviewed balance has no printed term.
    header = balance.cell_header
    if header is None:
        return True
    annual = re.fullmatch(r"제([0-9]+)(?:\(당\))?기(?:기?말)?", header)
    term = f"제{annual[1]}기" if annual else header.removesuffix("말")
    return term == closing.header.removesuffix("말")


def _same_balance_term(
    document: bytes,
    balance: CashValue,
    checked_at: datetime,
    report_code: str,
    header: str,
) -> bool:
    """Rebind the selected balance to a dated term in the original tagged statement."""
    try:
        section = find_balance_section(
            document, balance.query.corp_code, balance.basis, report_code=report_code
        )
        if section.kind != "tagged_balance":
            return False
        table = BalanceTable(section.text)
        evidence = replace(balance.evidence, locator=section.locator)
        cell = read_cash_cell(balance.query, table, balance.basis, evidence, checked_at)
        if not isinstance(cell, CashCell):
            return False
        periods, _ = table.period_context
        expected = header if report_code == "11011" else header + "말"
        return (
            periods.get(expected) == balance.as_of == max(periods.values())
            and cell.header == balance.cell_header == expected
            and cell.evidence.locator == balance.evidence.locator
            and cell.attributes == balance.cell_attributes
            and cell.amount == balance.raw_amount
        )
    except ValueError:
        return False


def _comparison_issue(
    document: bytes,
    balance: CashValue,
    closing: ClosingCash,
    checked_at: datetime,
    report_code: str,
) -> str | None:
    if not _label_matches_report(closing.label, report_code):
        return "closing_cash_unverified"
    if not _consistent_headers(balance, closing):
        return "balance_cell_unverified"
    if not _regular_period(closing, report_code):
        period = _fiscal_period(closing, report_code)
        if period is None or not closing.matches_fiscal_cells(balance, period):
            return "closing_cash_unverified"
        if not _same_balance_term(document, balance, checked_at, report_code, closing.header):
            return "balance_cell_unverified"
        return None
    try:
        if {"acode", "acontext", "adecimal", "anegated"}.intersection(
            dict(balance.cell_attributes)
        ):
            check_native_cash_attributes(
                balance.cell_attributes, closing.start, closing.end, balance.basis
            )
    except ValueError:
        return "balance_cell_unverified"
    try:
        check_native_cash_attributes(
            closing.cell.attributes,
            closing.start,
            closing.end,
            balance.basis,
            allow_closing_code=True,
        )
    except ValueError:
        return "closing_cash_unverified"
    return None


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
    evidence = replace(balance.evidence, locator=section.locator)
    closing = read_closing_cell(
        balance.query,
        section.text,
        balance.basis,
        evidence,
        checked_at,
        comparison_start=cover.period_start,
    )
    if not isinstance(closing, ClosingCash):
        return StatementComparison(balance, reason="closing_cash_unverified")
    issue = _comparison_issue(document, balance, closing, checked_at, report_code)
    if issue is not None:
        return StatementComparison(balance, reason=issue)
    flow = closing.normalize(balance.query, balance.basis, evidence, checked_at)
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
