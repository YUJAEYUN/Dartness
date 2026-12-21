"""Apply the existing cash query to every provided universe member without hiding omissions."""

import re
from collections import Counter
from collections.abc import Iterator, Mapping
from dataclasses import dataclass, replace
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from typing import Literal

from dartness.cash.contract import (
    CashBasis,
    CashScope,
    CashValue,
    bases_for_scope,
    validate_cash_minimum,
)
from dartness.cash.evidence import STATEMENT_CONFLICT, CellAudit
from dartness.cash.extraction.candidates import StoredCashReport
from dartness.cash.verification.cell_review import CellExecutor, CellTask
from dartness.cash.verification.viewer_result import attach_verified_viewer
from dartness.cash.workflows.crosscheck import XbrlSource, apply_xbrl
from dartness.cash.workflows.financial_routing import FinancialRoute
from dartness.cash.workflows.latest import (
    BodyObservation,
    CashFilingHistory,
    CorrectionPair,
    LatestCashResult,
    latest_cell_task,
    query_latest_cash,
    review_latest_cells,
)
from dartness.companies.universe import ListedCompany, UniverseSnapshot
from dartness.disclosures.responses import ProviderStopped
from dartness.query.contract import SEOUL, QueryRun
from dartness.subagent_handoff import RecordedSubagents


@dataclass(frozen=True)
class CashSurveySources:
    basis: CashBasis
    history: CashFilingHistory
    reports: tuple[StoredCashReport, ...]
    bodies: tuple[BodyObservation, ...]
    pairs: tuple[CorrectionPair, ...] = ()
    table_section: bytes | None = None
    latest_period_only: bool = False
    xbrl: XbrlSource | None = None


@dataclass(frozen=True)
class CashSourceFailure:
    reason: str

    def __post_init__(self) -> None:
        if not isinstance(self.reason, str) or not self.reason.strip():
            raise ValueError("source_failure_reason_required")


@dataclass(frozen=True)
class CashSurveyEntry:
    company: ListedCompany
    result: LatestCashResult | None = None
    failure: str | None = None
    skipped: (
        Literal["source_bundle_missing", "company_limit_reached", "provider_stopped"] | None
    ) = None
    execution_audit: CellAudit | None = None

    def __post_init__(self) -> None:
        if self.execution_audit is not None and self.execution_audit.reason != self.failure:
            raise ValueError("cell_execution_failure_mismatch")
        if self.failure is not None and not self.failure.strip():
            raise ValueError("company_failure_reason_required")
        if self.skipped not in (
            None,
            "source_bundle_missing",
            "company_limit_reached",
            "provider_stopped",
        ):
            raise ValueError("supported_company_skip_required")
        if sum(value is not None for value in (self.result, self.failure, self.skipped)) != 1:
            raise ValueError("exactly_one_company_outcome_required")
        if self.result is not None and self.result.request.key.corp_code != self.company.corp_code:
            raise ValueError("survey_result_company_mismatch")

    @property
    def status(self) -> str:
        if self.result is not None:
            return self.result.status
        return "not_processed" if self.skipped else "needs_review"

    @property
    def reason(self) -> str | None:
        return self.skipped or self.failure or (self.result.reason if self.result else None)

    def to_dict(self) -> dict[str, object]:
        row: dict[str, object] = {
            "corp_code": self.company.corp_code,
            "current_name": self.company.name,
            "market": self.company.market,
            "stock_code": self.company.stock_code,
            "registry_stock_codes": list(self.company.registry_stock_codes),
            "registry_modified_dates": [
                d.isoformat() for d in self.company.registry_modified_dates
            ],
            "status": self.status,
            "reason": self.reason,
            "query_result": self.result.to_dict() if self.result else None,
        }
        if self.result is not None and self.result.table_issue is not None:
            row["review_reason"] = self.result.table_issue.value
        if self.execution_audit is not None:
            row["cell_review_audit"] = self.execution_audit.to_dict()
        return row


def validate_survey_universe(run: QueryRun, universe: UniverseSnapshot) -> None:
    if not isinstance(run, QueryRun) or not isinstance(universe, UniverseSnapshot):
        raise ValueError("typed_universe_and_run_required")
    if universe.execution_date != run.execution_date:
        raise ValueError("survey_universe_date_mismatch")
    times = (universe.observed_from, universe.observed_until)
    if any(
        not isinstance(t, datetime)
        or t.utcoffset() is None
        or t.astimezone(SEOUL).date() != run.execution_date
        for t in times
    ):
        raise ValueError("survey_universe_observation_date_mismatch")
    if not universe.observed_from <= universe.observed_until <= run.executed_at:
        raise ValueError("survey_universe_observation_order")
    if (
        universe.registry_source != "https://opendart.fss.or.kr/api/corpCode.xml"
        or universe.profile_source != "https://opendart.fss.or.kr/api/company.json"
    ):
        raise ValueError("official_universe_source_required")
    _validate_roster(universe)


