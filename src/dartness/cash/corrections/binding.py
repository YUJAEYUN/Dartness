"""Bind actual whole native documents and web evidence; compare cells without choosing latest."""

import hashlib
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import cast
from zoneinfo import ZoneInfo

from dartness.cash.contract import CashBasis, CashQuery, CashScope, CashValue
from dartness.cash.corrections.comparison import CorrectionCashComparison
from dartness.cash.evidence import STATEMENT_CONFLICT
from dartness.cash.extraction.candidates import StoredCashReport
from dartness.cash.result import CashReportResult
from dartness.cash.verification.statements import matches_quarter_term
from dartness.cash.workflows.report import inspect_cash_report
from dartness.corrections.details import same_rendering
from dartness.corrections.evidence import (
    CorrectionAssessment,
    CorrectionEvidence,
    ReportVersion,
    assess_correction,
)
from dartness.corrections.html import ErrataObservation, read_errata
from dartness.corrections.observation import CorrectionWebObservation, observe_correction_web
from dartness.corrections.titles import verified_quarter_term
from dartness.disclosures.candidate import (
    CandidateKey,
    CandidateRequest,
    CandidateSource,
    DisclosureCandidate,
)
from dartness.disclosures.document import PERIODIC_KINDS, NativeReportMetadata, read_native_metadata
from dartness.disclosures.responses import CollectionError, read_archive
from dartness.query.contract import SelectedDate


@dataclass(frozen=True)
class CorrectionWebInputs:
    original_main: bytes
    correction_main: bytes
    errata_html: bytes
    errata_url: str
    observed_at: datetime

    def __post_init__(self) -> None:
        if not isinstance(self.observed_at, datetime) or self.observed_at.utcoffset() is None:
            raise ValueError("aware_web_observation_time_required")


@dataclass(frozen=True)
class NativeCorrectionBinding:
    request: CandidateRequest
    actual_date: date
    sources: tuple[StoredCashReport, StoredCashReport]
    original: CashReportResult | None
    correction: CashReportResult | None
    metadata: tuple[NativeReportMetadata, ...]
    observation: CorrectionWebObservation | None
    relation: CorrectionAssessment | None
    comparison: CorrectionCashComparison | None
    failure: str | None

    @property
    def status(self) -> str:
        return self.comparison.status if self.comparison else "needs_review"

    def to_dict(self) -> dict[str, object]:
        return {
            "run_scope": "specified_correction_pair_only",
            "status": self.status,
            "failure": self.failure,
            "requested_as_of": self.request.run.anchor_date.isoformat(),
            "actual_as_of": self.actual_date.isoformat(),
            "basis": self.request.key.basis,
            "corp_code": self.request.key.corp_code,
            "currency": self.request.key.currency,
            "executed_at": self.request.run.executed_at.isoformat(),
            "sources": [
                {
                    "receipt": source.disclosure.receipt,
                    "main_filename": source.disclosure.receipt + ".xml",
                    "published_on": source.disclosure.filed_on.isoformat(),
                    "source_url": source.disclosure.source_url,
                    "archive_sha256": hashlib.sha256(source.archive).hexdigest(),
                }
                for source in self.sources
            ],
            "native_metadata": [meta.to_dict() for meta in self.metadata],
            "original": self.original.to_dict() if self.original else None,
            "correction": self.correction.to_dict() if self.correction else None,
            "web_observation": self.observation.to_dict() if self.observation else None,
            "relation_status": self.relation.status if self.relation else None,
            "relation_reason": self.relation.reason if self.relation else None,
            "comparison_reason": self.comparison.reason if self.comparison else None,
            "full_document_binding_verified": self.comparison is not None
            and self.comparison.status != "needs_review",
            "latest_correction_verified": False,
            "selected_receipt": None,
        }


def _version_cell(report: CashReportResult) -> CashValue:
    # Compare like-for-like source cells across versions, never release a held balance.
    value = report.document_value if report.failure == STATEMENT_CONFLICT else report.value
    if not isinstance(value, CashValue):
        raise ValueError("native_cash_value_unavailable")
    return value


def _version(
    report: CashReportResult, meta: NativeReportMetadata, key: CandidateKey
) -> ReportVersion:
    value = _version_cell(report)
    evidence = value.evidence
    source = CandidateSource(
        report.disclosure.receipt,
        report.disclosure.filed_on,
        evidence.source_url,
        evidence.document_sha256,
        evidence.locator,
        evidence.context,
    )
    return ReportVersion(
        DisclosureCandidate(key, value.as_of, source),
        report.disclosure,
        PERIODIC_KINDS[meta.report_code],
        meta.period_start,
        meta.period_end,
    )


