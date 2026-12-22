"""Select the latest validated periodic source at the requested financial date."""

import hashlib
import re
from collections.abc import Iterable
from copy import deepcopy
from dataclasses import dataclass, field, replace
from datetime import date, datetime
from decimal import Decimal
from typing import Self
from zoneinfo import ZoneInfo

from dartness.cash.contract import (
    CashBasis,
    CashQuery,
    CashScope,
    CashTableIssue,
    CashValue,
    FinancialApiConfig,
    bases_for_scope,
    validate_cash_minimum,
)
from dartness.cash.corrections.binding import CorrectionWebInputs, bind_native_correction
from dartness.cash.evidence import STATEMENT_CONFLICT, CellAudit
from dartness.cash.extraction.candidates import (
    ReportCashCandidates,
    StoredCashReport,
    candidate_from_cash_value,
    read_cash_candidates,
)
from dartness.cash.result import CashReportResult, FinancialCashResult
from dartness.cash.verification.cell_review import CellExecutor, CellTask
from dartness.cash.workflows.crosscheck import XbrlSource, apply_xbrl
from dartness.cash.workflows.filing_attachments import attachment_body, verify_attachment
from dartness.cash.workflows.filing_notices import periodic_notice, separate_transaction
from dartness.cash.workflows.filing_selection import FilingTarget, choose_filing
from dartness.cash.workflows.financial_api import query_cash_financial_api
from dartness.cash.workflows.financial_routing import (
    FinancialRoute,
    FinancialRouting,
    api_report_code,
)
from dartness.cash.workflows.report import (
    OWN_CELL_CONTRACT,
    inspect_cash_report,
    pending_cell_task,
    pending_own_task,
    replay_cell_review,
)
from dartness.corrections.html import read_body_history
from dartness.disclosures.candidate import CandidateKey, CandidateRequest, DisclosureCandidate
from dartness.disclosures.document import PERIODIC_KINDS, NativeReportMetadata, read_native_metadata
from dartness.disclosures.history import FilingHistory
from dartness.disclosures.market_history import MarketCompanyHistory
from dartness.disclosures.responses import CollectionError, read_archive
from dartness.disclosures.types import Disclosure
from dartness.disclosures.viewer import MAX_VIEWER_PAGE_BYTES, viewer_section_url
from dartness.query.contract import QueryRun
from dartness.review.interpretation import AgentExecutionError, AgentRole, AgentRun
from dartness.subagent_handoff import RecordedSubagents

type CashFilingHistory = FilingHistory | MarketCompanyHistory

_PERIODIC_TITLE = r"(?:사업|반기|분기)보고서 \((?P<year>[0-9]{4})\.(?P<month>[0-9]{2})\)"
_REGULAR_TITLE = re.compile(r"(?:\[기재정정\])?" + _PERIODIC_TITLE)
_LATEST_TITLE = re.compile(r"(?:\[기재정정\]|\[(?:첨부정정|첨부추가)\])?" + _PERIODIC_TITLE)


@dataclass(frozen=True)
class BodyObservation:
    receipt: str
    payload: bytes
    observed_at: datetime


@dataclass(frozen=True)
class CorrectionPair:
    original_receipt: str
    correction_receipt: str
    web: CorrectionWebInputs


@dataclass(frozen=True)
class CorrectionLookup:
    """One eligible quarterly pair still missing the official errata response."""

    original: BodyObservation
    correction: BodyObservation
    errata_url: str

    def with_errata(self, payload: bytes, observed_at: datetime) -> CorrectionPair:
        if len(payload) > MAX_VIEWER_PAGE_BYTES:
            raise ValueError("correction_errata_too_large")
        if (
            observed_at.utcoffset() is None
            or max(self.original.observed_at, self.correction.observed_at) > observed_at
            or observed_at.astimezone(ZoneInfo("Asia/Seoul")).date()
            != self.correction.observed_at.astimezone(ZoneInfo("Asia/Seoul")).date()
        ):
            raise ValueError("correction_errata_observation_order")
        return CorrectionPair(
            self.original.receipt,
            self.correction.receipt,
            CorrectionWebInputs(
                self.original.payload,
                self.correction.payload,
                payload,
                self.errata_url,
                observed_at,
            ),
        )