def _validate_roster(universe: UniverseSnapshot) -> None:
    companies = universe.companies
    codes = [c.corp_code for c in companies]
    stocks = [c.stock_code for c in companies]
    excluded = universe.excluded_other_corps
    if (
        not companies
        or len(set(codes)) != len(codes)
        or len(set(stocks)) != len(stocks)
        or len(set(excluded)) != len(excluded)
        or set(codes) & set(excluded)
    ):
        raise ValueError("invalid_survey_universe_identity")
    if {c.market for c in companies} != {"Y", "K", "N"}:
        raise ValueError("survey_universe_market_coverage")
    for c in companies:
        if (
            not re.fullmatch(r"[0-9]{8}", c.corp_code)
            or not c.name.strip()
            or not re.fullmatch(r"[0-9A-Z]{6}", c.stock_code)
            or c.stock_code not in c.registry_stock_codes
            or not c.registry_modified_dates
            or any(d > universe.execution_date for d in c.registry_modified_dates)
        ):
            raise ValueError("invalid_survey_company")
    profiles = dict(universe.profile_sha256)
    if (
        len(profiles) != len(universe.profile_sha256)
        or set(profiles) != set(codes) | set(excluded)
        or any(not re.fullmatch(r"[0-9]{8}", code) for code in profiles)
        or any(not re.fullmatch(r"[0-9a-f]{64}", digest) for digest in profiles.values())
        or not re.fullmatch(r"[0-9a-f]{64}", universe.registry_sha256)
        or type(universe.requests) is not int
        or universe.requests != 1 + len(profiles)
    ):
        raise ValueError("invalid_survey_universe_provenance")


def _validate_survey_request(
    run: QueryRun, scope: CashScope, minimum_krw: Decimal, max_companies: int
) -> None:
    if (
        not isinstance(run, QueryRun)
        or run.request.query_type != "cash"
        or scope not in ("standalone", "consolidated")
    ):
        raise ValueError("cash_survey_request_required")
    validate_cash_minimum(minimum_krw)
    if type(max_companies) is not int or max_companies < 1:
        raise ValueError("positive_company_limit_required")


@dataclass(frozen=True)
class CashSurveyResult:
    run: QueryRun
    universe: UniverseSnapshot
    scope: CashScope
    minimum_krw: Decimal
    max_companies: int
    entries: tuple[CashSurveyEntry, ...]

    def __post_init__(self) -> None:
        validate_survey_universe(self.run, self.universe)
        _validate_survey_request(self.run, self.scope, self.minimum_krw, self.max_companies)
        if sum(e.status != "not_processed" for e in self.entries) > self.max_companies:
            raise ValueError("survey_company_limit_exceeded")
        if {e.company for e in self.entries} != set(self.universe.companies) or len(
            self.entries
        ) != len(self.universe.companies):
            raise ValueError("survey_must_preserve_all_targets_once")
        for entry in self.entries:
            if entry.result is not None and (
                entry.result.request.run != self.run
                or entry.result.minimum_krw != self.minimum_krw
                or entry.result.request.key.basis not in bases_for_scope(self.scope)
            ):
                raise ValueError("survey_result_request_mismatch")

    @property
    def counts(self) -> dict[str, int]:
        counter = Counter(entry.status for entry in self.entries)
        return {
            status: counter[status]
            for status in ("document_match", "document_non_match", "needs_review", "not_processed")
        }

    @property
    def all_targets_processed(self) -> bool:
        return self.counts["not_processed"] == 0

    @property
    def all_values_verified(self) -> bool:
        return self.all_targets_processed and self.counts["needs_review"] == 0

    def review_rows(self) -> tuple[tuple[str, str, str], ...] | None:
        """Preserve the distinction between an omitted review and an empty review."""
        if not self.run.request.include_review:
            return None
        return tuple(
            cash_review_row(entry.company.name, entry.status, entry.reason)
            for entry in self.entries
            if entry.status in ("not_processed", "needs_review")
        )

    def to_dict(self) -> dict[str, object]:
        return {
            "run_scope": "provided_universe_and_captured_reports",
            "query_type": "cash",
            "universe_origin": "provided_opendart_snapshot_metadata",
            "executed_at": self.run.executed_at.isoformat(),
            "mode": self.run.request.mode,
            "requested_as_of": self.run.anchor_date.isoformat(),
            "max_age_months": self.run.request.max_age_months,
            "include_review_requested": self.run.request.include_review,
            "scope": self.scope,
            "minimum_krw": str(self.minimum_krw),
            "max_companies": self.max_companies,
            "target_count": len(self.entries),
            "counts": self.counts,
            "all_targets_processed": self.all_targets_processed,
            "all_values_verified": self.all_values_verified,
            "universe": {
                "execution_date": self.universe.execution_date.isoformat(),
                "observed_from": self.universe.observed_from.isoformat(),
                "observed_until": self.universe.observed_until.isoformat(),
                "registry_sha256": self.universe.registry_sha256,
                "registry_source": self.universe.registry_source,
                "profile_source": self.universe.profile_source,
                "requests": self.universe.requests,
                "profile_sha256": list(self.universe.profile_sha256),
                "excluded_other_corps": list(self.universe.excluded_other_corps),
            },
            "companies": [entry.to_dict() for entry in self.entries],
        }


