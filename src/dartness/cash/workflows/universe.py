"""Connect the complete current universe to a bounded cash-source pilot; no implicit live run."""

import re
import threading
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import UTC, date, datetime
from decimal import Decimal

from dartness.cash.checkpoint import CashCheckpoint
from dartness.cash.contract import (
    CashBasis,
    CashScope,
    CashValue,
    FinancialApiConfig,
    bases_for_scope,
    validate_business_year,
    validate_cash_minimum,
)
from dartness.cash.extraction.candidates import StoredCashReport
from dartness.cash.verification.viewer import cash_statement_viewer_url
from dartness.cash.workflows.crosscheck import XbrlSource, apply_xbrl, expected_xbrl
from dartness.cash.workflows.financial_routing import (
    FinancialFiling,
    FinancialRoute,
    FinancialRouting,
    validate_filings,
)
from dartness.cash.workflows.latest import (
    BodyObservation,
    CashFilingHistory,
    CorrectionPair,
    LatestCashResult,
    _periodic_rows,
    latest_period_rows,
    periodic_candidates,
    query_latest_cash,
    review_xbrl,
)
from dartness.cash.workflows.survey import (
    CashSourceFailure,
    CashSurveyResult,
    CashSurveySources,
    query_cash_survey,
    validate_survey_universe,
)
from dartness.companies.universe import Clock, ListedCompany, UniverseSnapshot, collect_universe
from dartness.disclosures.bundle import load_captured_history
from dartness.disclosures.collection import collect_history
from dartness.disclosures.listing import ListRequest, month_windows
from dartness.disclosures.market_history import MarketFilingHistory, collect_market_history
from dartness.disclosures.receipts import collect_receipts
from dartness.disclosures.responses import CollectionError, ProviderStopped, check_provider_error
from dartness.disclosures.types import Disclosure, FetchSource, fetch_with_reservation
from dartness.query.contract import QueryRun, SnapshotRequest

# 013/014 are completed observations for this run. Transport and budget errors are retryable.
_ABSENT_SOURCE = frozenset({"no_data", "missing_file"})


def _now() -> datetime:
    return datetime.now(UTC)


@dataclass(frozen=True)
class UniverseCashPlan:
    request: SnapshotRequest
    scope: CashScope
    minimum_krw: Decimal
    history_start: date
    max_api_requests: int | None
    max_web_requests: int | None
    max_companies: int
    max_reports_per_company: int
    basis_by_corp: tuple[tuple[str, CashBasis], ...] = ()
    target_codes: tuple[str, ...] = ()
    profile_workers: int = 1
    financial_api_business_year: str | None = None
    shared_listing: bool = False
    financial_api_filings: tuple[FinancialFiling, ...] = ()

    @property
    def recheck_xbrl(self) -> bool:
        return (
            self.request.mode == "latest"
            and self.scope == "standalone"
            and self.max_api_requests is None
            and self.max_web_requests is None
        )

    def __post_init__(self) -> None:
        if type(self.shared_listing) is not bool or (
            self.shared_listing and self.request.mode != "latest"
        ):
            raise ValueError("shared_listing_requires_latest")
        self._validate_financial_route()
        if type(self.profile_workers) is not int or self.profile_workers not in (1, 2, 4):
            raise ValueError("invalid_profile_workers")
        if self.request.query_type != "cash" or self.scope not in ("standalone", "consolidated"):
            raise ValueError("cash_plan_required")
        amount_and_date_error = "exact_cash_amount_and_history_start_required"
        validate_cash_minimum(self.minimum_krw, error=amount_and_date_error)
        if type(self.history_start) is not date:
            raise ValueError(amount_and_date_error)
        for value in (self.max_api_requests, self.max_web_requests):
            if value is not None and (type(value) is not int or value < 1):
                raise ValueError("invalid_universe_cash_budget")
        for value, upper in (
            (self.max_companies, 10),
            (self.max_reports_per_company, 8),
        ):
            if type(value) is not int or not 1 <= value <= upper:
                raise ValueError("invalid_universe_cash_budget")
        if (
            len(set(self.target_codes)) != len(self.target_codes)
            or any(not re.fullmatch(r"[0-9]{8}", code) for code in self.target_codes)
            or len(self.target_codes) > self.max_companies
        ):
            raise ValueError("invalid_explicit_targets")
        bases = dict(self.basis_by_corp)
        if len(bases) != len(self.basis_by_corp) or any(
            not re.fullmatch(r"[0-9]{8}", code)
            or basis not in ("separate", "individual", "standalone", "consolidated")
            for code, basis in self.basis_by_corp
        ):
            raise ValueError("invalid_confirmed_bases")

    def _validate_financial_route(self) -> None:
        if self.financial_api_business_year is not None:
            validate_business_year(self.financial_api_business_year)
        validate_filings(self.financial_api_filings)
        if self.financial_api_filings and (
            self.financial_api_business_year is not None
            or self.scope != "standalone"
            or self.request.mode != "latest"
        ):
            raise ValueError("filings_require_latest_standalone_without_shared_year")