def _compact_change_locations(
    changes: tuple[tuple[str, ...], ...],
) -> tuple[tuple[str, ...], ...]:
    # The viewer can insert line breaks into the location without changing any other cell.
    return tuple(("".join(row[0].split()), *row[1:]) for row in changes)


def _check_report_period(
    targets: tuple[ErrataObservation, ...], metadata: tuple[NativeReportMetadata, ...]
) -> str | None:
    for target in targets:
        if target.report_month is not None and any(
            target.report_month != f"{meta.period_end:%Y.%m}" for meta in metadata
        ):
            raise ValueError("report_period_mismatch")
    quarters = tuple(target.quarter for target in targets if target.quarter is not None)
    return verified_quarter_term(quarters, metadata) if quarters else None


def _check_errata_agreement(
    native_errata: ErrataObservation,
    observed: ErrataObservation,
    metadata: tuple[NativeReportMetadata, ...],
    quarterly: bool,
    errata_html: bytes,
) -> str | None:
    # Even matching errata can both refer to the wrong reporting period.
    term = _check_report_period((native_errata, observed), metadata)
    if (
        native_errata.corrected_on != observed.corrected_on
        or native_errata.first_submitted_on != observed.first_submitted_on
        or native_errata.report_kind != observed.report_kind
    ):
        raise ValueError("native_web_errata_mismatch")
    if not quarterly:
        if (native_errata.changes, native_errata.details) != (observed.changes, observed.details):
            raise ValueError("native_web_errata_mismatch")
        return term
    if _same_rows(native_errata, observed, observed):
        return term
    unwrapped = read_errata(errata_html, join_wrapped_text=True)
    if _same_rows(native_errata, observed, unwrapped):
        return term
    if metadata and metadata[-1].correction is not None:
        xml = metadata[-1].correction.text.encode()
        inline = read_errata(xml, native=True, join_wrapped_text=True)
        if _same_rows(inline, observed, unwrapped):
            return term
    raise ValueError("native_web_errata_mismatch")


def _same_rows(
    native: ErrataObservation, web: ErrataObservation, unwrapped: ErrataObservation
) -> bool:
    rows = [_compact_change_locations(o.changes) for o in (native, web, unwrapped)]
    if not same_rendering(*rows):
        return False
    if native.details == web.details:
        return True
    if not (native.details and web.details and unwrapped.details):
        return False
    return same_rendering(
        native.details.to_dict(), web.details.to_dict(), unwrapped.details.to_dict()
    )


def _main_document(source: StoredCashReport) -> bytes:
    members = read_archive(source.archive)
    filename = source.disclosure.receipt + ".xml"
    if filename not in members:
        raise ValueError("main_document_missing")
    return members[filename]


def _check_quarter_pair(
    actual_date: date,
    original: NativeReportMetadata,
    corrected: NativeReportMetadata,
    before: CashReportResult,
    after: CashReportResult,
    observation: CorrectionWebObservation,
    term: str | None,
) -> None:
    first, last = before.disclosure, after.disclosure
    title = f"분기보고서 ({actual_date:%Y.%m})"
    if first.report_name != title or last.report_name != "[기재정정]" + title:
        raise ValueError("report_period_mismatch")
    # Both histories have already been checked for equality and both required receipts.
    if (
        len(observation.original_history) != 2
        or "정" in last.remarks
        or first.filed_on > last.filed_on
    ):
        raise ValueError("correction_family_history_mismatch")
    if original.period_start != corrected.period_start or not (
        original.period_end == corrected.period_end == actual_date
    ):
        raise ValueError("report_period_mismatch")
    # Compare the two statements within each version. The correction may change the amount.
    for report in (before, after):
        comparison = report.statement_comparison
        if comparison is None or comparison.status != "matched":
            if first.filed_on == last.filed_on:
                raise ValueError("quarter_statement_comparison_required")
            raise ValueError("later_quarter_statement_comparison_required")
        if term is not None and not matches_quarter_term(comparison, term):
            raise ValueError("report_period_mismatch")