def quarterly_correction_lookup(
    original: Disclosure,
    correction: Disclosure,
    original_body: BodyObservation,
    correction_body: BodyObservation,
) -> CorrectionLookup:
    """Bind the location to both official body histories before spending a web request."""
    if (
        original.corp_code != correction.corp_code
        or original.filed_on > correction.filed_on
        or not re.fullmatch(r"분기보고서 \([0-9]{4}\.[0-9]{2}\)", original.report_name)
        or correction.report_name != "[기재정정]" + original.report_name
    ):
        raise ValueError("quarterly_correction_pair_required")
    if "정" in correction.remarks:
        raise ValueError("further_correction_unresolved")
    expected = {
        (original.receipt, original.filed_on, False),
        (correction.receipt, correction.filed_on, True),
    }
    for disclosure, body in ((original, original_body), (correction, correction_body)):
        if body.receipt != disclosure.receipt:
            raise ValueError("correction_body_receipt_mismatch")
        entries = read_body_history(
            body.payload, disclosure.corp_code, disclosure.receipt, report_kind="분기보고서"
        )
        if {(entry.receipt, entry.filed_on, entry.is_correction) for entry in entries} != expected:
            raise ValueError("correction_family_history_mismatch")
    url = viewer_section_url(
        correction_body.payload, correction.receipt, correction.corp_code, "정정신고(보고)"
    )
    if url is None:
        raise ValueError("errata_location_required")
    return CorrectionLookup(original_body, correction_body, url)


@dataclass(frozen=True)
class LatestCashResult:
    request: CandidateRequest
    history: CashFilingHistory
    inputs: tuple[StoredCashReport, ...]
    minimum_krw: Decimal
    sources: tuple[ReportCashCandidates, ...]
    report: CashReportResult | None
    reason: str | None
    validity: dict[str, object] | None
    financial_api: FinancialCashResult | None = None
    financial_api_requested: bool = False
    latest_period_only: bool = False
    correction_lookup: CorrectionLookup | None = None
    failed_cell_review: CellAudit | None = None
    selected_candidate: DisclosureCandidate | None = None
    selected_metadata: NativeReportMetadata | None = field(default=None, repr=False)

    def __post_init__(self) -> None:
        # Updating viewer evidence must preserve the original source selection.
        report = self.report
        if report is None:
            return
        candidate = self.selected_candidate
        api_hash = self.financial_api.report.api_response_sha256 if self.financial_api else None
        if (
            candidate is None
            or candidate.key != self.request.key
            or report.query.corp_code != self.request.key.corp_code
            or report.basis != self.request.key.basis
            or report.request_run != self.request.run
            or report.minimum_krw != self.minimum_krw
            or report.query.as_of != candidate.actual_date
            or report.disclosure.receipt + ".xml" != candidate.source.document_id
            or report.disclosure.filed_on != candidate.source.published_on
            or report.document_sha256 != candidate.source.document_sha256
            or report.api_response_sha256 != api_hash
        ):
            raise ValueError("latest_cash_report_mismatch")

    def with_report(self, report: CashReportResult) -> Self:
        api = replace(self.financial_api, report=report) if self.financial_api else None
        return replace(
            self,
            report=report,
            financial_api=api,
            reason=report.failure if report.status == "needs_review" else self.reason,
        )

    @property
    def status(self) -> str:
        return self.report.status if self.report else "needs_review"

    @property
    def table_issue(self) -> CashTableIssue | None:
        # Source selection stops at the first unreadable filing.
        if self.report is None and self.sources:
            return self.sources[-1].table_issue
        return None

    def _stored_validity(self) -> dict[str, object] | None:
        validity = deepcopy(self.validity)
        if validity and self.report is not None:
            # Bound reports already identify the source. Preserve byte-for-byte replay
            # of previously saved financial API results.
            for name in ("receipt", "period_end", "archive_sha256"):
                validity.pop(name, None)
        return validity

    def to_dict(self) -> dict[str, object]:
        data: dict[str, object] = {
            "run_scope": (
                "captured_history_latest_period_family"
                if self.latest_period_only
                else "captured_history_periodic_reports"
            ),
            "status": self.status,
            "reason": self.reason,
            "selection_policy": "latest_valid_publication_at_selected_financial_date",
            "requested_as_of": self.request.run.anchor_date.isoformat(),
            "earliest_date": self.request.run.earliest_date.isoformat(),
            "executed_at": self.request.run.executed_at.isoformat(),
            "basis": self.request.key.basis,
            "minimum_krw": str(self.minimum_krw),
            "history": self.history.to_dict(),
            "input_archives": [
                ReportCashCandidates(source, ()).to_dict() for source in self.inputs
            ],
            "sources": [source.to_dict() for source in self.sources],
            "validity": self._stored_validity(),
            "latest_correction_verified": (
                self.report is not None and self.reason != "financial_api_selected_source_mismatch"
            ),
            "selected_receipt": self.report.disclosure.receipt if self.report else None,
            "selected_report": self.report.to_dict() if self.report else None,
        }

        if self.financial_api is not None:
            data["financial_api"] = self.financial_api.to_dict()["financial_api"]
        elif self.financial_api_requested:
            data["financial_api"] = {
                "path": "not_requested",
                "reason": self.reason,
                "responses_received": 0,
            }
        if self.failed_cell_review is not None:
            data["cell_review_audit"] = self.failed_cell_review.to_dict()
        return data


