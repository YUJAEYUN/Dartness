"""Specified-report result and JSON audit record shared by execution and file output."""

from dataclasses import dataclass, field, replace
from datetime import datetime
from decimal import Decimal
from typing import Literal, Self

from dartness.cash.contract import (
    FINANCIAL_API_ENDPOINT,
    CashBasis,
    CashNeedsReview,
    CashQuery,
    CashResult,
    CashValue,
    IssuerKrwTranslation,
)
from dartness.cash.evidence import (
    STATEMENT_CONFLICT,
    CashViewerLink,
    CellAudit,
    StatementComparison,
    amount_difference,
    statement_amount,
)
from dartness.disclosures.types import Disclosure, ReportSection
from dartness.query.contract import QueryRun
from dartness.review.interpretation_records import InterpretationAudit

DOCUMENT_VIEWER_CONFLICT = "document_viewer_amount_mismatch"


def viewer_conflict_record(document: Decimal, viewer: Decimal) -> dict[str, str]:
    return {
        "document_krw": str(document),
        "viewer_krw": str(viewer),
        "difference_krw": amount_difference(document, viewer),
    }


@dataclass(frozen=True)
class CashReportResult:
    disclosure: Disclosure
    query: CashQuery
    basis: CashBasis
    minimum_krw: Decimal
    checked_at: datetime
    document_sha256: str | None
    section: ReportSection | None
    value: CashResult | None
    failure: str | None
    request_run: QueryRun | None = None
    viewer_link: CashViewerLink | None = None
    viewer_link_failure: str | None = None
    interpretation_audit: InterpretationAudit | None = None
    cell_review_audit: CellAudit | None = None
    document_value: CashValue | None = None
    # Set only when the selected amount came from the API, never on document fallback.
    api_response_sha256: str | None = None
    conflicting_viewer_krw: Decimal | None = None
    statement_comparison: StatementComparison | None = None
    status: Literal["document_match", "document_non_match", "needs_review"] = field(init=False)

    def _matches_source(self, value: CashValue, *, api_sha256: str | None = None) -> bool:
        evidence = value.evidence
        from_api = evidence.locator.startswith(f"{FINANCIAL_API_ENDPOINT}/")
        expected_sha256 = api_sha256 if from_api else self.document_sha256
        return (
            value.query == self.query
            and value.basis == self.basis
            and evidence.receipt_number == self.disclosure.receipt
            and evidence.source_url == self.disclosure.source_url
            and from_api == (api_sha256 is not None)
            and evidence.document_sha256 == expected_sha256
        )

    def _validate_statements(self) -> None:
        comparison = self.statement_comparison
        mismatch = comparison is not None and comparison.status == "mismatch"
        if mismatch != (self.failure == STATEMENT_CONFLICT):
            raise ValueError("cash_statement_outcome_mismatch")
        if mismatch and (self.value is not None or self.document_value is None):
            raise ValueError("conflicting_cash_cannot_be_confirmed")
        if comparison is not None and comparison.cash_flow is not None:
            balance = comparison.balance_sheet
            if not self._matches_source(balance):
                raise ValueError("statement_comparison_identity_mismatch")
            if self.api_response_sha256 and self.document_value is None:
                if (
                    not isinstance(self.value, CashValue)
                    or self.value.amount_krw != balance.amount_krw
                ):
                    raise ValueError("statement_comparison_balance_mismatch")
                return
            native = self.document_value or self.value
            if isinstance(native, CashValue) and native != balance:
                raise ValueError("statement_comparison_balance_mismatch")

    def __post_init__(self) -> None:
        if self.disclosure.corp_code != self.query.corp_code:
            raise ValueError("request_company_mismatch")
        if isinstance(self.value, CashValue) and not self._matches_source(
            self.value, api_sha256=self.api_response_sha256
        ):
            raise ValueError("cash_value_identity_mismatch")
        if self.viewer_link is not None and self.viewer_link.value != self.value:
            raise ValueError("viewer_link_value_mismatch")
        native = self.document_value
        if native is not None and (
            not isinstance(native, CashValue)
            or not self._matches_source(native)
            or (
                isinstance(self.value, CashValue)
                and self.failure is None
                and native.amount_krw != self.value.amount_krw
            )
        ):
            raise ValueError("document_value_identity_or_amount_mismatch")
        self._validate_statements()
        if self.conflicting_viewer_krw is not None and (
            self.failure != DOCUMENT_VIEWER_CONFLICT
            or self.value is not None
            or native is None
            or native.amount_krw == self.conflicting_viewer_krw
        ):
            raise ValueError("invalid_viewer_conflict")
        if self.request_run is not None:
            run = self.request_run
            if run.request.query_type != "cash" or run.executed_at != self.checked_at:
                raise ValueError("cash_request_run_mismatch")
            if not run.earliest_date <= self.query.as_of <= run.anchor_date:
                raise ValueError("actual_date_outside_request_window")
        status: Literal["document_match", "document_non_match", "needs_review"] = "needs_review"
        if isinstance(self.value, CashValue) and self.failure is None:
            status = (
                "document_match"
                if self.value.amount_krw >= self.minimum_krw
                else "document_non_match"
            )
        object.__setattr__(self, "status", status)

    @property
    def issuer_krw_translation(self) -> IssuerKrwTranslation | None:
        value = self.document_value or self.value
        return value.issuer_krw_translation if isinstance(value, CashValue) else None

    def to_dict(self) -> dict[str, object]:
        value = self.value if isinstance(self.value, CashValue) else None
        review = self.value if isinstance(self.value, CashNeedsReview) else None
        result: dict[str, object] = {
            "run_scope": "specified_report_only",
            "latest_correction_verified": False,
            "status": self.status,
            "corp_code": self.disclosure.corp_code,
            "company_name": self.disclosure.corp_name,
            "receipt": self.disclosure.receipt,
            "published_on": self.disclosure.filed_on.isoformat(),
            "requested_as_of": (
                self.request_run.anchor_date if self.request_run else self.query.as_of
            ).isoformat(),
            "request_mode": self.request_run.request.mode if self.request_run else None,
            "is_prior": self.query.as_of < self.request_run.anchor_date
            if self.request_run
            else False,
            "actual_as_of": value.as_of.isoformat() if value else None,
            "basis": self.basis,
            "basis_origin": "supplied_upstream",
            "minimum_krw": str(self.minimum_krw),
            "amount_krw": str(value.amount_krw) if value else None,
            "raw_amount": value.raw_amount.raw_value if value else None,
            "unit": value.raw_amount.unit if value else None,
            "requested_currency": "KRW",
            "currency": "KRW" if value else None,
            "source_url": self.disclosure.source_url,
            "table_link": self.viewer_link.to_dict()
            if self.viewer_link
            else {
                "status": "unverified",
                "failure": self.viewer_link_failure,
                "amount_highlight": None,
            },
            "document_sha256": self.document_sha256,
            "section_sha256": self.section.sha256 if self.section else None,
            "locator": value.evidence.locator
            if value
            else (self.section.locator if self.section else None),
            "context": value.evidence.context if value else None,
            "failure": self.failure or (review.reason if review else None),
            "detail": review.detail if review else None,
            "checked_at": self.checked_at.isoformat(),
        }
        if value is not None and value.source_statement == "cash_flow":
            result["source_statement"] = value.source_statement
        if self.statement_comparison is not None:
            result["statement_comparison"] = self.statement_comparison.to_dict()
        if self.document_value is not None:
            native = self.document_value
            document_amount = statement_amount(native)
            document_amount["amount_krw"] = str(native.amount_krw)
            if self.conflicting_viewer_krw is None and self.failure != STATEMENT_CONFLICT:
                document_amount.pop("as_of")
            if self.conflicting_viewer_krw is not None:
                result["viewer_conflict"] = viewer_conflict_record(
                    native.amount_krw, self.conflicting_viewer_krw
                )
            result["document_amount"] = document_amount
        if self.interpretation_audit is not None:
            result["interpretation_audit"] = self.interpretation_audit.to_dict()
        if self.cell_review_audit is not None:
            result["cell_review_audit"] = self.cell_review_audit.to_dict()
        if self.issuer_krw_translation is not None:
            result["issuer_krw_translation"] = self.issuer_krw_translation.to_dict()
        return result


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

    def __post_init__(self) -> None:
        selected_response = self.report.api_response_sha256
        if selected_response is not None and selected_response != self.response_sha256:
            raise ValueError("cash_value_identity_mismatch")

    def with_conflict(self, reason: str, api_amount: Decimal, document_amount: Decimal) -> Self:
        return replace(
            self,
            report=replace(self.report, value=None, failure=reason, viewer_link=None),
            review_reason=reason,
            document_amount_check="mismatch",
            conflicting_amounts=(str(api_amount), str(document_amount)),
            difference_krw=amount_difference(api_amount, document_amount),
        )

    def to_dict(self) -> dict[str, object]:
        result = self.report.to_dict()
        scope_origin = "request_fs_div_and_native_balance_group"
        value = self.report.value
        if isinstance(value, CashValue) and value.source_statement == "cash_flow":
            scope_origin = "native_cash_flow_section"
        elif self.report.section is not None and self.report.section.kind == "own_statement":
            scope_origin = (
                "native_own_statement_section"
                if isinstance(self.report.value, CashValue)
                else "unverified"
            )
        result["financial_api"] = {
            "endpoint": FINANCIAL_API_ENDPOINT,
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
            "scope_origin": scope_origin,
        }
        return result
