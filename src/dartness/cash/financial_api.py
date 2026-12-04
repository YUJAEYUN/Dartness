"""Official full-statements cash extraction, bound to a supplied report; no latest selection."""

import hashlib
import json
import re
from calendar import monthrange
from dataclasses import dataclass, replace
from datetime import date, datetime
from decimal import Decimal, localcontext
from typing import Self
from zoneinfo import ZoneInfo

from dartness.account_label import core_account_name
from dartness.amounts import AmountInput, NormalizedAmount, normalize_krw_amount
from dartness.cash.contract import CashBasis, CashEvidence, CashQuery, CashValue
from dartness.cash.report import inspect_cash_report
from dartness.cash.result import CashReportResult
from dartness.cash.table import extract_cash_table
from dartness.disclosures.client import CollectionError, Fetch, _api_status, read_archive
from dartness.disclosures.document import read_native_metadata
from dartness.disclosures.listing import Disclosure
from dartness.disclosures.section import find_balance_section
from dartness.interpretation import AgentExecutor

_ENDPOINT = "fnlttSinglAcntAll.json"
_NATIVE = {"11011": "11011", "11012": "11012", "11013": "11013", "11014": "11013"}
_ACCOUNT = "ifrs-full_CashAndCashEquivalents"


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


@dataclass(frozen=True)
class FinancialCashResult:
    report: CashReportResult
    business_year: str
    report_code: str
    fs_div: str
    response_sha256: str | None
    fallback_reason: str | None
    document_amount_check: str
    review_reason: str | None = None
    conflicting_amounts: tuple[str, str] | None = None
    difference_krw: str | None = None

    def with_conflict(self, reason: str, api_amount: Decimal, document_amount: Decimal) -> Self:
        left, right = api_amount.as_tuple(), document_amount.as_tuple()
        assert isinstance(left.exponent, int) and isinstance(right.exponent, int)
        with localcontext() as context:
            context.prec = (
                max(len(left.digits), len(right.digits)) + abs(left.exponent - right.exponent) + 2
            )
            context.Emax = max(
                context.Emax, api_amount.adjusted() + 1, document_amount.adjusted() + 1
            )
            context.Emin = min(context.Emin, left.exponent, right.exponent)
            difference = str(api_amount - document_amount)
        return replace(
            self,
            report=replace(self.report, value=None, failure=reason, viewer_link=None),
            review_reason=reason,
            document_amount_check="mismatch",
            conflicting_amounts=(str(api_amount), str(document_amount)),
            difference_krw=difference,
        )

    def to_dict(self) -> dict[str, object]:
        result = self.report.to_dict()
        result["financial_api"] = {
            "endpoint": _ENDPOINT,
            "parameters": {
                "corp_code": self.report.query.corp_code,
                "bsns_year": self.business_year,
                "reprt_code": self.report_code,
                "fs_div": self.fs_div,
            },
            "path": "needs_review"
            if self.review_reason
            else ("document_fallback" if self.fallback_reason else "financial_api"),
            "review_reason": self.review_reason,
            "conflicting_amounts_krw": (
                {"api": self.conflicting_amounts[0], "document": self.conflicting_amounts[1]}
                if self.conflicting_amounts
                else None
            ),
            "difference_krw": self.difference_krw,
            "fallback_reason": self.fallback_reason,
            "response_sha256": self.response_sha256,
            "document_amount_check": self.document_amount_check,
            "date_origin": "document_extraction"
            if self.fallback_reason
            else "same_receipt_native_report",
            "responses_received": int(self.response_sha256 is not None),
            "scope_origin": "request_fs_div_and_native_balance_group",
        }
        return result


def _unique(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("api_duplicate_json_field")
        result[key] = value
    return result


def _cash_row(
    payload: bytes, disclosure: Disclosure, business_year: str, report_code: str, fs_div: str
) -> tuple[int, str]:
    if len(payload) > 4 * 1024 * 1024:
        raise ValueError("api_response_too_large")
    try:
        data: object = json.loads(payload.decode("utf-8"), object_pairs_hook=_unique)
    except (ValueError, RecursionError):
        raise ValueError("api_invalid_json") from None
    if not isinstance(data, dict):
        raise ValueError("api_object_required")
    _api_status(data.get("status"))
    rows = data.get("list")
    if not isinstance(rows, list) or not 1 <= len(rows) <= 10000:
        raise ValueError("api_bounded_nonempty_list_required")
    selected: list[tuple[int, str]] = []
    expected = {
        "corp_code": disclosure.corp_code,
        "rcept_no": disclosure.receipt,
        "bsns_year": business_year,
        "reprt_code": report_code,
    }
    for index, row in enumerate(rows):
        if not isinstance(row, dict) or any(row.get(k) != v for k, v in expected.items()):
            raise ValueError("api_report_identity_mismatch")
        if "fs_div" in row and row["fs_div"] != fs_div:
            raise ValueError("api_scope_mismatch")
        if row.get("sj_div") != "BS":
            continue
        name = row.get("account_nm")
        name_matches = isinstance(name, str) and core_account_name(name) == "현금및현금성자산"
        if row.get("account_id") != _ACCOUNT and not name_matches:
            continue
        if row.get("account_id") != _ACCOUNT or not name_matches:
            raise ValueError("api_cash_account_ambiguous")
        if row.get("currency") != "KRW":
            raise ValueError("api_explicit_krw_required")
        amount = row.get("thstrm_amount")
        if not isinstance(amount, str):
            raise ValueError("api_current_amount_text_required")
        selected.append((index, amount))
    if len(selected) != 1:
        raise ValueError("api_cash_row_missing_or_duplicate")
    return selected[0]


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
    allowed = (
        ("standalone", "separate", "individual")
        if query.scope == "standalone"
        else ("consolidated",)
    )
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
        section = find_balance_section(
            document, query.corp_code, basis, report_code=_NATIVE[report_code]
        )
        fetch_started = True
        payload = fetch(_ENDPOINT, parameters)
        response_hash = hashlib.sha256(payload).hexdigest()
        index, raw = _cash_row(payload, disclosure, business_year, report_code, fs_div)
        amount = AmountInput(
            raw, "원"
        )  # currency=KRW: nominal won, never the document's display scale.
        normalized = normalize_krw_amount(amount)
        if not isinstance(normalized, NormalizedAmount):
            raise ValueError("api_invalid_current_amount")
        evidence = CashEvidence(
            disclosure.source_url,
            response_hash,
            f"{_ENDPOINT}/list[{index}]/thstrm_amount",
            (
                f"KRW(원); {fs_div}; native_sha256={hashlib.sha256(document).hexdigest()}; "
                f"{section.locator}"
            ),
            disclosure.receipt,
        )
        native_evidence = CashEvidence(
            disclosure.source_url,
            hashlib.sha256(document).hexdigest(),
            section.locator,
            "공시 현금 표와 API 금액 대조",
            disclosure.receipt,
        )
        native_value = extract_cash_table(query, section.text, basis, native_evidence, checked_at)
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