def _metadata(report: StoredCashReport) -> NativeReportMetadata:
    files = read_archive(report.archive)
    name = report.disclosure.receipt + ".xml"
    if name not in files:
        raise ValueError("main_document_missing")
    try:
        meta = read_native_metadata(
            files[name], periodic=True, expected_company=report.disclosure.corp_code
        )
    except ValueError as error:
        if str(error) == "document_company_mismatch":
            raise ValueError("source_incomplete:document_company_mismatch") from error
        raise
    if meta.period_end > report.disclosure.filed_on:
        raise ValueError("report_period_after_publication")
    kind = PERIODIC_KINDS[meta.report_code]
    title = re.fullmatch(
        r"(?:\[기재정정\]|\[첨부추가\])?" + kind + r" \(([0-9]{4})\.([0-9]{2})\)",
        report.disclosure.report_name,
    )
    if title is None or (int(title[1]), int(title[2])) != (
        meta.period_end.year,
        meta.period_end.month,
    ):
        raise ValueError("listing_native_report_period_mismatch")
    return meta


def _mentions(title: str, words: Iterable[str]) -> bool:
    # Broaden detection of possible reports and warnings, never the exemptions.
    compact = "".join(title.split())
    return any(word in compact for word in words)


def periodic_candidates(items: tuple[Disclosure, ...]) -> tuple[Disclosure, ...]:
    """Select cash report archives without dropping unsupported titles from validation."""
    return tuple(
        row
        for row in items
        if _mentions(row.report_name, PERIODIC_KINDS.values())
        and not periodic_notice(row.report_name)
    )


def _requires_withdrawal_review(title: str) -> bool:
    if not _mentions(title, ("철회", "정정명령", "제출요구")):
        return False
    return not separate_transaction(title)


def _periodic_title_rows(items: tuple[Disclosure, ...]) -> tuple[Disclosure, ...]:
    periodic = periodic_candidates(items)
    if any(_requires_withdrawal_review(row.report_name) for row in items) or any(
        "철" in row.remarks for row in periodic
    ):
        raise ValueError("withdrawal_or_order_requires_review")
    return periodic


