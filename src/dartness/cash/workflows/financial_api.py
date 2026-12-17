"""Official full-statements cash extraction, bound to a supplied report; no latest selection."""

import hashlib
import re
from calendar import monthrange
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

from dartness.cash.contract import (
    FINANCIAL_API_ENDPOINT,
    CashBasis,
    CashEvidence,
    CashNeedsReview,
    CashQuery,
    CashTableIssue,
    CashValue,
    bases_for_scope,
    validate_cash_minimum,
)
from dartness.cash.contract import FinancialApiConfig as FinancialApiConfig
from dartness.cash.contract import validate_business_year as validate_business_year
from dartness.cash.evidence import STATEMENT_CONFLICT, StatementComparison
from dartness.cash.extraction.document_cash import extract_document_cash, find_cash_source
from dartness.cash.extraction.financial_payload import read_cash_row
from dartness.cash.result import CashReportResult
from dartness.cash.result import FinancialCashResult as FinancialCashResult
from dartness.cash.verification.statements import compare_statements
from dartness.cash.workflows.report import inspect_cash_report
from dartness.disclosures.document import read_native_metadata
from dartness.disclosures.responses import CollectionError, read_archive
from dartness.disclosures.types import Disclosure, Fetch, ReportSection
from dartness.finance.amounts import AmountInput, NormalizedAmount, normalize_krw_amount
from dartness.review.interpretation import AgentExecutor

# API report code -> native report code and required number of complete months.
_PERIODS = {
    "11011": ("11011", 12),
    "11012": ("11012", 6),
    "11013": ("11013", 3),
    "11014": ("11013", 9),
}


@dataclass(frozen=True)
class _FinancialRequest:
    disclosure: Disclosure
    query: CashQuery
    basis: CashBasis
    minimum_krw: Decimal
    business_year: str
    report_code: str
    checked_at: datetime

    def __post_init__(self) -> None:
        disclosure, query = self.disclosure, self.query
        if not isinstance(disclosure, Disclosure) or not isinstance(query, CashQuery):
            raise ValueError("disclosure_and_cash_query_required")
        if disclosure.corp_code != query.corp_code or not re.fullmatch(
            r"[0-9]{14}", disclosure.receipt
        ):
            raise ValueError("request_report_identity_required")
        validate_business_year(self.business_year)
        if self.report_code not in _PERIODS:
            raise ValueError("unsupported_financial_api_period")
        if self.basis not in bases_for_scope(query.scope):
            raise ValueError("financial_basis_must_match_request")
        if not isinstance(self.checked_at, datetime) or self.checked_at.utcoffset() is None:
            raise ValueError("aware_check_time_required")
        if type(disclosure.filed_on) is not date:
            raise ValueError("publication_date_required")
        cutoff = self.checked_at.astimezone(ZoneInfo("Asia/Seoul")).date()
        if max(disclosure.filed_on, query.as_of) > cutoff:
            raise ValueError("future_publication_or_financial_date")
        validate_cash_minimum(self.minimum_krw)

    @property
    def fs_div(self) -> str:
        return "CFS" if self.basis == "consolidated" else "OFS"

    def parameters(self) -> dict[str, str]:
        return {
            "corp_code": self.query.corp_code,
            "bsns_year": self.business_year,
            "reprt_code": self.report_code,
            "fs_div": self.fs_div,
        }


@dataclass(frozen=True)
class _NativeSource:
    document_sha256: str
    section: ReportSection
    value: CashValue | None
    comparison: StatementComparison | None = None


def _read_native_source(request: _FinancialRequest, archive: bytes) -> _NativeSource:
    disclosure, query = request.disclosure, request.query
    native_code, required_months = _PERIODS[request.report_code]
    document = read_archive(archive).get(f"{disclosure.receipt}.xml")
    if document is None:
        raise ValueError("api_same_receipt_document_required")
    metadata = read_native_metadata(document, periodic=True)
    start, end = metadata.period_start, metadata.period_end
    if end != query.as_of or metadata.report_code != native_code:
        raise ValueError("api_native_period_mismatch")
    months = (end.year - start.year) * 12 + end.month - start.month + 1
    full_months = start.day == 1 and end.day == monthrange(end.year, end.month)[1]
    if not full_months or months != required_months:
        raise ValueError("api_native_report_duration_mismatch")

    section = find_cash_source(document, query.corp_code, request.basis, report_code=native_code)
    if section.kind == "own_statement":
        raise ValueError("api_own_statement_native_only")
    if section.kind == "cash_flow":
        raise ValueError("api_cash_flow_document_only")
    digest = hashlib.sha256(document).hexdigest()
    evidence = CashEvidence(
        disclosure.source_url,
        digest,
        section.locator,
        "공시 현금 표와 API 금액 대조",
        disclosure.receipt,
    )
    value = extract_document_cash(
        query, document, section, request.basis, evidence, request.checked_at
    )
    if isinstance(value, CashNeedsReview):
        if value.reason == "issuer_reference_unverified":
            raise ValueError("api_issuer_reference_unverified")
        if value.table_issue == CashTableIssue.CONFLICT:
            raise ValueError("api_native_source_conflict")
        return _NativeSource(digest, section, None)
    comparison = compare_statements(document, value, request.checked_at, report_code=native_code)
    if comparison.status == "mismatch":
        raise ValueError(STATEMENT_CONFLICT)
    return _NativeSource(digest, section, value, comparison)


