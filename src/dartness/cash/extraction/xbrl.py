"""Map exact standard XBRL terms to review evidence. No inference from nearby terms."""

from dataclasses import asdict, dataclass
from datetime import date
from decimal import Decimal
from hashlib import sha256

from dartness.cash.contract import CashScope
from dartness.cash.verification.flow_history import ClosingFlow
from dartness.disclosures.xbrl import XbrlFact, read_fact_groups

_BALANCE = "ifrs-full_CashAndCashEquivalents"
_OPENING = "dart_CashAndCashEquivalentsAtBeginningOfPeriodCf"
_CLOSING = "dart_CashAndCashEquivalentsAtEndOfPeriodCf"
_MOVEMENTS = (
    "ifrs-full_CashFlowsFromUsedInOperatingActivities",
    "ifrs-full_CashFlowsFromUsedInInvestingActivities",
    "ifrs-full_CashFlowsFromUsedInFinancingActivities",
    "ifrs-full_EffectOfExchangeRateChangesOnCashAndCashEquivalents",
)


@dataclass(frozen=True)
class CashFacts:
    receipt: str
    corp_code: str
    basis: CashScope
    start: date
    end: date
    archive_sha256: str
    facts: tuple[XbrlFact, ...]

    def _won(self, concept: str) -> Decimal | None:
        matches = [f for f in self.facts if f.concept == concept]
        if len(matches) != 1 or matches[0].currency != "KRW":
            return None
        return matches[0].amount

    @property
    def closing_facts(self) -> tuple[XbrlFact, ...]:
        return tuple(f for f in self.facts if f.concept in (_BALANCE, _CLOSING))

    @property
    def balance(self) -> Decimal | None:
        # This tag alone does not identify the statement it is presented on.
        return self._won(_BALANCE)

    @property
    def closing(self) -> Decimal | None:
        return self._won(_CLOSING)

    def has_closing_fact(self, cell_attributes: tuple[tuple[str, str | None], ...]) -> bool:
        """Match a verified cash-flow closing cell without reclassifying balance facts."""
        if self.closing is not None:
            return True
        rows = self.closing_facts
        if len(rows) != 1 or self.balance is None:
            return False
        fact = rows[0]
        cell = dict(cell_attributes)
        return (
            cell.get("acode") == fact.concept
            and cell.get("acontext") == fact.context_id
            and cell.get("adecimal") == fact.decimals
        )

    @property
    def flow(self) -> ClosingFlow | None:
        amounts: list[Decimal] = []
        for term in (_OPENING, *_MOVEMENTS, _CLOSING):
            value = self._won(term)
            if value is None:
                return None
            amounts.append(value)
        return ClosingFlow(
            self.receipt, self.corp_code, self.basis, self.start, self.end, "KRW", *amounts
        )

    def to_dict(self) -> dict[str, object]:
        flow = self.flow
        return {
            "receipt": self.receipt,
            "corp_code": self.corp_code,
            "basis": self.basis,
            "period_start": self.start.isoformat(),
            "period_end": self.end.isoformat(),
            "archive_sha256": self.archive_sha256,
            "balance": str(self.balance) if self.balance is not None else None,
            "closing": str(self.closing) if self.closing is not None else None,
            "flow": flow.to_dict() if flow else None,
            "facts": [{**asdict(f), "amount": str(f.amount)} for f in self.facts],
        }


def read_cash_facts(
    payload: bytes,
    *,
    receipt: str,
    corp_code: str,
    basis: CashScope,
    start: date,
    end: date,
    strict_closing: bool = False,
) -> CashFacts:
    facts = read_fact_groups(
        payload,
        corp_code=corp_code,
        basis=basis,
        period_end=end,
        concepts_by_start={None: (_BALANCE, _CLOSING, _OPENING), start: _MOVEMENTS},
        strict_concepts=(_BALANCE, _CLOSING) if strict_closing else (),
    )
    return CashFacts(receipt, corp_code, basis, start, end, sha256(payload).hexdigest(), facts)