def _periodic_rows(items: tuple[Disclosure, ...]) -> tuple[Disclosure, ...]:
    rows = _periodic_title_rows(items)
    if any(_REGULAR_TITLE.fullmatch(row.report_name) is None for row in rows):
        raise ValueError("unsupported_periodic_filing")
    return rows


def latest_period_rows(
    items: tuple[Disclosure, ...], *, basis: str = "standalone"
) -> tuple[Disclosure, ...]:
    """Listing periods narrow downloads only; native dates and relationships still certify facts."""
    rows = _periodic_title_rows(items)
    if not rows:
        raise ValueError("no_periodic_sources_in_captured_history")
    periods: dict[date, list[Disclosure]] = {}
    for row in rows:
        match = _LATEST_TITLE.fullmatch(row.report_name)
        if match is None:
            raise ValueError("unsupported_periodic_filing")
        try:
            period = date(int(match["year"]), int(match["month"]), 1)
        except ValueError:
            raise ValueError("unsupported_periodic_filing") from None
        periods.setdefault(period, []).append(row)
    latest = tuple(periods[max(periods)])
    if any(row.report_name.startswith("[첨부") for row in latest):
        if basis not in bases_for_scope("standalone"):
            raise ValueError("unsupported_periodic_filing")
        return (attachment_body(latest),)
    return latest


def _body_observation(
    request: CandidateRequest, receipt: str, bodies: tuple[BodyObservation, ...]
) -> BodyObservation:
    proofs = tuple(body for body in bodies if body.receipt == receipt)
    if len(proofs) != 1:
        raise ValueError("selected_body_observation_required")
    proof = proofs[0]
    if (
        not isinstance(proof.observed_at, datetime)
        or proof.observed_at.utcoffset() is None
        or proof.observed_at > request.run.executed_at
        or proof.observed_at.astimezone(ZoneInfo("Asia/Seoul")).date() != request.run.execution_date
    ):
        raise ValueError("body_observation_execution_day_required")
    return proof


def _correction_pair(
    request: CandidateRequest,
    stored: StoredCashReport,
    family: tuple[StoredCashReport, ...],
    metadata: dict[str, NativeReportMetadata],
    proof: BodyObservation,
    bodies: tuple[BodyObservation, ...],
    pairs: tuple[CorrectionPair, ...],
) -> tuple[StoredCashReport, CorrectionWebInputs] | CorrectionLookup:
    receipt = stored.disclosure.receipt
    meta = metadata[receipt]
    if len(family) != 2 or meta.report_code not in ("11011", "11013") or meta.correction is None:
        raise ValueError("unsupported_correction_family")
    originals = tuple(r for r in family if metadata[r.disclosure.receipt].correction is None)
    if len(originals) != 1:
        raise ValueError("original_version_required")
    original = originals[0]
    links = tuple(
        p
        for p in pairs
        if (p.original_receipt, p.correction_receipt) == (original.disclosure.receipt, receipt)
    )
    if meta.report_code == "11013":
        lookup = quarterly_correction_lookup(
            original.disclosure,
            stored.disclosure,
            _body_observation(request, original.disclosure.receipt, bodies),
            proof,
        )
        if not links:
            return lookup
        if len(links) == 1:
            web = links[0].web
            if (lookup.original.payload, proof.payload) != (web.original_main, web.correction_main):
                raise ValueError("correction_observed_bodies_mismatch")
            if lookup.errata_url != web.errata_url:
                raise ValueError("errata_location_mismatch")
            return original, lookup.with_errata(web.errata_html, web.observed_at).web
    if len(links) != 1:
        raise ValueError("correction_pair_evidence_required")
    return original, links[0].web


def _attachment_evidence(
    request: CandidateRequest, history: CashFilingHistory, row: Disclosure, proof: BodyObservation
) -> dict[str, object]:
    if not row.report_name.startswith("[첨부추가]") and "정" not in row.remarks:
        return {}
    items = history.replay(request.run.executed_at).items
    receipt = verify_attachment(row, items, proof.payload, request.run.execution_date)
    return {"attachment_receipts": [receipt]}


