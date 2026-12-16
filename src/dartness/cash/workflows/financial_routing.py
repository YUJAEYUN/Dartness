"""Resolve an explicit OpenDART business year only for the selected native filing."""

import re
from dataclasses import asdict, dataclass

from dartness.cash.contract import CashValue, FinancialApiConfig, validate_business_year
from dartness.cash.result import CashReportResult
from dartness.disclosures.document import NativeReportMetadata
from dartness.disclosures.types import Fetch


@dataclass(frozen=True)
class FinancialFiling:
    corp_code: str
    rcept_no: str
    bsns_year: str
    reprt_code: str

    def __post_init__(self) -> None:
        validate_business_year(self.bsns_year)
        if (
            not isinstance(self.corp_code, str)
            or not re.fullmatch(r"[0-9]{8}", self.corp_code)
            or not isinstance(self.rcept_no, str)
            or not re.fullmatch(r"[0-9]{14}", self.rcept_no)
            or self.reprt_code not in ("11011", "11012", "11013", "11014")
        ):
            raise ValueError("invalid_financial_filing")


def parse_filings(data: object) -> tuple[FinancialFiling, ...]:
    if not isinstance(data, list):
        raise ValueError("financial_filing_list_required")
    by_receipt = {}
    for row in data:
        if not isinstance(row, dict) or set(row) != {
            "corp_code",
            "rcept_no",
            "bsns_year",
            "reprt_code",
        }:
            raise ValueError("invalid_financial_filing")
        filing = FinancialFiling(**row)
        if filing.rcept_no in by_receipt:
            raise ValueError("duplicate_financial_filing")
        by_receipt[filing.rcept_no] = filing
    return tuple(by_receipt[key] for key in sorted(by_receipt))


def filing_settings(filings: tuple[FinancialFiling, ...]) -> dict[str, object]:
    """Keep legacy checkpoints and execution summaries unchanged without bindings."""
    if not filings:
        return {}
    return {"financial_api_filings": [asdict(f) for f in filings]}


def api_report_code(meta: NativeReportMetadata) -> str:
    months = (
        (meta.period_end.year - meta.period_start.year) * 12
        + meta.period_end.month
        - meta.period_start.month
        + 1
    )
    return "11014" if meta.report_code == "11013" and months == 9 else meta.report_code


def eligible_filing(
    filings: tuple[FinancialFiling, ...], report: CashReportResult, meta: NativeReportMetadata
) -> FinancialFiling | None:
    if (
        report.failure is not None
        or not isinstance(report.value, CashValue)
        or report.section is None
        or report.section.kind != "tagged_balance"
        or report.query.as_of != meta.period_end
        or report.query.scope != "standalone"
        or report.request_run is None
        or report.request_run.request.mode != "latest"
    ):
        return None
    for filing in filings:
        if (
            filing.rcept_no == report.disclosure.receipt
            and filing.corp_code == report.query.corp_code
            and filing.reprt_code == api_report_code(meta)
        ):
            return filing
    return None


@dataclass(frozen=True)
class FinancialRouting:
    filings: tuple[FinancialFiling, ...]
    fetch: Fetch

    def __post_init__(self) -> None:
        validate_filings(self.filings)
        if not callable(self.fetch):
            raise ValueError("financial_api_fetch_required")

    def select(
        self, report: CashReportResult, meta: NativeReportMetadata
    ) -> FinancialApiConfig | None:
        filing = eligible_filing(self.filings, report, meta)
        return FinancialApiConfig(filing.bsns_year, self.fetch) if filing else None


def validate_filings(filings: tuple[FinancialFiling, ...]) -> None:
    if not isinstance(filings, tuple) or not all(isinstance(f, FinancialFiling) for f in filings):
        raise ValueError("typed_financial_filings_required")
    if [f.rcept_no for f in filings] != sorted({f.rcept_no for f in filings}):
        raise ValueError("unique_sorted_financial_filings_required")


type FinancialRoute = FinancialApiConfig | FinancialRouting | None