def attach_cash_table(
    result: LatestCashResult, bodies: tuple[BodyObservation, ...], payload: bytes | None
) -> LatestCashResult:
    report = result.report
    if report is None or report.failure == STATEMENT_CONFLICT:
        return result
    failure: str | None = (
        "table_section_not_supplied"
        if isinstance(report.value, CashValue)
        else "cash_value_not_confirmed"
    )
    if payload is not None and isinstance(report.value, CashValue):
        try:
            if not isinstance(payload, bytes):
                raise ValueError("table_section_bytes_required")
            mains = tuple(b.payload for b in bodies if b.receipt == report.disclosure.receipt)
            if len(mains) != 1:
                raise ValueError("selected_table_body_required")
            report, api = attach_verified_viewer(
                report,
                result.financial_api,
                mains[0],
                lambda url: payload,
                result.request.run.executed_at,
            )
            result = replace(result, financial_api=api)
            failure = report.viewer_link_failure
        except ValueError as error:
            failure = str(error)
    report = replace(report, viewer_link_failure=failure)
    return result.with_report(report)


def _query_company(
    company: ListedCompany,
    source: CashSurveySources | CashSourceFailure,
    run: QueryRun,
    allowed: tuple[CashBasis, ...],
    minimum_krw: Decimal,
    financial_api: FinancialRoute,
    reviews: Mapping[str, RecordedSubagents],
) -> CashSurveyEntry:
    if isinstance(source, CashSourceFailure):
        return CashSurveyEntry(company, failure=source.reason)
    if not isinstance(source, CashSurveySources):
        raise ValueError("typed_survey_sources_required")
    if source.basis not in allowed:
        return CashSurveyEntry(company, failure="basis_scope_mismatch")
    try:
        result = query_latest_cash(
            run,
            company.corp_code,
            source.basis,
            minimum_krw,
            source.history,
            source.reports,
            source.bodies,
            source.pairs,
            financial_api=financial_api,
            latest_period_only=source.latest_period_only,
            xbrl=source.xbrl,
            recorded_cell_review=(
                reviews.get(company.corp_code) if source.latest_period_only else None
            ),
        )
        return CashSurveyEntry(
            company,
            result=attach_cash_table(result, source.bodies, source.table_section),
        )
    except ProviderStopped:
        return CashSurveyEntry(company, skipped="provider_stopped")


def query_cash_survey(
    run: QueryRun,
    universe: UniverseSnapshot,
    scope: CashScope,
    minimum_krw: Decimal,
    sources: Mapping[str, CashSurveySources | CashSourceFailure],
    *,
    max_companies: int,
    financial_api: FinancialRoute = None,
    recorded_cell_reviews: Mapping[str, RecordedSubagents] | None = None,
) -> CashSurveyResult:
    _validate_survey_request(run, scope, minimum_krw, max_companies)
    validate_survey_universe(run, universe)
    if set(sources) - {company.corp_code for company in universe.companies}:
        raise ValueError("unexpected_company_sources")
    reviews = recorded_cell_reviews or {}
    if set(reviews) - set(sources):
        raise ValueError("recorded_cell_review_source_required")
    if reviews and financial_api is not None:
        raise ValueError("recorded_cell_review_offline_only")
    allowed = bases_for_scope(scope)
    entries, attempted = [], 0
    stopped = False
    for company in sorted(universe.companies, key=lambda c: c.corp_code):
        source = sources.get(company.corp_code)
        if stopped:
            entry = CashSurveyEntry(company, skipped="provider_stopped")
        elif source is None:
            entry = CashSurveyEntry(company, skipped="source_bundle_missing")
        elif attempted >= max_companies:
            entry = CashSurveyEntry(company, skipped="company_limit_reached")
        else:
            attempted += 1
            entry = _query_company(
                company, source, run, allowed, minimum_krw, financial_api, reviews
            )
            stopped = entry.skipped == "provider_stopped"
        entries.append(entry)
    return CashSurveyResult(run, universe, scope, minimum_krw, max_companies, tuple(entries))