def _validity(
    request: CandidateRequest,
    receipt: str,
    actual_date: date,
    reports: dict[str, StoredCashReport],
    metadata: dict[str, NativeReportMetadata],
    bodies: tuple[BodyObservation, ...],
    pairs: tuple[CorrectionPair, ...],
    *,
    history: CashFilingHistory,
) -> dict[str, object] | CorrectionLookup:
    stored, meta = reports[receipt], metadata[receipt]
    family = tuple(
        report
        for key, report in reports.items()
        if (metadata[key].report_code, metadata[key].period_start, metadata[key].period_end)
        == (meta.report_code, meta.period_start, meta.period_end)
    )
    proof = _body_observation(request, receipt, bodies)
    entries = read_body_history(
        proof.payload, request.key.corp_code, receipt, report_kind=PERIODIC_KINDS[meta.report_code]
    )
    expected = {(r.disclosure.receipt, r.disclosure.filed_on) for r in family}
    if {(e.receipt, e.filed_on) for e in entries} != expected:
        raise ValueError("body_listing_history_mismatch")
    if any(e.is_correction != (metadata[e.receipt].correction is not None) for e in entries):
        raise ValueError("body_native_correction_mismatch")
    if stored.disclosure.filed_on != max(e.filed_on for e in entries):
        raise ValueError("selected_version_not_latest_in_family")
    audit: dict[str, object] = {
        "scope": "selected_periodic_family_in_captured_history",
        "receipt": receipt,
        "period_end": meta.period_end.isoformat(),
        "archive_sha256": hashlib.sha256(stored.archive).hexdigest(),
        "body_response_sha256": hashlib.sha256(proof.payload).hexdigest(),
        "body_observed_at": proof.observed_at.isoformat(),
        "family_receipts": [e.receipt for e in entries],
    }
    if len(family) == 1:
        row = stored.disclosure
        if meta.correction is not None or "정정" in row.report_name:
            raise ValueError("correction_unresolved")
        audit.update(_attachment_evidence(request, history, row, proof))
        return audit
    pair = _correction_pair(request, stored, family, metadata, proof, bodies, pairs)
    if isinstance(pair, CorrectionLookup):
        return pair
    original, web = pair
    binding = bind_native_correction(
        request, actual_date, original, stored, web, report_code=meta.report_code
    )
    if binding.status not in ("amounts_equal", "amounts_differ") or binding.observation is None:
        raise ValueError("correction_binding_unresolved:" + str(binding.failure))
    if {(e.receipt, e.filed_on) for e in binding.observation.correction_history} != expected:
        raise ValueError("correction_family_history_mismatch")
    if "정" in stored.disclosure.remarks:
        raise ValueError("further_correction_unresolved")
    audit["correction_binding"] = binding.to_dict()
    return audit


def _latest_request(
    run: QueryRun,
    corp_code: str,
    basis: CashBasis,
    minimum_krw: Decimal,
    latest_period_only: bool,
    recorded_cell_review: RecordedSubagents | None,
    financial_api: FinancialRoute,
) -> CandidateRequest:
    if run.request.query_type != "cash" or basis not in (
        "separate",
        "individual",
        "standalone",
        "consolidated",
    ):
        raise ValueError("explicit_cash_run_and_basis_required")
    validate_cash_minimum(minimum_krw)
    if type(latest_period_only) is not bool or (
        latest_period_only and run.request.mode != "latest"
    ):
        raise ValueError("latest_period_scope_requires_latest_mode")
    if recorded_cell_review is not None:
        if not isinstance(recorded_cell_review, RecordedSubagents):
            raise ValueError("typed_recorded_cell_review_required")
        if not latest_period_only:
            raise ValueError("recorded_cell_review_requires_latest_period")
        if financial_api is not None:
            raise ValueError("recorded_cell_review_offline_only")
    return CandidateRequest(
        run, CandidateKey(corp_code, "cash", "cash-and-cash-equivalents", basis, "KRW")
    )