def _read_api_amount(
    request: _FinancialRequest, source: _NativeSource, payload: bytes, response_hash: str
) -> tuple[NormalizedAmount, CashEvidence]:
    index, raw = read_cash_row(
        payload, request.disclosure, request.business_year, request.report_code, request.fs_div
    )
    # The API reports nominal won regardless of the document's display scale.
    normalized = normalize_krw_amount(AmountInput(raw, "원"))
    if not isinstance(normalized, NormalizedAmount):
        raise ValueError("api_invalid_current_amount")
    evidence = CashEvidence(
        request.disclosure.source_url,
        response_hash,
        f"{FINANCIAL_API_ENDPOINT}/list[{index}]/thstrm_amount",
        f"KRW(원); {request.fs_div}; native_sha256={source.document_sha256}; "
        f"{source.section.locator}",
        request.disclosure.receipt,
    )
    return normalized, evidence


def _compare_amounts(
    request: _FinancialRequest,
    source: _NativeSource,
    amount: NormalizedAmount,
    evidence: CashEvidence,
    document_check: str,
) -> FinancialCashResult:
    native = source.value
    mismatch = native is not None and native.amount_krw != amount.amount_krw
    value = None
    if not mismatch:
        value = CashValue(
            request.query,
            request.basis,
            request.query.as_of,
            amount.source,
            amount.amount_krw,
            evidence,
        )
    report = CashReportResult(
        request.disclosure,
        request.query,
        request.basis,
        request.minimum_krw,
        request.checked_at,
        source.document_sha256,
        source.section,
        value,
        "api_document_amount_mismatch" if mismatch else None,
        document_value=None if mismatch else native,
        api_response_sha256=None if mismatch else evidence.document_sha256,
        statement_comparison=source.comparison,
    )
    result = FinancialCashResult(
        report,
        request.business_year,
        request.report_code,
        request.fs_div,
        evidence.document_sha256,
        None,
        "mismatch" if mismatch else document_check,
    )
    if mismatch and native is not None:
        return result.with_conflict(
            "api_document_amount_mismatch", amount.amount_krw, native.amount_krw
        )
    return result


def query_cash_financial_api(
    disclosure: Disclosure,
    query: CashQuery,
    basis: CashBasis,
    minimum_krw: Decimal,
    business_year: str,
    archive: bytes,
    checked_at: datetime,
    *,
    fetch: Fetch,
    report_code: str = "11011",
    interpreter: AgentExecutor | None = None,
) -> FinancialCashResult:
    """One explicit financial request, or bounded local report fallback; never infer dates."""
    request = _FinancialRequest(
        disclosure, query, basis, minimum_krw, business_year, report_code, checked_at
    )
    source = None
    response_hash = None
    document_check = "not_run"
    try:
        source = _read_native_source(request, archive)
        payload = fetch(FINANCIAL_API_ENDPOINT, request.parameters())
        response_hash = hashlib.sha256(payload).hexdigest()
        amount, evidence = _read_api_amount(request, source, payload, response_hash)
        document_check = "matched" if source.value is not None else "unavailable"
        return _compare_amounts(request, source, amount, evidence, document_check)
    except CollectionError as error:
        if source is None:
            reason = "api_document_" + str(error)
        elif str(error) == "no_data":
            reason = "api_no_data"
        else:
            raise  # Authentication, rate limits and transport failures must stop the caller.
    except ValueError as error:
        reason = str(error)

    report = inspect_cash_report(
        disclosure,
        query,
        basis,
        minimum_krw,
        archive,
        checked_at,
        report_code=_PERIODS[report_code][0],
        interpreter=interpreter,
    )
    return FinancialCashResult(
        report, business_year, report_code, request.fs_div, response_hash, reason, document_check
    )
