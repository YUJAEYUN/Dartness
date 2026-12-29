"""Cash query contract v1. Structural validation is not disclosure verification."""

import re
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal, localcontext
from enum import StrEnum
from typing import Literal
from urllib.parse import urlsplit

from dartness.disclosures.types import Fetch, FinancialBasis
from dartness.finance.amounts import (
    AmountInput,
    NormalizedAmount,
    normalize_krw_amount,
    parse_amount_number,
)

type CashBasis = FinancialBasis

type CashScope = Literal["standalone", "consolidated"]

type ReviewReason = Literal[
    "api_missing",
    "no_financial_statements",
    "period_unavailable",
    "extraction_failed",
    "issuer_reference_unverified",
    "basis_unavailable",
    "transport_error",
]
_REASONS = {
    "api_missing",
    "no_financial_statements",
    "period_unavailable",
    "extraction_failed",
    "issuer_reference_unverified",
    "basis_unavailable",
    "transport_error",
}


def bases_for_scope(scope: CashScope) -> tuple[CashBasis, ...]:
    """Return the statement labels compatible with the requested financial scope."""
    if scope == "standalone":
        return ("separate", "individual", "standalone")
    if scope == "consolidated":
        return ("consolidated",)
    raise ValueError("unsupported_cash_scope")


def validate_cash_minimum(
    minimum_krw: Decimal, *, error: str = "nonnegative_exact_minimum_required"
) -> None:
    if not isinstance(minimum_krw, Decimal) or not minimum_krw.is_finite() or minimum_krw < 0:
        raise ValueError(error)


def _text(value: str) -> None:
    if not isinstance(value, str) or not value.strip():
        raise ValueError("nonempty text required")


@dataclass(frozen=True)
class CashQuery:
    corp_code: str
    as_of: date
    scope: CashScope = "standalone"
    contract_version: Literal["cash-v1"] = field(default="cash-v1", init=False)

    def __post_init__(self) -> None:
        if not isinstance(self.corp_code, str) or not re.fullmatch(r"[0-9]{8}", self.corp_code):
            raise ValueError("corp_code must be the eight-digit DART identifier")
        if type(self.as_of) is not date:
            raise ValueError("explicit financial date required")
        if self.scope not in ("standalone", "consolidated"):
            raise ValueError("unsupported scope")


@dataclass(frozen=True)
class CashEvidence:
    source_url: str
    document_sha256: str
    locator: str
    context: str
    receipt_number: str | None = None

    def __post_init__(self) -> None:
        _text(self.source_url)
        url = urlsplit(self.source_url)
        if (
            url.scheme != "https"
            or url.hostname not in ("dart.fss.or.kr", "opendart.fss.or.kr", "kind.krx.co.kr")
            or url.username
            or url.password
            or url.port not in (None, 443)
        ):
            raise ValueError("official disclosure URL required")
        if not isinstance(self.document_sha256, str) or not re.fullmatch(
            r"[0-9a-f]{64}", self.document_sha256
        ):
            raise ValueError("full document SHA-256 required")
        if self.receipt_number is not None and (
            not isinstance(self.receipt_number, str)
            or not re.fullmatch(r"[0-9]{14}", self.receipt_number)
        ):
            raise ValueError("DART receipt number must contain fourteen digits")
        _text(self.locator)
        _text(self.context)


@dataclass(frozen=True)
class IssuerKrwTranslation:
    original_jpy: str
    original_locator: str
    krw_per_jpy: Decimal
    period: str
    source: str
    rate_locator: str
    reference_sha256: str

    def confirm(self, published_won: Decimal) -> None:
        for value in (self.original_locator, self.period, self.source, self.rate_locator):
            _text(value)
        if not re.fullmatch(r"[0-9a-f]{64}", self.reference_sha256):
            raise ValueError("issuer_reference_hash_required")
        original = parse_amount_number(self.original_jpy) if len(self.original_jpy) <= 64 else None
        rate = self.krw_per_jpy
        if (
            original is None
            or original < 0
            or original != original.to_integral_value()
            or not rate.is_finite()
            or not 0 < rate
            or not -12 <= rate.adjusted() <= 12
            or len(rate.as_tuple().digits) > 24
            or published_won < 0
            or published_won.adjusted() > 80
            or published_won != published_won.to_integral_value()
        ):
            raise ValueError("issuer_reference_amount_or_rate_invalid")
        with localcontext() as context:
            context.prec = 128
            if abs(original * rate - published_won) >= Decimal("0.5"):
                raise ValueError("issuer_reference_amount_rate_mismatch")

    def to_dict(self) -> dict[str, str]:
        return {
            "original_amount": self.original_jpy,
            "original_unit": "JPY",
            "original_locator": self.original_locator,
            "reference_unit": "KRW",
            "reference_section_sha256": self.reference_sha256,
            "closing_rate_krw_per_jpy": str(self.krw_per_jpy),
            "rate_period": self.period,
            "rate_source": self.source,
            "rate_locator": self.rate_locator,
        }