def _listed_archives(
    request: CandidateRequest,
    history: CashFilingHistory,
    reports: tuple[StoredCashReport, ...],
    latest_period_only: bool,
) -> dict[str, StoredCashReport]:
    if history.request.corp_code != request.key.corp_code:
        raise ValueError("history_company_mismatch")
    if isinstance(history, MarketCompanyHistory) and request.run.request.mode != "latest":
        raise ValueError("shared_listing_requires_latest")
    items = history.replay(request.run.executed_at).items
    listed = (
        latest_period_rows(items, basis=request.key.basis)
        if latest_period_only
        else _periodic_rows(items)
    )
    archives = {source.disclosure.receipt: source for source in reports}
    if len(archives) != len(reports) or set(archives) != {row.receipt for row in listed}:
        raise ValueError("periodic_source_set_incomplete_or_duplicate")
    if any(archives[row.receipt].disclosure != row for row in listed):
        raise ValueError("source_listing_metadata_mismatch")
    return archives


@dataclass
class _SourceSelection:
    """Keep the sources read so far and the cell audit even if a later check fails."""

    request: CandidateRequest
    basis: CashBasis
    minimum_krw: Decimal
    sources: list[ReportCashCandidates] = field(default_factory=list)
    reviewed: CashReportResult | None = None

    def inspect(
        self,
        source: StoredCashReport,
        meta: NativeReportMetadata,
        actual_date: date,
        reviewer: CellExecutor | None = None,
    ) -> CashReportResult:
        scope: CashScope = "consolidated" if self.basis == "consolidated" else "standalone"
        return inspect_cash_report(
            source.disclosure,
            CashQuery(self.request.key.corp_code, actual_date, scope),
            self.basis,
            self.minimum_krw,
            source.archive,
            self.request.run.executed_at,
            report_code=meta.report_code,
            cell_reviewer=reviewer,
        )

    def read(
        self,
        source: StoredCashReport,
        meta: NativeReportMetadata,
        reviewer: CellExecutor | None,
    ) -> None:
        run, key = self.request.run, self.request.key
        candidates = read_cash_candidates(
            source, key, self.basis, run.executed_at, report_code=meta.report_code
        )
        if (
            candidates.failure
            and reviewer is not None
            and meta.correction is None
            and run.earliest_date <= meta.period_end <= run.anchor_date
        ):
            # Only the attested cover period, not an inferred comparative date.
            self.reviewed = self.inspect(source, meta, meta.period_end, reviewer)
            reviewed_value = self.reviewed.document_value or self.reviewed.value
            if isinstance(reviewed_value, CashValue) and self.reviewed.cell_review_audit:
                recovered = candidate_from_cash_value(source, key, reviewed_value)
                candidates = ReportCashCandidates(source, (recovered,))
        self.sources.append(candidates)
        if candidates.failure:
            raise ValueError("source_incomplete:" + candidates.failure)
        if any(c.actual_date > meta.period_end for c in candidates.candidates):
            raise ValueError("financial_column_after_report_period")

    def candidate_for(self, target: FilingTarget) -> DisclosureCandidate:
        matches = tuple(
            c
            for source in self.sources
            for c in source.candidates
            if c.actual_date == target.actual_date
            and c.source.document_id == target.receipt + ".xml"
        )
        if not matches:
            raise ValueError("latest_period_current_column_required")
        if len(set(matches)) != 1:
            raise ValueError("same_day_publication_ambiguous")
        return matches[0]

    def collect(
        self,
        archives: dict[str, StoredCashReport],
        metadata: dict[str, NativeReportMetadata],
        reviewer: CellExecutor | None = None,
    ) -> None:
        for receipt, source in archives.items():
            self.read(source, metadata[receipt], reviewer if len(archives) == 1 else None)