@dataclass
class _Budget:
    fetch: FetchSource
    web: Callable[[str], bytes]
    api_limit: int | None
    web_limit: int | None
    api_calls: int = 0
    web_calls: int = 0
    lock: threading.Lock = field(default_factory=threading.Lock, repr=False)
    checkpoint: CashCheckpoint | None = None
    stop_reason: str | None = None

    def remaining_api(self) -> int | None:
        if self.api_limit is None:
            return None
        remaining = self.api_limit - self.api_calls
        if remaining < 1:
            raise CollectionError("universe_cash_api_budget")
        return remaining

    def _reserve_api(self) -> None:
        with self.lock:
            if self.stop_reason is not None:
                raise ProviderStopped(self.stop_reason)
            if self.api_limit is not None and self.api_calls >= self.api_limit:
                raise CollectionError("universe_cash_api_budget")
            if self.checkpoint is not None:
                self.checkpoint.reserve("api")
            self.api_calls += 1

    def api(self, endpoint: str, params: dict[str, str]) -> bytes:
        if self.checkpoint is not None:
            saved = self.checkpoint.cached_financial(endpoint, params)
            if saved is not None:
                return saved
        try:
            payload = fetch_with_reservation(self.fetch, endpoint, params, self._reserve_api)
            check_provider_error(endpoint, payload)
        except CollectionError as error:
            if str(error) in _ABSENT_SOURCE or str(error) == "universe_cash_api_budget":
                raise
            raise self._provider_stop(str(error)) from error
        if self.checkpoint is not None:
            self.checkpoint.save_financial(endpoint, params, payload)
        return payload

    def _provider_stop(self, reason: str) -> ProviderStopped:
        with self.lock:
            if self.stop_reason is None:
                self.stop_reason = reason
                if self.checkpoint is not None:
                    self.checkpoint.record_stop(reason)
        return ProviderStopped(self.stop_reason)

    def page(self, url: str) -> bytes:
        if self.stop_reason is not None:
            raise ProviderStopped(self.stop_reason)
        if self.web_limit is not None and self.web_calls >= self.web_limit:
            if self.checkpoint is not None:
                raise CollectionError("universe_cash_web_budget")
            raise ValueError("universe_cash_web_budget")
        if self.checkpoint is not None:
            self.checkpoint.reserve("web")
        self.web_calls += 1
        try:
            return self.web(url)
        except CollectionError as error:
            raise self._provider_stop(str(error)) from error
        except ValueError as error:
            if str(error) in ("viewer_transport_error", "viewer_rate_limit"):
                raise self._provider_stop(str(error)) from error
            if self.checkpoint is not None:
                raise CollectionError(str(error)) from error
            raise


@dataclass(frozen=True)
class UniverseCashResult:
    survey: CashSurveyResult
    selected_codes: tuple[str, ...]
    api_requests: int
    web_requests: int
    collected_sources: tuple[tuple[str, CashSurveySources], ...] = field(repr=False)
    table_failures: tuple[tuple[str, str], ...] = ()
    stop_reason: str | None = None
    market_history: MarketFilingHistory | None = field(default=None, repr=False)

    def to_dict(self) -> dict[str, object]:
        return {
            **({"stop_reason": self.stop_reason} if self.stop_reason else {}),
            **({"shared_listing": self.market_history.to_dict()} if self.market_history else {}),
            "run_scope": "current_opendart_universe_with_bounded_source_collection",
            "selected_codes": list(self.selected_codes),
            "api_requests": self.api_requests,
            "web_requests": self.web_requests,
            "table_failures": dict(self.table_failures),
            "survey": self.survey.to_dict(),
        }


def _download_reports(rows: tuple[Disclosure, ...], budget: _Budget) -> list[StoredCashReport]:
    reports: list[StoredCashReport] = []
    for offset in range(0, len(rows), 2):
        chunk = rows[offset : offset + 2]
        _, archives = collect_receipts(budget.api, [r.receipt for r in chunk])
        reports.extend(StoredCashReport(r, archives[f"{r.receipt}/document.zip"]) for r in chunk)
    return reports