_REVIEW_MESSAGES = {
    STATEMENT_CONFLICT: "재무상태표와 현금흐름표의 기말 현금및현금성자산 금액이 다릅니다.",
    "document_viewer_amount_mismatch": "공시 원문과 DART 화면의 현금 금액이 다릅니다.",
    "api_viewer_amount_mismatch": "재무 API와 DART 화면의 현금 금액이 다릅니다.",
    "source_bundle_missing": "조회할 공시 자료가 준비되지 않았습니다.",
    "provider_stopped": "DART 응답 오류로 조회를 중단했습니다. 아직 처리하지 않았습니다.",
    "company_limit_reached": "이번 실행의 처리 한도에 도달했습니다.",
    "basis_scope_mismatch": "요청한 재무 범위와 준비된 자료의 범위가 다릅니다.",
    "xbrl_cash_fact_conflict": "공시 원문과 XBRL의 기말 현금 금액 또는 통화가 다릅니다.",
    "xbrl_no_corresponding_krw_fact": "XBRL에 같은 기준의 원화 기말 잔액이 없습니다.",
    "xbrl_duplicate_cash_facts": "XBRL에 같은 기준의 기말 잔액이 여러 번 나옵니다.",
    "xbrl_native_pair_unverified": "XBRL이 없고 원문의 두 표에서 기말 잔액을 대조할 수 없습니다.",
    "xbrl_native_pair_unit_conflict": "원문에 있는 두 표의 금액 단위가 다릅니다.",
    "archive_hash_mismatch": "저장된 원문 파일이 수집 기록과 다릅니다.",
    "missing_file": "DART에서 공시 원문 파일을 찾지 못했습니다.",
    "no_data": "DART에서 요청한 자료를 찾지 못했습니다.",
    "no_periodic_sources_in_captured_history": "조회 기간에 정기보고서를 찾지 못했습니다.",
}


def _held_sources(
    survey: CashSurveyResult,
    sources: Mapping[str, CashSurveySources | CashSourceFailure],
) -> Iterator[tuple[ListedCompany, LatestCashResult, CashSurveySources]]:
    # Freeze the mapping before a parent callback can change a later company's input.
    pinned = dict(sources)
    for entry in survey.entries:
        source = pinned.get(entry.company.corp_code)
        result = entry.result
        if (
            result is not None
            and entry.status == "needs_review"
            and isinstance(source, CashSurveySources)
            and source.latest_period_only
            and source.history == result.history
            and source.reports == result.inputs
        ):
            yield entry.company, result, source


def survey_cell_tasks(
    survey: CashSurveyResult,
    sources: Mapping[str, CashSurveySources | CashSourceFailure],
) -> dict[str, CellTask]:
    """Prepare inputs for the parent runtime without calling an agent or writing files."""
    return {
        company.corp_code: task
        for company, result, source in _held_sources(survey, sources)
        if (task := latest_cell_task(result, source.basis, source.bodies)) is not None
    }


def review_survey_cells(
    survey: CashSurveyResult,
    sources: Mapping[str, CashSurveySources | CashSourceFailure],
    review: CellExecutor,
) -> tuple[CashSurveyEntry, ...]:
    """Only return rechecks, keeping the original roster, holds and totals intact."""
    checks: list[CashSurveyEntry] = []
    for company, previous, source in _held_sources(survey, sources):
        reviewed = review_latest_cells(previous, source.basis, source.bodies, review)
        if reviewed is None:
            continue
        audit = reviewed.failed_cell_review
        if audit is not None and audit.reason.startswith("cell_execution_"):
            checks.append(CashSurveyEntry(company, failure=audit.reason, execution_audit=audit))
        else:
            if source.xbrl is not None:
                reviewed = apply_xbrl(reviewed, source.xbrl)
            result = attach_cash_table(reviewed, source.bodies, source.table_section)
            checks.append(CashSurveyEntry(company, result=result))
    return tuple(checks)


def cash_review_row(name: str, status: str, reason: str | None) -> tuple[str, str, str]:
    if status not in ("not_processed", "needs_review"):
        raise ValueError("cash_review_outcome_required")
    default = (
        "XBRL 자료 또는 이를 대신할 원문 두 표를 확인할 수 없습니다."
        if (reason or "").startswith("xbrl_")
        else "공시 원문의 금액·날짜·단위·정정 근거를 확인해야 합니다."
    )
    message = _REVIEW_MESSAGES.get(reason or "", default)
    return name, "미처리" if status == "not_processed" else "확인 필요", message


def write_cash_survey_workbook(result: CashSurveyResult, output: Path) -> None:
    """Keep the original export entry point without loading Excel for queries."""
    from dartness.cash.workbook import write_cash_survey_workbook as export

    export(result, output)
