"""Attach viewer evidence with the same cash/API conflict policy across entrypoints."""

from collections.abc import Callable
from dataclasses import replace
from datetime import datetime

from dartness.cash.contract import CashValue
from dartness.cash.result import DOCUMENT_VIEWER_CONFLICT, CashReportResult, FinancialCashResult
from dartness.cash.verification.viewer import (
    ViewerAmountConflict,
    verify_cash_viewer,
    verify_financial_api_viewer,
)


def attach_verified_viewer(
    report: CashReportResult,
    financial_api: FinancialCashResult | None,
    main_page: bytes,
    fetch_section: Callable[[str], bytes],
    checked_at: datetime,
) -> tuple[CashReportResult, FinancialCashResult | None]:
    """Verify a confirmed value; callers retain eligibility, file IO and stop boundaries."""
    if not isinstance(report.value, CashValue):
        raise ValueError("cash_value_required_for_viewer")
    use_api = financial_api is not None and financial_api.fallback_reason is None
    verify = verify_financial_api_viewer if use_api else verify_cash_viewer
    value = report.value
    try:
        if report.issuer_krw_translation is not None:
            raise ValueError("issuer_reference_table_link_unverified")
        link = verify(report.value, main_page, fetch_section, checked_at)
        report = replace(report, viewer_link=link, viewer_link_failure=None)
    except ViewerAmountConflict as error:
        if use_api and financial_api is not None:
            reason = "api_viewer_amount_mismatch"
            financial_api = financial_api.with_conflict(
                reason, value.amount_krw, error.viewer_amount
            )
            report = replace(financial_api.report, viewer_link_failure=reason)
        else:
            report = replace(
                report,
                value=None,
                document_value=value,
                viewer_link=None,
                failure=DOCUMENT_VIEWER_CONFLICT,
                viewer_link_failure=DOCUMENT_VIEWER_CONFLICT,
                conflicting_viewer_krw=error.viewer_amount,
            )
            if financial_api is not None:
                financial_api = replace(financial_api, review_reason=DOCUMENT_VIEWER_CONFLICT)
    except ValueError as error:
        report = replace(report, viewer_link=None, viewer_link_failure=str(error))
    if financial_api is not None:
        financial_api = replace(financial_api, report=report)
    return report, financial_api