def _collect_sources(
    company: ListedCompany,
    basis: CashBasis,
    plan: UniverseCashPlan,
    budget: _Budget,
    clock: Clock,
    execution_date: date,
    market_history: MarketFilingHistory | None,
    *,
    full_company_history: bool,
) -> tuple[CashSurveySources, str | None]:
    initial = QueryRun(plan.request, clock())
    if initial.execution_date != execution_date:
        raise ValueError("universe_cash_execution_day_changed")
    if plan.history_start > initial.execution_date:
        raise ValueError("history_start_after_execution")
    history: CashFilingHistory
    if market_history is not None:
        history = market_history.for_company(company.corp_code)
        rows = history.replay(clock()).items
    else:
        manifest, files = collect_history(
            budget.api,
            ListRequest(
                plan.history_start,
                initial.execution_date,
                company.corp_code,
                full_period=full_company_history,
            ),
            max_requests=budget.remaining_api(),
            clock=clock,
        )
        history, rows = load_captured_history(manifest, files, clock())
    latest_period_only = plan.request.mode == "latest"
    periodic = (
        latest_period_rows(rows, basis=basis) if latest_period_only else periodic_candidates(rows)
    )
    if not periodic:
        raise ValueError("no_periodic_sources_in_captured_history")
    if len(periodic) > plan.max_reports_per_company:
        raise ValueError("company_report_budget_exceeded")
    reports = _download_reports(periodic, budget)
    bodies = tuple(BodyObservation(r.receipt, budget.page(r.source_url), clock()) for r in periodic)
    provisional = QueryRun(plan.request, clock())
    choice = query_latest_cash(
        provisional,
        company.corp_code,
        basis,
        plan.minimum_krw,
        history,
        tuple(reports),
        bodies,
        latest_period_only=latest_period_only,
    )
    if latest_period_only and choice.reason == "latest_period_current_column_required":
        all_periodic = _periodic_rows(rows)
        if len(all_periodic) > plan.max_reports_per_company:
            raise ValueError("company_report_budget_exceeded")
        known = {r.disclosure.receipt for r in reports}
        missing = tuple(r for r in all_periodic if r.receipt not in known)
        reports.extend(_download_reports(missing, budget))
        bodies += tuple(
            BodyObservation(r.receipt, budget.page(r.source_url), clock()) for r in missing
        )
        latest_period_only = False
        choice = query_latest_cash(
            QueryRun(plan.request, clock()),
            company.corp_code,
            basis,
            plan.minimum_krw,
            history,
            tuple(reports),
            bodies,
        )
    pairs: tuple[CorrectionPair, ...] = ()
    if (lookup := choice.correction_lookup) is not None:
        errata = budget.page(lookup.errata_url)
        pairs = (lookup.with_errata(errata, clock()),)
        choice = query_latest_cash(
            QueryRun(plan.request, clock()),
            company.corp_code,
            basis,
            plan.minimum_krw,
            history,
            tuple(reports),
            bodies,
            pairs,
            latest_period_only=latest_period_only,
        )
    xbrl = None
    if full_company_history or plan.recheck_xbrl:
        choice, xbrl = _recheck_source(choice, basis, bodies, budget)
    table, failure = _viewer_table(choice, bodies, basis, budget)
    return CashSurveySources(
        basis,
        history,
        tuple(reports),
        bodies,
        pairs=pairs,
        table_section=table,
        xbrl=xbrl,
        latest_period_only=latest_period_only,
    ), failure


def _recheck_source(
    choice: LatestCashResult,
    basis: CashBasis,
    bodies: tuple[BodyObservation, ...],
    budget: _Budget,
) -> tuple[LatestCashResult, XbrlSource | None]:
    expected = expected_xbrl(choice) or review_xbrl(choice, basis, bodies)
    if expected is None:
        return choice, None
    receipt, code = expected
    payload = budget.api("fnlttXbrl.xml", {"rcept_no": receipt, "reprt_code": code})
    source = XbrlSource(receipt, code, payload)
    return apply_xbrl(choice, source), source


def _viewer_table(
    choice: LatestCashResult, bodies: tuple[BodyObservation, ...], basis: CashBasis, budget: _Budget
) -> tuple[bytes | None, str | None]:
    table = None
    failure = None
    if choice.report is not None:
        try:
            main = next(b.payload for b in bodies if b.receipt == choice.report.disclosure.receipt)
            value = choice.report.value
            table = budget.page(
                cash_statement_viewer_url(
                    main,
                    choice.report.disclosure.receipt,
                    choice.request.key.corp_code,
                    basis,
                    source_statement=value.source_statement
                    if isinstance(value, CashValue)
                    else "balance_sheet",
                )
            )
        except (ValueError, CollectionError) as error:
            failure = str(error)
    return table, failure


