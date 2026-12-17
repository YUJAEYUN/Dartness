"""Check the closing equation and earlier cumulative data. Neither test picks a balance."""

from dataclasses import asdict, dataclass
from datetime import date
from decimal import Decimal, localcontext

from dartness.cash.contract import CashScope


@dataclass(frozen=True)
class ClosingFlow:
    receipt: str
    corp_code: str
    basis: CashScope
    start: date
    end: date
    currency: str
    opening: Decimal
    operating: Decimal
    investing: Decimal
    financing: Decimal
    exchange: Decimal
    closing: Decimal

    def __post_init__(self) -> None:
        amounts = (self.opening, *self.activities, self.exchange, self.closing)
        if self.start > self.end or not all(a.is_finite() for a in amounts):
            raise ValueError("invalid_cash_flow")

    def to_dict(self) -> dict[str, str]:
        return {name: str(value) for name, value in asdict(self).items()}

    @property
    def activities(self) -> tuple[Decimal, Decimal, Decimal]:
        return self.operating, self.investing, self.financing

    @property
    def unexplained(self) -> Decimal:
        amounts = (self.opening, *self.activities, self.exchange, self.closing)
        # The caller's Decimal precision must not erase a one-won discrepancy.
        with localcontext() as ctx:
            places = max(a.adjusted() for a in amounts) - min(
                int(a.as_tuple().exponent) for a in amounts
            )
            ctx.prec = max(ctx.prec, places + 3)
            return self.closing - (self.opening + sum(self.activities) + self.exchange)


@dataclass(frozen=True)
class FlowComparison:
    unexplained: Decimal
    repeats_closing: bool
    repeats_activities: bool


def compare_flows(current: ClosingFlow, prior: ClosingFlow | None = None) -> FlowComparison:
    if prior is None:
        return FlowComparison(current.unexplained, False, False)
    if (
        current.receipt == prior.receipt
        or current.corp_code != prior.corp_code
        or current.basis != prior.basis
        or current.currency != prior.currency
        or current.start != prior.start
        or current.end <= prior.end
    ):
        raise ValueError("incomparable_cash_flows")
    return FlowComparison(
        current.unexplained,
        current.closing == prior.closing,
        current.activities == prior.activities,
    )
