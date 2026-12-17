"""Build dated cash candidates from supplied annual-report archives, not a complete universe."""

import hashlib
import re
from dataclasses import dataclass
from datetime import date, datetime

from dartness.cash.contract import (
    CashBasis,
    CashEvidence,
    CashQuery,
    CashScope,
    CashTableIssue,
    CashValue,
)
from dartness.cash.extraction.cash_flow import cash_flow_period
from dartness.cash.extraction.document_cash import extract_document_cash, find_cash_source
from dartness.cash.extraction.own_statement import AmbiguousPeriodColumns, own_statement_dates
from dartness.cash.extraction.table import BalanceConflict, BalanceTable, cash_table_dates
from dartness.disclosures.candidate import CandidateKey, CandidateSource, DisclosureCandidate
from dartness.disclosures.responses import CollectionError, read_archive
from dartness.disclosures.types import Disclosure


@dataclass(frozen=True)
class StoredCashReport:
    disclosure: Disclosure
    archive: bytes

    def __post_init__(self) -> None:
        if not isinstance(self.disclosure, Disclosure) or not isinstance(self.archive, bytes):
            raise ValueError("disclosure_and_archive_required")
        if not isinstance(self.disclosure.receipt, str) or not re.fullmatch(
            r"[0-9]{14}", self.disclosure.receipt
        ):
            raise ValueError("fourteen_digit_receipt_required")
        if not all(
            isinstance(text, str) for text in (self.disclosure.report_name, self.disclosure.remarks)
        ):
            raise ValueError("filing_status_text_required")
        if type(self.disclosure.filed_on) is not date:
            raise ValueError("publication_date_required")


@dataclass(frozen=True)
class ReportCashCandidates:
    report: StoredCashReport
    candidates: tuple[DisclosureCandidate, ...]
    failure: str | None = None
    excluded_after_cutoff: bool = False
    table_issue: CashTableIssue | None = None

    def to_dict(self) -> dict[str, object]:
        disclosure = self.report.disclosure
        return {
            "receipt": disclosure.receipt,
            "corp_code": disclosure.corp_code,
            "company_name": disclosure.corp_name,
            "report_name": disclosure.report_name,
            "remarks": disclosure.remarks,
            "published_on": disclosure.filed_on.isoformat(),
            "source_url": disclosure.source_url,
            "archive_sha256": hashlib.sha256(self.report.archive).hexdigest(),
            "failure": self.failure,
            "excluded_after_cutoff": self.excluded_after_cutoff,
            "candidate_count": len(self.candidates),
        }


def candidate_from_cash_value(
    report: StoredCashReport, key: CandidateKey, value: CashValue
) -> DisclosureCandidate:
    disclosure, evidence = report.disclosure, value.evidence
    if (
        value.query.corp_code != disclosure.corp_code
        or key
        != CandidateKey(
            disclosure.corp_code, "cash", "cash-and-cash-equivalents", value.basis, "KRW"
        )
        or evidence.receipt_number != disclosure.receipt
        or evidence.source_url != disclosure.source_url
    ):
        raise ValueError("cash_candidate_source_mismatch")
    source = CandidateSource(
        disclosure.receipt + ".xml",
        disclosure.filed_on,
        evidence.source_url,
        evidence.document_sha256,
        evidence.locator,
        evidence.context,
    )
    return DisclosureCandidate(key, value.as_of, source)


def read_cash_candidates(
    report: StoredCashReport,
    key: CandidateKey,
    basis: CashBasis,
    checked_at: datetime,
    *,
    report_code: str = "11011",
) -> ReportCashCandidates:
    """Require a supported complete period set; never drop a failed comparison column."""
    disclosure = report.disclosure
    if key != CandidateKey(key.corp_code, "cash", "cash-and-cash-equivalents", basis, "KRW"):
        raise ValueError("cash_candidate_key_mismatch")
    if disclosure.corp_code != key.corp_code:
        raise ValueError("request_company_mismatch")
    candidates: list[DisclosureCandidate] = []
    try:
        files = read_archive(report.archive)
        document_id = f"{disclosure.receipt}.xml"
        if document_id not in files:
            raise ValueError("main_document_missing")
        document = files[document_id]
        digest = hashlib.sha256(document).hexdigest()
        section = find_cash_source(document, key.corp_code, basis, report_code=report_code)
        evidence = CashEvidence(
            disclosure.source_url,
            digest,
            section.locator,
            "지정 공시 본문의 명시적 재무상태표 구역",
            disclosure.receipt,
        )
        dates: tuple[date, ...]
        balance_table = None
        if section.kind == "cash_flow":
            dates = (cash_flow_period(section.text, basis)[1],)
        elif section.kind == "own_statement":
            dates = own_statement_dates(section.text)
        else:
            balance_table = BalanceTable(section.text)
            dates = cash_table_dates(balance_table)
        for actual_date in dates:
            scope: CashScope = "consolidated" if basis == "consolidated" else "standalone"
            value = extract_document_cash(
                CashQuery(key.corp_code, actual_date, scope),
                document,
                section,
                basis,
                evidence,
                checked_at,
                balance_table=balance_table,
            )
            if not isinstance(value, CashValue):
                return ReportCashCandidates(
                    report,
                    (),
                    f"cash_column_unavailable:{actual_date}:{value.reason}:{value.detail}",
                    table_issue=value.table_issue or CashTableIssue.COLUMN,
                )
            candidates.append(candidate_from_cash_value(report, key, value))
    except BalanceConflict as error:
        return ReportCashCandidates(report, (), str(error), table_issue=CashTableIssue.CONFLICT)
    except AmbiguousPeriodColumns as error:
        return ReportCashCandidates(report, (), str(error), table_issue=CashTableIssue.COLUMN)
    except (CollectionError, ValueError) as error:
        return ReportCashCandidates(report, (), str(error))
    return ReportCashCandidates(report, tuple(candidates))
