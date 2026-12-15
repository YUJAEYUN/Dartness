"""Project saved cash results to the dashboard's bounded display format."""

import hashlib
import json
import re
from collections import Counter
from collections.abc import Mapping
from typing import Literal

from dartness.cash.contract import CashTableIssue
from dartness.disclosures.bundle import collection_array, collection_object, collection_text

REVIEW_SCHEMA = "cash-run-review-v1"
RUN_SCOPE = "current_opendart_universe_with_bounded_source_collection"
SURVEY_SCOPE = "provided_universe_and_captured_reports"
REVIEW_MAX_BYTES = 2 * 1024 * 1024
_OUTCOMES = ("document_match", "document_non_match", "needs_review", "not_processed")
_SURVEY_FIELDS = (
    "run_scope",
    "query_type",
    "target_count",
    "mode",
    "requested_as_of",
    "max_age_months",
    "scope",
    "minimum_krw",
)
_REPORT_FIELDS = (
    "receipt",
    "corp_code",
    "status",
    "actual_as_of",
    "basis",
    "amount_krw",
    "raw_amount",
    "unit",
    "currency",
    "source_statement",
)
_REASON_CODES = {
    "api_viewer_amount_mismatch",
    "cash_statement_amount_mismatch",
    "document_viewer_amount_mismatch",
    "archive_hash_mismatch",
    "basis_scope_mismatch",
    "company_limit_reached",
    "company_not_found_in_registry",
    "correction_pair_evidence_required",
    "issuer_reference_unverified",
    "missing_file",
    "network_error",
    "no_data",
    "no_periodic_sources_in_captured_history",
    "provider_stopped",
    "same_day_publication_ambiguous",
    "source_bundle_missing",
    "unsupported_correction_family",
    "unsupported_periodic_filing",
    "viewer_rate_limit",
    "viewer_transport_error",
    "withdrawal_or_order_requires_review",
}
_SAVED_REASON_CODES = _REASON_CODES | {"balance_group_unresolved", *CashTableIssue}


class CashReviewTooLarge(ValueError):
    """The run exceeds the bounded dashboard import format."""


def _fields(source: Mapping[str, object], *keys: str) -> dict[str, object]:
    values: dict[str, object] = {}
    for key in keys:
        if key not in source:
            continue
        value = source[key]
        if value is not None and type(value) not in (str, int):
            raise ValueError("cash_review_scalar_required")
        values[key] = value
    return values


def _file(payload: bytes) -> dict[str, object]:
    if not payload:
        raise ValueError("cash_review_empty_file")
    return {"bytes": len(payload), "sha256": hashlib.sha256(payload).hexdigest()}


def _matching_report(company: dict[str, object]) -> dict[str, object]:
    result = collection_object(company.get("query_result"))
    selected = collection_object(result.get("selected_report"))
    row = _fields(selected, *_REPORT_FIELDS)
    locator = selected.get("locator")
    if isinstance(locator, str):
        row["locator"] = (
            "fnlttSinglAcntAll.json/"
            if locator.startswith("fnlttSinglAcntAll.json/")
            else "document"
        )
    document = selected.get("document_amount")
    if document is not None:
        row["document_amount"] = _fields(
            collection_object(document), "raw_amount", "unit", "amount_krw"
        )
    translation = selected.get("issuer_krw_translation")
    if translation is not None:
        row["issuer_krw_translation"] = _fields(
            collection_object(translation),
            "original_amount",
            "original_unit",
            "reference_unit",
            "closing_rate_krw_per_jpy",
            "rate_period",
            "rate_source",
        )
    link = selected.get("table_link")
    if link is not None:
        table = collection_object(link)
        evidence = _fields(table, "status", "url")
        if table.get("amount_highlight") is not None:
            evidence["amount_highlight"] = _fields(
                collection_object(table["amount_highlight"]), "url", "text", "unit"
            )
        row["table_link"] = evidence
    return {**_fields(result, "selected_receipt", "status"), "selected_report": row}


