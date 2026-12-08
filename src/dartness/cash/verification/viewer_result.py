"""Attach viewer evidence with the same cash/API conflict policy across entrypoints."""

from collections.abc import Callable
from dataclasses import replace
from datetime import datetime

from dartness.cash.contract import CashValue
from dartness.cash.result import CashReportResult, FinancialCashResult
from dartness.cash.verification.viewer import (
    FinancialApiViewerConflict,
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
    verify = (
        verify_financial_api_viewer
        if financial_api is not None and financial_api.fallback_reason is None
        else verify_cash_viewer
    )
    try:
        if report.issuer_krw_translation is not None:
            raise ValueError("issuer_reference_table_link_unverified")
        link = verify(report.value, main_page, fetch_section, checked_at)
        report = replace(report, viewer_link=link, viewer_link_failure=None)
    except FinancialApiViewerConflict as error:
        if financial_api is None:
            raise
        financial_api = financial_api.with_conflict(
            "api_viewer_amount_mismatch", error.api_amount, error.document_amount
        )
        report = replace(financial_api.report, viewer_link_failure=str(error))
    except ValueError as error:
        report = replace(report, viewer_link_failure=str(error))
    if financial_api is not None:
        financial_api = replace(financial_api, report=report)
    return report, financial_api