def bind_native_correction(
    request: CandidateRequest,
    actual_date: date,
    original: StoredCashReport,
    correction: StoredCashReport,
    web: CorrectionWebInputs,
    *,
    report_code: str = "11011",
) -> NativeCorrectionBinding:
    if not isinstance(request, CandidateRequest) or request.key != CandidateKey(
        request.key.corp_code, "cash", "cash-and-cash-equivalents", request.key.basis, "KRW"
    ):
        raise ValueError("cash_correction_request_required")
    if any(
        source.disclosure.corp_code != request.key.corp_code for source in (original, correction)
    ):
        raise ValueError("request_company_mismatch")
    if request.key.basis not in ("separate", "individual", "standalone", "consolidated"):
        raise ValueError("supported_native_basis_required")
    SelectedDate(request.run, actual_date)
    a = b = None
    metadata: tuple[NativeReportMetadata, ...] = ()
    observation = None
    relation = None
    comparison = None
    failure: str | None = None
    try:
        quarterly = report_code == "11013"
        same_day = original.disclosure.filed_on == correction.disclosure.filed_on
        if report_code != "11011" and not quarterly:
            raise ValueError("unsupported_correction_report_kind")
        if (
            max(source.disclosure.filed_on for source in (original, correction))
            > request.run.execution_date
        ):
            raise ValueError("after_cutoff")
        observation_day = web.observed_at.astimezone(ZoneInfo("Asia/Seoul")).date()
        if observation_day > request.run.execution_date or (
            quarterly
            and (
                web.observed_at > request.run.executed_at
                or observation_day != request.run.execution_date
            )
        ):
            raise ValueError("observation_after_run")
        observation = observe_correction_web(
            original.disclosure,
            correction.disclosure,
            web.original_main,
            web.correction_main,
            web.errata_html,
            web.observed_at,
            errata_url=web.errata_url,
            report_kind=PERIODIC_KINDS[report_code],
        )
        documents = (_main_document(original), _main_document(correction))
        metadata = tuple(
            read_native_metadata(document, periodic=quarterly) for document in documents
        )
        ma, mb = metadata
        if any(meta.report_code != report_code for meta in metadata):
            raise ValueError("native_correction_report_kind_mismatch")
        if ma.correction is not None or mb.correction is None:
            raise ValueError("native_correction_pair_shape")
        if not all(meta.period_start <= actual_date <= meta.period_end for meta in metadata):
            raise ValueError("comparative_period_not_supported_by_version_v1")
        native_errata = read_errata(mb.correction.text.encode(), native=True)
        observed = observation.errata
        native_errata.check_listing(
            original.disclosure.report_name, correction.disclosure.report_name
        )
        term = _check_errata_agreement(
            native_errata, observed, metadata, quarterly, web.errata_html
        )
        basis = cast(CashBasis, request.key.basis)
        scope: CashScope = "consolidated" if basis == "consolidated" else "standalone"
        query = CashQuery(request.key.corp_code, actual_date, scope)
        a = inspect_cash_report(
            original.disclosure,
            query,
            basis,
            Decimal(0),
            original.archive,
            request.run.executed_at,
            report_code=report_code,
        )
        b = inspect_cash_report(
            correction.disclosure,
            query,
            basis,
            Decimal(0),
            correction.archive,
            request.run.executed_at,
            report_code=report_code,
        )
        if quarterly and (not same_day or term is not None):
            _check_quarter_pair(actual_date, ma, mb, a, b, observation, term)
        va, vb = _version(a, ma, request.key), _version(b, mb, request.key)
        errata_source = CandidateSource(
            correction.disclosure.receipt,
            correction.disclosure.filed_on,
            correction.disclosure.source_url,
            hashlib.sha256(documents[1]).hexdigest(),
            mb.correction.locator + " / " + native_errata.first_submission_locator,
            f"{native_errata.report_kind} / 최초 제출일 {native_errata.first_submitted_on}\n"
            + "\n".join(" | ".join(row) for row in native_errata.changes),
        )
        proof = CorrectionEvidence(
            native_errata.first_submitted_on,
            errata_source,
            observation.viewer_relation,
            (web.original_main, web.correction_main) if quarterly and same_day else None,
        )
        relation = assess_correction(request, va, vb, proof)
        comparison = CorrectionCashComparison(relation, _version_cell(a), _version_cell(b))
        failure = comparison.reason
    except (CollectionError, ValueError) as error:
        failure = str(error)
    return NativeCorrectionBinding(
        request,
        actual_date,
        (original, correction),
        a,
        b,
        metadata,
        observation,
        relation,
        comparison,
        failure,
    )
