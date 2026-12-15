"""Compare two independently identified closing balances, never pick one by amount."""

from dataclasses import dataclass, replace
from datetime import datetime
from decimal import Decimal, localcontext
from typing import Literal

from dartness.cash.contract import CashValue
from dartness.cash.extraction.cash_flow import read_cash_flow_cash
from dartness.disclosures.document import read_native_metadata
from dartness.disclosures.section import find_cash_flow_section

STATEMENT_CONFLICT = "cash_statement_amount_mismatch"


def amount_difference(first: Decimal, second: Decimal) -> str:
    left, right = first.as_tuple(), second.as_tuple()
    assert isinstance(left.exponent, int) and isinstance(right.exponent, int)
    with localcontext() as context:
        context.prec = (
            max(len(left.digits), len(right.digits)) + abs(left.exponent - right.exponent) + 2
        )
        context.Emax = max(context.Emax, first.adjusted() + 1, second.adjusted() + 1)
        context.Emin = min(context.Emin, left.exponent, right.exponent)
        return str(first - second)


def statement_amount(value: CashValue) -> dict[str, str | None]:
    return {
        "raw_amount": value.raw_amount.raw_value,
        "unit": value.raw_amount.unit,
        "amount_krw": format(value.amount_krw, "f"),
        "document_sha256": value.evidence.document_sha256,
        "locator": value.evidence.locator,
        "as_of": value.as_of.isoformat(),
    }


@dataclass(frozen=True)
class StatementComparison:
    balance_sheet: CashValue
    cash_flow: CashValue | None = None
    reason: str | None = None

    def __post_init__(self) -> None:
        balance, flow = self.balance_sheet, self.cash_flow
        if (flow is None) != bool(self.reason) or balance.source_statement != "balance_sheet":
            raise ValueError("invalid_statement_comparison")
        if flow is not None and (
            flow.source_statement != "cash_flow"
            or flow.query != balance.query
            or flow.basis != balance.basis
            or flow.raw_amount.unit != balance.raw_amount.unit
            or flow.evidence.receipt_number != balance.evidence.receipt_number
            or flow.evidence.document_sha256 != balance.evidence.document_sha256
            or flow.evidence.source_url != balance.evidence.source_url
            or balance.issuer_krw_translation is not None
        ):
            raise ValueError("incomparable_cash_statements")

    @property
    def status(self) -> Literal["matched", "mismatch", "not_compared"]:
        if self.cash_flow is None:
            return "not_compared"
        return (
            "matched" if self.balance_sheet.amount_krw == self.cash_flow.amount_krw else "mismatch"
        )

    def to_dict(self) -> dict[str, object]:
        if self.cash_flow is None:
            return {"status": self.status, "reason": self.reason}
        return {
            "status": self.status,
            "balance_sheet": statement_amount(self.balance_sheet),
            "cash_flow": statement_amount(self.cash_flow),
            "difference_krw": amount_difference(
                self.balance_sheet.amount_krw, self.cash_flow.amount_krw
            ),
        }


def compare_statements(
    document: bytes, balance: CashValue, checked_at: datetime, *, report_code: str
) -> StatementComparison:
    """Compare only the cover period. The two prior columns can end on different dates."""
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
    flow = read_cash_flow_cash(
        balance.query,
        section.text,
        balance.basis,
        evidence,
        checked_at,
        comparison_start=cover.period_start,
    )
    if not isinstance(flow, CashValue):
        return StatementComparison(balance, reason="closing_cash_unverified")
    if flow.raw_amount.unit != balance.raw_amount.unit:
        return StatementComparison(balance, reason="different_display_units")
    return StatementComparison(balance, flow)