def _select_companies(
    universe: UniverseSnapshot, plan: UniverseCashPlan, checkpoint: CashCheckpoint | None
) -> tuple[tuple[str, ...], tuple[ListedCompany, ...]]:
    """Keep saved sources and spend this batch on the least-attempted remaining companies."""
    by_code = {company.corp_code: company for company in universe.companies}
    targets = set(plan.target_codes)
    if (targets | {code for code, _ in plan.basis_by_corp}) - by_code.keys():
        raise ValueError("target_or_basis_company_outside_current_universe")
    saved = set(checkpoint.sources) if checkpoint else set()
    attempts = checkpoint.attempts if checkpoint else {}
    eligible = (targets or by_code.keys()) - saved
    batch = sorted(eligible, key=lambda code: (attempts.get(code, 0), code))[: plan.max_companies]
    return tuple(sorted(saved.union(batch))), tuple(by_code[code] for code in batch)


def _start_run(
    plan: UniverseCashPlan,
    clock: Clock,
    checkpoint: CashCheckpoint | None,
    prepared_universe: UniverseSnapshot | None,
    *,
    full_company_history: bool,
) -> QueryRun:
    if plan.shared_listing and checkpoint is not None:
        raise ValueError("shared_listing_checkpoint_not_supported")
    if type(full_company_history) is not bool:
        raise ValueError("full_company_history_must_be_boolean")
    if (prepared_universe is not None or full_company_history) and (
        checkpoint is not None or plan.shared_listing
    ):
        raise ValueError("prepared_batch_requires_direct_company_listing")
    initial = QueryRun(plan.request, clock())
    if prepared_universe is not None:
        if not plan.target_codes:
            raise ValueError("prepared_universe_explicit_targets_required")
        validate_survey_universe(initial, prepared_universe)
    if plan.history_start > initial.execution_date:
        raise ValueError("history_start_after_execution")
    if (
        not full_company_history
        and plan.max_api_requests is not None
        and len(month_windows(plan.history_start, initial.execution_date)) > plan.max_api_requests
    ):
        raise ValueError("history_windows_exceed_total_api_budget")
    if checkpoint is not None:
        checkpoint.validate(plan, initial.executed_at)
    return initial


