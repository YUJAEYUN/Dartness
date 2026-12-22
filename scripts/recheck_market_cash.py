"""Collect a comparison for issuers whose independently replayed listings changed."""

import json
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import datetime, time, timedelta
from itertools import batched

from dartness.cash.checkpoint import code_fingerprint, load_pinned_cash_roster, plan_fingerprint
from dartness.cash.workflows.full_evaluation import (
    CashSliceOptions,
    _checked_prefix,
    _SliceWindow,
    _validate_slice_request,
)
from dartness.cash.workflows.intake import FetchWeb, IntakeExecution
from dartness.cash.workflows.universe import UniverseCashResult, collect_universe_cash
from dartness.companies.universe import Clock, UniverseSnapshot
from dartness.disclosures.bundle import collection_object
from dartness.disclosures.responses import CollectionError
from dartness.disclosures.types import FetchSource, GuardedFetch, fetch_with_reservation
from dartness.query.contract import SEOUL
from scripts import assemble_cash_evaluation as assembly
from scripts.release_market_cash import MarketRun, _current, _inputs, audit_market


@dataclass(frozen=True)
class MarketRecheck:
    target_codes: tuple[str, ...]
    batches: tuple[UniverseCashResult, ...]
    stop_reason: str | None
    start_index: int
    next_index: int
    evidence: tuple[str, ...]
    finished_at: datetime

    @property
    def remaining(self) -> int:
        return len(self.target_codes) - self.next_index

    def to_dict(self) -> dict[str, object]:
        return {
            "status": "comparison_only",
            "target_codes": list(self.target_codes),
            "stop_reason": self.stop_reason,
            "start_index": self.start_index,
            "next_index": self.next_index,
            "remaining": self.remaining,
            "finished_at": self.finished_at.isoformat(),
            "companies": [
                row.to_dict()
                for batch in self.batches
                for row in batch.survey.entries
                if row.company.corp_code in batch.selected_codes
            ],
        }


def _approved_roster(run: MarketRun, bound: IntakeExecution, now: datetime) -> UniverseSnapshot:
    _validate_slice_request(bound, timedelta())
    bound.check_time(now)
    plan = bound.plan
    roster = load_pinned_cash_roster(run.root / "checkpoint/checkpoint.json", run.pin, plan, now)
    current, settings = _current(run)
    report = assembly._object_file(run.root, "report.json")
    if (
        current != roster
        or settings.query.request != plan.request
        or run.start != plan.history_start
        or collection_object(report["checkpoint"]).get("sha256") != run.pin
        or json.dumps(report["intake"], sort_keys=True) != json.dumps(bound.audit(), sort_keys=True)
    ):
        raise ValueError("recheck_approval_mismatch")
    expected = {
        "schema": "market-cash-slice-v1",
        "roster_sha256": run.pin,
        "registry_sha256": roster.registry_sha256,
        "code_sha256": code_fingerprint(),
        "plan_sha256": plan_fingerprint(plan),
        "intake_sha256": bound.intake_sha256,
        "execution_date": run.day.isoformat(),
        "history_start": run.start.isoformat(),
        "scope": plan.scope,
        "max_age_months": run.max_age_months,
        "minimum_krw": str(plan.minimum_krw),
        "universe_count": len(roster.companies),
    }
    for folder in run.slices:
        if not assembly._matches(assembly._object_file(folder, "slice.json"), expected):
            raise ValueError("recheck_slice_conditions_mismatch")
    return roster


def _guarded_requests(
    bound: IntakeExecution, window: _SliceWindow, fetch: FetchSource, web: FetchWeb, clock: Clock
) -> tuple[GuardedFetch, FetchWeb, Clock]:
    last = window.started
    invalid = False

    def checked_clock() -> datetime:
        nonlocal last, invalid
        if invalid:
            raise ValueError("recheck_invalid_clock")
        # A per-company collector may catch ValueError. A clock failure must stay fatal.
        invalid = True
        now = clock()
        bound.check_time(now)
        if now < last:
            raise ValueError("recheck_clock_reversed")
        last = now
        invalid = False
        return now

    def check_budget() -> None:
        if reason := window.stop(checked_clock(), between_batches=False):
            raise CollectionError(reason)

    def api(endpoint: str, params: dict[str, str], reserve: Callable[[], None]) -> bytes:
        def guarded() -> None:
            check_budget()
            reserve()

        payload = fetch_with_reservation(fetch, endpoint, params, guarded)
        checked_clock()
        return payload

    def page(url: str) -> bytes:
        check_budget()
        payload = web(url)
        checked_clock()
        return payload

    return GuardedFetch(api), page, checked_clock


def _resume_index(
    resume: MarketRecheck | None,
    targets: tuple[str, ...],
    evidence: tuple[str, ...],
    started: datetime,
) -> int:
    if resume is None:
        return 0
    if (
        resume.stop_reason != "batch_limit"
        or resume.target_codes != targets
        or resume.evidence != evidence
        or resume.finished_at > started
        or not 0 <= resume.start_index < resume.next_index < len(targets)
        or tuple(c for b in resume.batches for c in b.selected_codes)
        != targets[resume.start_index : resume.next_index]
    ):
        raise ValueError("recheck_resume_mismatch")
    return resume.next_index


def recheck_market_cash(
    run: MarketRun,
    bound: IntakeExecution,
    *,
    fetch: FetchSource,
    web: FetchWeb,
    clock: Clock,
    max_batches: int = 15,
    resume: MarketRecheck | None = None,
) -> MarketRecheck:
    """Recompute the delta. Never replace the captured evidence or issue a release."""
    bound = replace(bound, plan=replace(bound.plan))
    started = clock()
    audit = audit_market(run, diagnose=False)
    roster = _approved_roster(run, bound, started)
    targets = audit.listings.recheck_codes
    if (
        not audit.roster.complete
        or audit.listings.missing_companies
        or set(targets) - {c.corp_code for c in roster.companies}
    ):
        raise ValueError("recheck_unresolved_roster_or_missing_history")
    if started < audit.closing_time or _inputs(run) != audit.observed_files:
        raise ValueError("recheck_invalid_observation")
    midnight = datetime.combine(run.day + timedelta(days=1), time.min, SEOUL)
    window = _SliceWindow(started, midnight)
    evidence = (run.pin, run.previous_pin, *audit.observed_files)
    start = _resume_index(resume, targets, evidence, started)
    options = CashSliceOptions(run.pin, start, max_batches)
    api, page, checked_clock = _guarded_requests(bound, window, fetch, web, clock)
    groups = batched(targets[start:], bound.plan.max_companies)
    batches: list[UniverseCashResult] = []
    next_index = start
    stop = None
    for group in groups:
        if len(batches) == options.max_batches:
            stop = "batch_limit"
            break
        if stop := window.stop(checked_clock(), between_batches=True):
            break
        result = collect_universe_cash(
            replace(bound.plan, target_codes=group),
            fetch=api,
            web=page,
            clock=checked_clock,
            prepared_universe=roster,
            full_company_history=True,
        )
        entries = _checked_prefix(result.selected_codes, result.survey.entries, group)
        batches.append(result)
        next_index += len(entries)
        if stop := result.stop_reason:
            break
        if len(entries) != len(group):
            raise ValueError("recheck_unexplained_company_gap")
    return MarketRecheck(
        targets, tuple(batches), stop, start, next_index, evidence, checked_clock()
    )