def _filing_target(
    selection: _SourceSelection,
    archives: dict[str, StoredCashReport],
    metadata: dict[str, NativeReportMetadata],
    latest_period_only: bool,
) -> FilingTarget:
    if latest_period_only:
        dates = ((key, meta.period_end) for key, meta in metadata.items())
    else:
        # A historical date may be a comparative column of a later filing.
        selection.collect(archives, metadata)
        dates = (
            (source.report.disclosure.receipt, candidate.actual_date)
            for source in selection.sources
            for candidate in source.candidates
        )
    return choose_filing(selection.request.run, archives, metadata, dates)


def _selected_financial_api(
    selected: StoredCashReport,
    meta: NativeReportMetadata,
    report: CashReportResult,
    validity: dict[str, object],
    config: FinancialApiConfig,
) -> tuple[FinancialCashResult, dict[str, object]]:
    api_code = api_report_code(meta)
    result = query_cash_financial_api(
        selected.disclosure,
        report.query,
        report.basis,
        report.minimum_krw,
        config.business_year,
        selected.archive,
        report.checked_at,
        fetch=config.fetch,
        report_code=api_code,
    )
    if result.fallback_reason == "api_report_identity_mismatch":
        # A different API version cannot certify the captured latest source.
        mismatch = "financial_api_selected_source_mismatch"
        result = replace(
            result,
            review_reason=mismatch,
            report=replace(result.report, value=None, failure=mismatch),
        )
        validity = {**validity, "financial_api_binding": "unverified"}
    bound = replace(result.report, request_run=report.request_run)
    return replace(result, report=bound), validity


def query_latest_cash(
    run: QueryRun,
    corp_code: str,
    basis: CashBasis,
    minimum_krw: Decimal,
    history: CashFilingHistory,
    reports: tuple[StoredCashReport, ...],
    bodies: tuple[BodyObservation, ...],
    pairs: tuple[CorrectionPair, ...] = (),
    *,
    financial_api: FinancialRoute = None,
    latest_period_only: bool = False,
    recorded_cell_review: RecordedSubagents | None = None,
    xbrl: XbrlSource | None = None,
) -> LatestCashResult:
    request = _latest_request(
        run, corp_code, basis, minimum_krw, latest_period_only, recorded_cell_review, financial_api
    )
    reviewer = replay_cell_review(recorded_cell_review) if recorded_cell_review else None
    result = _select_cash(
        _SourceSelection(request, basis, minimum_krw),
        history,
        reports,
        bodies,
        pairs,
        financial_api,
        latest_period_only,
        reviewer,
    )
    return apply_xbrl(result, xbrl) if xbrl else result


def _select_cash(
    selection: _SourceSelection,
    history: CashFilingHistory,
    reports: tuple[StoredCashReport, ...],
    bodies: tuple[BodyObservation, ...],
    pairs: tuple[CorrectionPair, ...],
    financial_api: FinancialRoute,
    latest_period_only: bool,
    reviewer: CellExecutor | None,
) -> LatestCashResult:
    request = selection.request
    report = None
    selected_metadata = None
    validity = None
    correction_lookup = None
    api_result = None
    config = financial_api if isinstance(financial_api, FinancialApiConfig) else None
    reason = None
    try:
        archives = _listed_archives(request, history, reports, latest_period_only)
        metadata = {receipt: _metadata(source) for receipt, source in archives.items()}
        target = _filing_target(selection, archives, metadata, latest_period_only)
        receipt = target.receipt
        checked = _validity(
            request, receipt, target.actual_date, archives, metadata, bodies, pairs, history=history
        )
        if isinstance(checked, CorrectionLookup):
            correction_lookup = checked
            raise ValueError("correction_pair_evidence_required")
        validity = checked
        selected_metadata = metadata[receipt]
        if latest_period_only:
            selection.collect(archives, metadata, reviewer)
        chosen = selection.candidate_for(target)
        selected, meta = archives[receipt], metadata[receipt]
        result = selection.reviewed or selection.inspect(selected, meta, chosen.actual_date)
        if result.failure == STATEMENT_CONFLICT:
            reason = STATEMENT_CONFLICT
        elif not isinstance(result.value, CashValue) or result.failure:
            raise ValueError("selected_source_unavailable")
        report = replace(result, request_run=request.run)
    except (ValueError, CollectionError) as error:
        reason = str(error)
        chosen = None
    else:
        # Operational API errors must stop the run.
        if isinstance(financial_api, FinancialRouting):
            config = financial_api.select(report, meta)
        if config is not None and reason is None:
            api_result, validity = _selected_financial_api(selected, meta, report, validity, config)
            report = api_result.report
            reason = report.failure if report.status == "needs_review" else None
    return LatestCashResult(
        request,
        history,
        reports,
        selection.minimum_krw,
        tuple(selection.sources),
        report,
        reason,
        validity,
        financial_api=api_result,
        financial_api_requested=config is not None,
        latest_period_only=latest_period_only,
        correction_lookup=correction_lookup,
        failed_cell_review=(
            selection.reviewed.cell_review_audit if selection.reviewed and report is None else None
        ),
        selected_candidate=chosen,
        selected_metadata=selected_metadata,
    )