def _review_reason(company: Mapping[str, object]) -> str:
    if "review_reason" in company:
        code = company["review_reason"]
        return code if isinstance(code, str) and code in _SAVED_REASON_CODES else "other"
    # Reports from before structured table diagnostics only have a reason string.
    reason = company.get("reason")
    if not isinstance(reason, str):
        return "other"
    code = reason.split(":", 1)[0]
    if code in _REASON_CODES:
        return code
    if "missing_or_ambiguous_balance_group" in reason:
        return "balance_group_unresolved"
    if reason == "source_incomplete:기간 설명과 금액 열의 대응이 모호합니다":
        return "cash_column_unresolved"
    if reason.startswith("source_incomplete:cash_column_unavailable:"):
        if reason.endswith("현금 행이 없거나 중복됩니다"):
            return "cash_account_unresolved"
        if reason.endswith("현금 금액이나 적용 단위를 해석할 수 없습니다"):
            return "cash_amount_unit_unresolved"
        return "cash_column_unresolved"
    if code in (
        "correction_binding_unresolved",
        "correction_errata_observation_order",
        "correction_family_history_mismatch",
        "errata_location_required",
        "further_correction_unresolved",
        "quarterly_correction_unverified",
    ):
        return "correction_pair_evidence_required"
    return "other"


def _candidate_receipts(company: dict[str, object]) -> list[str]:
    query = company.get("query_result")
    if not isinstance(query, dict):
        return []
    receipts: dict[str, None] = {}
    for value in collection_array(query.get("input_archives", [])):
        source = collection_object(value)
        receipt = source.get("receipt")
        if (
            isinstance(receipt, str)
            and re.fullmatch(r"[0-9]{14}", receipt)
            and source.get("corp_code") == company.get("corp_code")
            and source.get("source_url")
            == f"https://dart.fss.or.kr/dsaf001/main.do?rcpNo={receipt}"
        ):
            receipts[receipt] = None
    return list(receipts)


def render_cash_review(
    report: Mapping[str, object],
    report_bytes: bytes,
    workbook: bytes,
    *,
    binding: Literal["same_output", "matching_rows"],
) -> bytes:
    survey = collection_object(report.get("survey"))
    companies = collection_array(survey.get("companies"))
    if (
        report.get("run_scope") != RUN_SCOPE
        or survey.get("run_scope") != SURVEY_SCOPE
        or survey.get("query_type") != "cash"
        or not companies
        or type(survey.get("target_count")) is not int
        or survey["target_count"] != len(companies)
    ):
        raise ValueError("cash_review_survey_required")
    items: list[dict[str, object]] = []
    counts: Counter[str] = Counter()
    seen: set[str] = set()
    for value in companies:
        company = collection_object(value)
        code = collection_text(company.get("corp_code"))
        status = collection_text(company.get("status"))
        if not re.fullmatch(r"[0-9]{8}", code) or code in seen or status not in _OUTCOMES:
            raise ValueError("cash_review_company_identity_or_status")
        seen.add(code)
        counts[status] += 1
        item: dict[str, object] = {"corp_code": code, "status": status}
        if status != "document_non_match":
            item["current_name"] = collection_text(company.get("current_name"))
        if status == "document_match":
            item["query_result"] = _matching_report(company)
        if status in ("needs_review", "not_processed"):
            item["review_reason"] = _review_reason(company)
            item["candidate_receipts"] = _candidate_receipts(company)
        items.append(item)
    supplied_counts = collection_object(survey.get("counts"))
    if any(
        type(supplied_counts.get(k)) is not int or supplied_counts[k] != counts[k]
        for k in _OUTCOMES
    ):
        raise ValueError("cash_review_counts_mismatch")
    output: dict[str, object] = {
        "schema": REVIEW_SCHEMA,
        "run_scope": RUN_SCOPE,
        "survey": {
            **_fields(survey, *_SURVEY_FIELDS),
            "counts": {status: counts[status] for status in _OUTCOMES},
            "companies": items,
        },
        "source_report": _file(report_bytes),
        "workbook": _file(workbook),
        "workbook_binding": binding,
    }
    if isinstance(report.get("stop_reason"), str):
        output["stop_reason"] = "collection_stopped"
    if report.get("intake") is not None:
        intake = collection_object(report["intake"])
        conditions = collection_object(intake.get("conditions"))
        output["intake"] = {
            **_fields(intake, "source"),
            "conditions": {
                field: _fields(collection_object(conditions[field]), "value", "origin")
                for field in ("minimum_krw", "mode", "as_of", "max_age_months", "scope", "universe")
                if field in conditions
            },
        }
    payload = (json.dumps(output, ensure_ascii=False, separators=(",", ":")) + "\n").encode()
    if len(payload) > REVIEW_MAX_BYTES:
        raise CashReviewTooLarge("cash_review_projection_exceeds_dashboard_limit")
    return payload
