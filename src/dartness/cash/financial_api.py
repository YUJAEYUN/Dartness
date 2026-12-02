"""Official full-statements cash extraction, bound to a supplied report; no latest selection."""

import hashlib
import json
import re
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

from dartness.account_label import core_account_name
from dartness.amounts import AmountInput, NormalizedAmount, normalize_krw_amount
from dartness.cash.contract import CashBasis, CashEvidence, CashQuery, CashValue
from dartness.cash.report import inspect_cash_report
from dartness.cash.result import CashReportResult
from dartness.disclosures.client import CollectionError, Fetch, _api_status, read_archive
from dartness.disclosures.document import read_native_metadata
from dartness.disclosures.listing import Disclosure
from dartness.disclosures.section import find_balance_section
from dartness.interpretation import AgentExecutor

_ENDPOINT = "fnlttSinglAcntAll.json"
_NATIVE = {"11011": "11011", "11012": "11012", "11013": "11013", "11014": "11013"}
_ACCOUNT = "ifrs-full_CashAndCashEquivalents"


@dataclass(frozen=True)
class FinancialCashResult:
    report: CashReportResult
    business_year: str
    report_code: str
    fs_div: str
    response_sha256: str | None
    fallback_reason: str | None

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
            "path": "document_fallback" if self.fallback_reason else "financial_api",
            "fallback_reason": self.fallback_reason,
            "response_sha256": self.response_sha256,
            "date_origin": "document_extraction"
            if self.fallback_reason
            else "same_receipt_native_report",
            "api_requests": int(self.response_sha256 is not None),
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
    if not isinstance(business_year, str) or not re.fullmatch(r"20[0-9]{2}", business_year):
        raise ValueError("explicit_business_year_required")
    if int(business_year) < 2015 or report_code not in _NATIVE:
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
    try:
        files = read_archive(archive)
        document = files.get(f"{disclosure.receipt}.xml")
        if document is None:
            raise ValueError("api_same_receipt_document_required")
        metadata = read_native_metadata(document, periodic=True)
        if metadata.period_end != query.as_of or metadata.report_code != _NATIVE[report_code]:
            raise ValueError("api_native_period_mismatch")
        section = find_balance_section(
            document, query.corp_code, basis, report_code=_NATIVE[report_code]
        )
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
        )
    except CollectionError as error:
        if str(error) != "no_data":
            raise  # Authentication, rate limits and transport failures must stop the caller.
        reason = "api_no_data"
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
    return FinancialCashResult(report, business_year, report_code, fs_div, response_hash, reason)