@dataclass(frozen=True)
class CashValue:
    query: CashQuery
    basis: CashBasis
    as_of: date
    raw_amount: AmountInput
    amount_krw: Decimal
    evidence: CashEvidence
    currency: Literal["KRW"] = "KRW"
    issuer_krw_translation: IssuerKrwTranslation | None = None
    source_statement: Literal["balance_sheet", "cash_flow"] = "balance_sheet"
    # Keep the exact source cell for a later cross-check without parsing the table again.
    cell_attributes: tuple[tuple[str, str | None], ...] = field(default=(), repr=False)
    cell_header: str | None = field(default=None, repr=False, kw_only=True)
    status: Literal["value"] = field(default="value", init=False)

    def __post_init__(self) -> None:
        if not isinstance(self.query, CashQuery) or not isinstance(self.evidence, CashEvidence):
            raise ValueError("validated query and evidence required")
        if type(self.as_of) is not date or self.as_of != self.query.as_of:
            raise ValueError("financial date must match the request")
        allowed = bases_for_scope(self.query.scope)
        if self.basis not in allowed:
            raise ValueError("financial basis must match the request")
        if self.currency != "KRW" or not isinstance(self.raw_amount, AmountInput):
            raise ValueError("v1 requires explicit KRW amount input")
        if self.source_statement not in ("balance_sheet", "cash_flow"):
            raise ValueError("supported_cash_source_statement_required")
        if self.source_statement == "cash_flow" and self.issuer_krw_translation is not None:
            raise ValueError("cash_flow_requires_native_krw")
        if not isinstance(self.amount_krw, Decimal) or not self.amount_krw.is_finite():
            raise ValueError("finite exact decimal required")
        if not isinstance(self.raw_amount.raw_value, str) or (
            self.raw_amount.unit is not None and not isinstance(self.raw_amount.unit, str)
        ):
            raise ValueError("original value and unit must be text")
        normalized = normalize_krw_amount(self.raw_amount)
        if not isinstance(normalized, NormalizedAmount) or normalized.amount_krw != self.amount_krw:
            raise ValueError("amount must equal exact normalization of the original value")
        if self.issuer_krw_translation is not None:
            if not isinstance(self.issuer_krw_translation, IssuerKrwTranslation) or (
                self.raw_amount.unit != "원" or self.evidence.receipt_number is None
            ):
                raise ValueError("issuer_reference_requires_published_won_and_receipt")
            self.issuer_krw_translation.confirm(self.amount_krw)


class CashTableIssue(StrEnum):
    """Stable categories for cash table diagnostics, independent of their wording."""

    ACCOUNT = "cash_account_unresolved"
    AMOUNT_UNIT = "cash_amount_unit_unresolved"
    COLUMN = "cash_column_unresolved"
    CONFLICT = "cash_source_conflict"


@dataclass(frozen=True)
class CashNeedsReview:
    query: CashQuery
    reason: ReviewReason
    checked_at: datetime
    checked_path: str
    detail: str
    next_action: str
    evidence: CashEvidence | None = None
    table_issue: CashTableIssue | None = None
    status: Literal["needs_review"] = field(default="needs_review", init=False)

    def __post_init__(self) -> None:
        if (
            not isinstance(self.query, CashQuery)
            or not isinstance(self.reason, str)
            or self.reason not in _REASONS
        ):
            raise ValueError("validated query and supported review reason required")
        if not isinstance(self.checked_at, datetime) or self.checked_at.utcoffset() is None:
            raise ValueError("timezone-aware check time required")
        for text in (self.checked_path, self.detail, self.next_action):
            _text(text)
        if self.evidence is not None and not isinstance(self.evidence, CashEvidence):
            raise ValueError("validated evidence required when provided")


type CashResult = CashValue | CashNeedsReview


FINANCIAL_API_ENDPOINT = "fnlttSinglAcntAll.json"


def validate_business_year(value: str) -> None:
    if not isinstance(value, str) or re.fullmatch(r"20[0-9]{2}", value) is None:
        raise ValueError("explicit_business_year_required")
    if int(value) < 2015:
        raise ValueError("unsupported_financial_api_period")


@dataclass(frozen=True)
class FinancialApiConfig:
    business_year: str
    fetch: Fetch

    def __post_init__(self) -> None:
        validate_business_year(self.business_year)
        if not callable(self.fetch):
            raise ValueError("financial_api_fetch_required")
