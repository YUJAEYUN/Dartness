"""Official full-statements cash extraction, bound to a supplied report; no latest selection."""

import hashlib
import re
from calendar import monthrange
from datetime import date, datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

from dartness.amounts import AmountInput, NormalizedAmount, normalize_krw_amount
from dartness.cash.contract import (
    FINANCIAL_API_ENDPOINT,
    CashBasis,
    CashEvidence,
    CashNeedsReview,
    CashQuery,
    CashTableIssue,
    CashValue,
    bases_for_scope,
)
from dartness.cash.contract import FinancialApiConfig as FinancialApiConfig
from dartness.cash.contract import validate_business_year as validate_business_year
from dartness.cash.extraction.document_cash import extract_document_cash, find_cash_source
from dartness.cash.extraction.financial_payload import read_cash_row
from dartness.cash.result import CashReportResult
from dartness.cash.result import FinancialCashResult as FinancialCashResult
from dartness.cash.workflows.report import inspect_cash_report
from dartness.disclosures.document import read_native_metadata
from dartness.disclosures.responses import CollectionError, read_archive
from dartness.disclosures.types import Disclosure, Fetch
from dartness.interpretation import AgentExecutor

_NATIVE = {"11011": "11011", "11012": "11012", "11013": "11013", "11014": "11013"}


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
    if not isinstance(disclosure, Disclosure) or not isinstance(query, CashQuery):
        raise ValueError("disclosure_and_cash_query_required")
    if disclosure.corp_code != query.corp_code or not re.fullmatch(
        r"[0-9]{14}", disclosure.receipt
    ):
        raise ValueError("request_report_identity_required")
    validate_business_year(business_year)
    if report_code not in _NATIVE:
        raise ValueError("unsupported_financial_api_period")
    allowed = bases_for_scope(query.scope)
    if basis not in allowed:
        raise ValueError("financial_basis_must_match_request")
    if not isinstance(checked_at, datetime) or checked_at.utcoffset() is None:
        raise ValueError("aware_check_time_required")
    if type(disclosure.filed_on) is not date:
        raise ValueError("publication_date_required")
    if max(disclosure.filed_on, query.as_of) > checked_at.astimezone(ZoneInfo("Asia/Seoul")).date():
        raise ValueError("future_publication_or_financial_date")
    if not isinstance(minimum_krw, Decimal) or not minimum_krw.is_finite() or minimum_krw < 0:
        raise ValueError("nonnegative_exact_minimum_required")
    fs_div = "CFS" if basis == "consolidated" else "OFS"
    parameters = {
        "corp_code": query.corp_code,
        "bsns_year": business_year,
        "reprt_code": report_code,
        "fs_div": fs_div,
    }
    response_hash = None
    reason = None
    document_check = "not_run"
    fetch_started = False
    try:
        files = read_archive(archive)
        document = files.get(f"{disclosure.receipt}.xml")
        if document is None:
            raise ValueError("api_same_receipt_document_required")
        metadata = read_native_metadata(document, periodic=True)
        if metadata.period_end != query.as_of or metadata.report_code != _NATIVE[report_code]:
            raise ValueError("api_native_period_mismatch")
        months = (
            (metadata.period_end.year - metadata.period_start.year) * 12
            + metadata.period_end.month
            - metadata.period_start.month
            + 1
        )
        full_months = (
            metadata.period_start.day == 1
            and metadata.period_end.day
            == monthrange(metadata.period_end.year, metadata.period_end.month)[1]
        )
        if (
            not full_months
            or months != {"11011": 12, "11012": 6, "11013": 3, "11014": 9}[report_code]
        ):
            raise ValueError("api_native_report_duration_mismatch")
        section = find_cash_source(
            document, query.corp_code, basis, report_code=_NATIVE[report_code]
        )
        if section.kind == "own_statement":
            raise ValueError("api_own_statement_native_only")
        if section.kind == "cash_flow":
            raise ValueError("api_cash_flow_document_only")
        native_evidence = CashEvidence(
            disclosure.source_url,
            hashlib.sha256(document).hexdigest(),
            section.locator,
            "공시 현금 표와 API 금액 대조",
            disclosure.receipt,
        )
        native_value = extract_document_cash(
            query, document, section, basis, native_evidence, checked_at
        )
        if isinstance(native_value, CashNeedsReview):
            if native_value.reason == "issuer_reference_unverified":
                raise ValueError("api_issuer_reference_unverified")
            if native_value.table_issue == CashTableIssue.CONFLICT:
                raise ValueError("api_native_source_conflict")
        fetch_started = True
        payload = fetch(FINANCIAL_API_ENDPOINT, parameters)
        response_hash = hashlib.sha256(payload).hexdigest()
        index, raw = read_cash_row(payload, disclosure, business_year, report_code, fs_div)
        amount = AmountInput(
            raw, "원"
        )  # currency=KRW: nominal won, never the document's display scale.
        normalized = normalize_krw_amount(amount)
        if not isinstance(normalized, NormalizedAmount):
            raise ValueError("api_invalid_current_amount")
        evidence = CashEvidence(
            disclosure.source_url,
            response_hash,
            f"{FINANCIAL_API_ENDPOINT}/list[{index}]/thstrm_amount",
            (
                f"KRW(원); {fs_div}; native_sha256={hashlib.sha256(document).hexdigest()}; "
                f"{section.locator}"
            ),
            disclosure.receipt,
        )
        document_check = "unavailable"
        if isinstance(native_value, CashValue):
            document_check = "matched"
            if native_value.amount_krw != normalized.amount_krw:
                conflict_report = CashReportResult(
                    disclosure,
                    query,
                    basis,
                    minimum_krw,
                    checked_at,
                    hashlib.sha256(document).hexdigest(),
                    section,
                    None,
                    "api_document_amount_mismatch",
                )
                return FinancialCashResult(
                    conflict_report,
                    business_year,
                    report_code,
                    fs_div,
                    response_hash,
                    None,
                    "mismatch",
                ).with_conflict(
                    "api_document_amount_mismatch", normalized.amount_krw, native_value.amount_krw
                )
        value = CashValue(query, basis, query.as_of, amount, normalized.amount_krw, evidence)
        report = CashReportResult(
            disclosure,
            query,
            basis,
            minimum_krw,
            checked_at,
            hashlib.sha256(document).hexdigest(),
            section,
            value,
            None,
            document_value=native_value if isinstance(native_value, CashValue) else None,
            api_response_sha256=response_hash,
        )
    except CollectionError as error:
        if not fetch_started:
            reason = "api_document_" + str(error)
        elif str(error) == "no_data":
            reason = "api_no_data"
        else:
            raise  # Authentication, rate limits and transport failures must stop the caller.
    except ValueError as error:
        reason = str(error)
    if reason is not None:
        report = inspect_cash_report(
            disclosure,
            query,
            basis,
            minimum_krw,
            archive,
            checked_at,
            report_code=_NATIVE[report_code],
            interpreter=interpreter,
        )
    return FinancialCashResult(
        report, business_year, report_code, fs_div, response_hash, reason, document_check
    )