def latest_cell_task(
    result: LatestCashResult, basis: CashBasis, bodies: tuple[BodyObservation, ...]
) -> CellTask | None:
    """Recheck the pinned source before sharing a table. Never change the original outcome."""
    if (
        not result.latest_period_only
        or result.request.run.request.mode != "latest"
        or result.financial_api_requested
        or result.report is not None
        or result.failed_cell_review is not None
        or result.request.key.basis != basis
        or len(result.inputs) != 1
        or len(result.sources) != 1
        or result.table_issue not in (None, CashTableIssue.COLUMN)
    ):
        return None
    source = result.inputs[0]
    if result.sources[0].report != source or not result.sources[0].failure:
        return None
    request = result.request
    try:
        archives = _listed_archives(request, result.history, result.inputs, True)
        receipt = source.disclosure.receipt
        meta = _metadata(source)
        if not request.run.earliest_date <= meta.period_end <= request.run.anchor_date:
            return None
        # A single filing must pass the same body and correction checks as final selection.
        _validity(
            request,
            receipt,
            meta.period_end,
            archives,
            {receipt: meta},
            bodies,
            (),
            history=result.history,
        )
        inspection = _SourceSelection(request, basis, result.minimum_krw)
        report = inspection.inspect(source, meta, meta.period_end)
        return pending_cell_task(report.value, report.basis, report.section) or pending_own_task(
            report, source.archive
        )
    except (ValueError, CollectionError):
        # The survey retains the original hold even when a review cannot be prepared.
        return None


def review_xbrl(
    result: LatestCashResult, basis: CashBasis, bodies: tuple[BodyObservation, ...]
) -> tuple[str, str] | None:
    """Capture XBRL with a held source so that a later agent review can be cross-checked."""
    meta = result.selected_metadata
    if meta is None or not result.validity:
        return None
    task = latest_cell_task(result, basis, bodies)
    # A tagged table already carries its own account, period and closing-balance checks.
    if task is None or task.task.contract_id != OWN_CELL_CONTRACT:
        return None
    return str(result.validity["receipt"]), api_report_code(meta)


def review_latest_cells(
    previous: LatestCashResult,
    basis: CashBasis,
    bodies: tuple[BodyObservation, ...],
    reviewer: CellExecutor,
) -> LatestCashResult | None:
    """The same eligibility check applies to a single firm and to survey batches."""
    task = latest_cell_task(previous, basis, bodies)
    if task is None:
        return None
    pin = task.fingerprint

    def checked(current: CellTask, role: AgentRole) -> AgentRun:
        if current.fingerprint != pin:
            raise AgentExecutionError("output_invalid")
        return reviewer(current, role)

    return _select_cash(
        _SourceSelection(previous.request, basis, previous.minimum_krw),
        previous.history,
        previous.inputs,
        bodies,
        (),
        financial_api=None,
        latest_period_only=True,
        reviewer=checked,
    )
