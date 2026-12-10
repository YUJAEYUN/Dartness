"""Connect the complete current universe to a bounded cash-source pilot; no implicit live run."""

import json
import re
import tempfile
import threading
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path

from dartness.cash.checkpoint import CashCheckpoint
from dartness.cash.contract import (
    CashBasis,
    CashScope,
    CashValue,
    FinancialApiConfig,
    validate_business_year,
)
from dartness.cash.extraction.candidates import StoredCashReport
from dartness.cash.verification.viewer import balance_viewer_url, cash_flow_viewer_url
from dartness.cash.workflows.latest import (
    BodyObservation,
    CashFilingHistory,
    CorrectionPair,
    _periodic_rows,
    latest_period_rows,
    query_latest_cash,
)
from dartness.cash.workflows.survey import (
    CashSourceFailure,
    CashSurveyResult,
    CashSurveySources,
    query_cash_survey,
    validate_survey_universe,
)
from dartness.companies.universe import Clock, ListedCompany, UniverseSnapshot, collect_universe
from dartness.disclosures.bundle import load_history
from dartness.disclosures.collection import collect_history
from dartness.disclosures.listing import ListRequest, month_windows
from dartness.disclosures.market_history import MarketFilingHistory, collect_market_history
from dartness.disclosures.receipts import collect_receipts
from dartness.disclosures.responses import CollectionError, ProviderStopped, check_provider_error
from dartness.disclosures.types import Disclosure, FetchSource, fetch_with_reservation
from dartness.query_contract import QueryRun, SnapshotRequest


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

    def __post_init__(self) -> None:
        if type(self.shared_listing) is not bool or (
            self.shared_listing and self.request.mode != "latest"
        ):
            raise ValueError("shared_listing_requires_latest")
        if self.financial_api_business_year is not None:
            validate_business_year(self.financial_api_business_year)
        if type(self.profile_workers) is not int or self.profile_workers not in (1, 2, 4):
            raise ValueError("invalid_profile_workers")
        if self.request.query_type != "cash" or self.scope not in ("standalone", "consolidated"):
            raise ValueError("cash_plan_required")
        if (
            not isinstance(self.minimum_krw, Decimal)
            or not self.minimum_krw.is_finite()
            or self.minimum_krw < 0
            or type(self.history_start) is not date
        ):
            raise ValueError("exact_cash_amount_and_history_start_required")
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
            if str(error) in ("no_data", "missing_file", "universe_cash_api_budget"):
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
        )
        with tempfile.TemporaryDirectory(prefix="dartness-cash-source-") as temp:
            root = Path(temp)
            for name, payload in files.items():
                path = root / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(payload)
            (root / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False))
            history, rows = load_history(root, clock())
    periodic = tuple(
        r
        for r in rows
        if any(kind in r.report_name for kind in ("사업보고서", "반기보고서", "분기보고서"))
    )
    latest_period_only = plan.request.mode == "latest"
    if latest_period_only:
        periodic = latest_period_rows(rows)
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
    table = None
    failure = None
    if choice.report is not None:
        try:
            main = next(b.payload for b in bodies if b.receipt == choice.report.disclosure.receipt)
            value = choice.report.value
            viewer_url = (
                cash_flow_viewer_url
                if isinstance(value, CashValue) and value.source_statement == "cash_flow"
                else balance_viewer_url
            )
            table = budget.page(
                viewer_url(main, choice.report.disclosure.receipt, company.corp_code, basis)
            )
        except (ValueError, CollectionError) as error:
            failure = str(error)
    return CashSurveySources(
        basis,
        history,
        tuple(reports),
        bodies,
        pairs=pairs,
        table_section=table,
        latest_period_only=latest_period_only,
    ), failure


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
    budget = _Budget(
        fetch,
        web,
        plan.max_api_requests,
        plan.max_web_requests,
        api_calls=checkpoint.api_reserved if checkpoint else 0,
        web_calls=checkpoint.web_reserved if checkpoint else 0,
        checkpoint=checkpoint,
    )
    universe = checkpoint.universe if checkpoint else prepared_universe
    if universe is None:
        universe = collect_universe(
            initial.executed_at,
            max_requests=plan.max_api_requests,
            fetch=budget.api,
            clock=clock,
            profile_workers=plan.profile_workers,
        )
        if checkpoint is not None:
            checkpoint.save_universe(universe)
    codes = {c.corp_code for c in universe.companies}
    bases = dict(plan.basis_by_corp)
    if (set(plan.target_codes) | set(bases)) - codes:
        raise ValueError("target_or_basis_company_outside_current_universe")
    prior = dict(checkpoint.sources) if checkpoint else {}
    eligible = set(plan.target_codes) if plan.target_codes else codes
    if checkpoint is not None:
        selected = tuple(
            sorted(
                set(prior)
                | set(
                    sorted(eligible - set(prior), key=lambda c: (checkpoint.attempts.get(c, 0), c))[
                        : plan.max_companies
                    ]
                )
            )
        )
    else:
        selected = (
            tuple(sorted(plan.target_codes))
            if plan.target_codes
            else tuple(sorted(codes)[: plan.max_companies])
        )
    allowed = (
        ("separate", "individual", "standalone")
        if plan.scope == "standalone"
        else ("consolidated",)
    )
    market_history = None
    if plan.shared_listing and (
        plan.scope == "standalone" or any(bases.get(code) == "consolidated" for code in selected)
    ):
        try:
            market_history = collect_market_history(
                budget.api,
                ListRequest(plan.history_start, initial.execution_date),
                max_requests=budget.remaining_api(),
                clock=clock,
            )
        except ProviderStopped as error:
            budget.stop_reason = str(error)
    sources: dict[str, CashSurveySources | CashSourceFailure] = prior
    table_failures = list(checkpoint.table_failures.items()) if checkpoint else []
    for company in sorted(
        universe.companies,
        key=lambda c: (checkpoint.attempts.get(c.corp_code, 0) if checkpoint else 0, c.corp_code),
    ):
        if company.corp_code not in selected or company.corp_code in prior:
            continue
        if budget.stop_reason is not None:
            break
        if checkpoint is not None:
            checkpoint.begin_company(company.corp_code)
        # A requested own-company scope is not evidence: the report's BS_S group
        # and company identity must still be verified before extracting any amount.
        basis = bases.get(company.corp_code, "standalone" if plan.scope == "standalone" else None)
        if basis is None or basis not in allowed:
            sources[company.corp_code] = CashSourceFailure(
                "basis_not_confirmed_for_requested_scope"
            )
            if checkpoint is not None:
                checkpoint.save_source(company.corp_code, sources[company.corp_code])
            continue
        try:
            source, failure = _collect_sources(
                company,
                basis,
                plan,
                budget,
                clock,
                initial.execution_date,
                market_history,
                full_company_history=full_company_history,
            )
            sources[company.corp_code] = source
            if failure:
                table_failures.append((company.corp_code, failure))
        except ProviderStopped:
            break
        except (ValueError, CollectionError) as error:
            sources[company.corp_code] = CashSourceFailure(str(error))
            if checkpoint is not None:
                checkpoint.validate(plan, clock())
                if isinstance(error, ValueError):
                    checkpoint.save_source(company.corp_code, sources[company.corp_code])
        else:
            if checkpoint is not None:
                checkpoint.save_source(company.corp_code, source, failure)
    run = QueryRun(plan.request, clock())
    if run.execution_date != initial.execution_date:
        raise ValueError("universe_cash_execution_day_changed")

    def financial_fetch(endpoint: str, params: dict[str, str]) -> bytes:
        if QueryRun(plan.request, clock()).execution_date != initial.execution_date:
            raise CollectionError("financial_api_execution_day_changed")
        payload = budget.api(endpoint, params)
        if QueryRun(plan.request, clock()).execution_date != initial.execution_date:
            raise CollectionError("financial_api_execution_day_changed")
        return payload

    survey = query_cash_survey(
        run,
        universe,
        plan.scope,
        plan.minimum_krw,
        sources,
        max_companies=len(selected),
        financial_api=(
            FinancialApiConfig(plan.financial_api_business_year, financial_fetch)
            if plan.financial_api_business_year is not None
            else None
        ),
    )
    if budget.stop_reason is not None:
        survey = replace(
            survey,
            entries=tuple(
                replace(e, skipped="provider_stopped") if e.status == "not_processed" else e
                for e in survey.entries
            ),
        )
    if plan.financial_api_business_year is not None or checkpoint is not None:
        if QueryRun(plan.request, clock()).execution_date != initial.execution_date:
            raise CollectionError("financial_api_execution_day_changed")
    survey = replace(
        survey,
        entries=tuple(
            replace(e, skipped="company_limit_reached")
            if e.company.corp_code not in selected
            else e
            for e in survey.entries
        ),
    )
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