@dataclass(frozen=True)
class _CashCollection:
    plan: UniverseCashPlan
    initial: QueryRun
    clock: Clock
    budget: _Budget
    full_company_history: bool

    def load_universe(self, prepared: UniverseSnapshot | None) -> UniverseSnapshot:
        checkpoint = self.budget.checkpoint
        universe = checkpoint.universe if checkpoint else prepared
        if universe is not None:
            return universe
        universe = collect_universe(
            self.initial.executed_at,
            max_requests=self.plan.max_api_requests,
            fetch=self.budget.api,
            clock=self.clock,
            profile_workers=self.plan.profile_workers,
        )
        if checkpoint is not None:
            checkpoint.save_universe(universe)
        return universe

    def shared_history(
        self, selected: tuple[str, ...], bases: dict[str, CashBasis]
    ) -> MarketFilingHistory | None:
        if not self.plan.shared_listing:
            return None
        if self.plan.scope == "consolidated" and not any(
            bases.get(code) == "consolidated" for code in selected
        ):
            return None
        try:
            return collect_market_history(
                self.budget.api,
                ListRequest(self.plan.history_start, self.initial.execution_date),
                max_requests=self.budget.remaining_api(),
                clock=self.clock,
            )
        except ProviderStopped as error:
            self.budget.stop_reason = str(error)
            return None

    def _record_failure(self, code: str, error: ValueError | CollectionError) -> CashSourceFailure:
        """Report every failure, but leave retryable sources pending in the checkpoint."""
        failure = CashSourceFailure(str(error))
        checkpoint = self.budget.checkpoint
        if checkpoint is not None:
            checkpoint.validate(self.plan, self.clock())
            if isinstance(error, ValueError) or failure.reason in _ABSENT_SOURCE:
                checkpoint.save_source(code, failure)
        return failure

    def collect_pending(
        self,
        pending: tuple[ListedCompany, ...],
        bases: dict[str, CashBasis],
        market_history: MarketFilingHistory | None,
    ) -> tuple[dict[str, CashSurveySources | CashSourceFailure], list[tuple[str, str]]]:
        checkpoint = self.budget.checkpoint
        sources = dict(checkpoint.sources) if checkpoint else {}
        table_failures = list(checkpoint.table_failures.items()) if checkpoint else []
        allowed = bases_for_scope(self.plan.scope)
        for company in pending:
            if self.budget.stop_reason is not None:
                break
            code = company.corp_code
            if checkpoint is not None:
                checkpoint.begin_company(code)
            # A standalone request still requires checking BS_S and the company in the report.
            basis = bases.get(code, "standalone" if self.plan.scope == "standalone" else None)
            if basis is None or basis not in allowed:
                sources[code] = CashSourceFailure("basis_not_confirmed_for_requested_scope")
                if checkpoint is not None:
                    checkpoint.save_source(code, sources[code])
                continue
            try:
                source, table_failure = _collect_sources(
                    company,
                    basis,
                    self.plan,
                    self.budget,
                    self.clock,
                    self.initial.execution_date,
                    market_history,
                    full_company_history=self.full_company_history,
                )
            except ProviderStopped:
                break
            except (ValueError, CollectionError) as error:
                sources[code] = self._record_failure(code, error)
                continue
            sources[code] = source
            if table_failure:
                table_failures.append((code, table_failure))
            if checkpoint is not None:
                checkpoint.save_source(code, source, table_failure)
        return sources, table_failures

    def _check_financial_day(self) -> None:
        if QueryRun(self.plan.request, self.clock()).execution_date != self.initial.execution_date:
            raise CollectionError("financial_api_execution_day_changed")

    def _financial_fetch(self, endpoint: str, params: dict[str, str]) -> bytes:
        self._check_financial_day()
        payload = self.budget.api(endpoint, params)
        self._check_financial_day()
        return payload

    def _financial_route(self) -> FinancialRoute:
        year = self.plan.financial_api_business_year
        if year is not None:
            return FinancialApiConfig(year, self._financial_fetch)
        if self.plan.financial_api_filings:
            return FinancialRouting(self.plan.financial_api_filings, self._financial_fetch)
        return None

    def finalize_survey(
        self,
        universe: UniverseSnapshot,
        selected: tuple[str, ...],
        sources: dict[str, CashSurveySources | CashSourceFailure],
    ) -> CashSurveyResult:
        run = QueryRun(self.plan.request, self.clock())
        if run.execution_date != self.initial.execution_date:
            raise ValueError("universe_cash_execution_day_changed")
        route = self._financial_route()
        survey = query_cash_survey(
            run,
            universe,
            self.plan.scope,
            self.plan.minimum_krw,
            sources,
            max_companies=len(selected),
            financial_api=route,
        )
        if self.budget.stop_reason is not None:
            survey = replace(
                survey,
                entries=tuple(
                    replace(e, skipped="provider_stopped") if e.status == "not_processed" else e
                    for e in survey.entries
                ),
            )
        if route is not None or self.budget.checkpoint is not None:
            self._check_financial_day()
        # Companies outside this batch keep the limit reason even after a provider stop.
        return replace(
            survey,
            entries=tuple(
                replace(e, skipped="company_limit_reached")
                if e.company.corp_code not in selected
                else e
                for e in survey.entries
            ),
        )


def collect_universe_cash(
    plan: UniverseCashPlan,
    *,
    fetch: FetchSource,
    web: Callable[[str], bytes],
    clock: Clock = _now,
    checkpoint: CashCheckpoint | None = None,
    prepared_universe: UniverseSnapshot | None = None,
    full_company_history: bool = False,
) -> UniverseCashResult:
    """Caller explicitly supplies providers and budgets; constructing a plan performs no I/O."""
    plan = replace(plan)
    initial = _start_run(
        plan, clock, checkpoint, prepared_universe, full_company_history=full_company_history
    )
    budget = _Budget(
        fetch,
        web,
        plan.max_api_requests,
        plan.max_web_requests,
        api_calls=checkpoint.api_reserved if checkpoint else 0,
        web_calls=checkpoint.web_reserved if checkpoint else 0,
        checkpoint=checkpoint,
    )
    collection = _CashCollection(plan, initial, clock, budget, full_company_history)
    universe = collection.load_universe(prepared_universe)
    selected, pending = _select_companies(universe, plan, checkpoint)
    bases = dict(plan.basis_by_corp)
    market_history = collection.shared_history(selected, bases)
    sources, table_failures = collection.collect_pending(pending, bases, market_history)
    survey = collection.finalize_survey(universe, selected, sources)
    return UniverseCashResult(
        survey,
        selected,
        budget.api_calls,
        budget.web_calls,
        tuple((c, s) for c, s in sources.items() if isinstance(s, CashSurveySources)),
        tuple(table_failures),
        budget.stop_reason,
        market_history,
    )
