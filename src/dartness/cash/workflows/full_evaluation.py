"""Run consecutive bounded cash batches against one pinned, same-day roster."""

import hashlib
import json
import re
import tempfile
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import datetime, time, timedelta
from pathlib import Path

from dartness.cash.checkpoint import code_fingerprint, load_pinned_cash_roster, plan_fingerprint
from dartness.cash.evidence import STATEMENT_CONFLICT
from dartness.cash.verification.cell_review import CellExecutor
from dartness.cash.verification.statement_review import (
    StatementReader,
    review_statement_conflict,
)
from dartness.cash.workbook import write_cash_survey_workbook
from dartness.cash.workflows.intake import IntakeExecution, _unique
from dartness.cash.workflows.survey import CashSurveyEntry, review_survey_cells
from dartness.cash.workflows.universe import UniverseCashResult, collect_universe_cash
from dartness.companies.universe import Clock
from dartness.disclosures.responses import CollectionError
from dartness.disclosures.types import FetchSource, GuardedFetch, fetch_with_reservation
from dartness.query.contract import SEOUL
from dartness.review.interpretation import AgentExecutionError, AgentRun


@dataclass(frozen=True)
class CashSliceOptions:
    roster_sha256: str
    start_index: int
    max_batches: int

    def __post_init__(self) -> None:
        if not isinstance(self.roster_sha256, str) or not re.fullmatch(
            r"[0-9a-f]{64}", self.roster_sha256
        ):
            raise ValueError("cash_slice_roster_digest_required")
        if type(self.start_index) is not int or self.start_index < 0:
            raise ValueError("cash_slice_nonnegative_start_required")
        if type(self.max_batches) is not int or not 1 <= self.max_batches <= 15:
            raise ValueError("cash_slice_batches_outside_supported_range")


def parse_cash_slice_config(raw: str) -> tuple[str, CashSliceOptions | None]:
    """Remove slice options before the normal confirmed-intake parser runs."""
    if len(raw.encode()) > 81920:
        raise ValueError("execution_envelope_too_large")
    try:
        envelope = json.loads(raw)
        if not isinstance(envelope, dict) or "slice" not in envelope:
            return raw, None
        envelope = json.loads(raw, object_pairs_hook=_unique)
    except (json.JSONDecodeError, RecursionError) as error:
        raise ValueError("invalid_execution_envelope") from error
    if set(envelope) != {"intake", "execution", "slice"}:
        raise ValueError("cash_slice_intake_and_execution_required")
    options = envelope.pop("slice")
    if not isinstance(options, dict) or set(options) != {
        "roster_sha256",
        "start_index",
        "max_batches",
    }:
        raise ValueError("invalid_cash_slice_options")
    return json.dumps(envelope, ensure_ascii=False), CashSliceOptions(**options)


def _review_statements(
    entries: tuple[CashSurveyEntry, ...], reader: StatementReader
) -> list[dict[str, object]]:
    audits: list[dict[str, object]] = []
    for entry in entries:
        result = entry.result
        if not result or not result.report or result.report.failure != STATEMENT_CONFLICT:
            continue
        report = result.report
        # Bind to the selected receipt, never an earlier report from the same filing list.
        archives = [s.archive for s in result.inputs if s.disclosure == report.disclosure]
        if len(archives) != 1:
            raise ValueError("statement_review_archive_mismatch")
        audit = review_statement_conflict(report, archives[0], reader)
        if audit is not None:
            audits.append(
                {
                    "corp_code": entry.company.corp_code,
                    "receipt": report.disclosure.receipt,
                    **audit,
                }
            )
    return audits


def save_cash_reviews(
    result: UniverseCashResult,
    index: int | None,
    review: CellExecutor | None,
    statement_review: StatementReader | None,
    expired: Callable[[timedelta], bool],
    save: Callable[[str, bytes], None],
    review_reserve: timedelta,
) -> None:
    def bounded(read: Callable[[], AgentRun]) -> AgentRun:
        if expired(review_reserve):
            raise AgentExecutionError("timeout")
        response = read()
        if expired(timedelta()):
            raise AgentExecutionError("timeout")
        return response

    def write(kind: str, companies: list[dict[str, object]]) -> None:
        if companies:
            data = {
                "schema": f"cash-{kind}-reviews-v1",
                "tool_permission_isolation": "not_attested",
                "companies": companies,
            }
            prefix = f"batches/{index:06d}/" if index is not None else ""
            save(
                f"{prefix}{kind}-reviews.json",
                json.dumps(data, ensure_ascii=False).encode(),
            )

    entries = result.survey.entries
    if review is not None:
        checks = review_survey_cells(
            result.survey,
            dict(result.collected_sources),
            lambda task, role: bounded(lambda: review(task, role)),
        )
        write("cell", [entry.to_dict() for entry in checks])
        # Only previously unselected reports can be revisited by the cell reviewers.
        entries += checks
    if statement_review is not None:
        audits = _review_statements(entries, lambda task: bounded(lambda: statement_review(task)))
        write("statement", audits)


def _validate_slice_request(bound: IntakeExecution, review_reserve: timedelta) -> None:
    if review_reserve < timedelta():
        raise ValueError("cash_slice_negative_review_reserve")
    plan = bound.plan
    if (
        not bound.checkpoint_enabled
        or bound.resume_sha256 is not None
        or plan.request.mode != "latest"
        or plan.scope != "standalone"
        or plan.financial_api_business_year is not None
        or plan.shared_listing
        or plan.max_api_requests is not None
        or plan.max_web_requests is not None
    ):
        raise ValueError("cash_slice_requires_fresh_latest_standalone_provider_budget")


@dataclass(frozen=True)
class _SliceWindow:
    started: datetime
    midnight: datetime

    def stop(self, now: datetime, *, between_batches: bool) -> str | None:
        if now < self.started:
            raise ValueError("cash_slice_clock_reversed")
        day_buffer = timedelta(minutes=7) if between_batches else timedelta(seconds=60)
        if now >= self.midnight - day_buffer:
            return "cash_slice_execution_day_boundary"
        minutes = 43 if between_batches else 49
        if now >= self.started + timedelta(minutes=minutes):
            return "cash_slice_time_budget"
        return None


def run_cash_slice(
    bound: IntakeExecution,
    options: CashSliceOptions,
    root_checkpoint: Path,
    *,
    fetch: FetchSource,
    web: Callable[[str], bytes],
    clock: Clock,
    save: Callable[[str, bytes], None],
    cell_review: CellExecutor | None = None,
    statement_review: StatementReader | None = None,
    review_reserve: timedelta = timedelta(),
) -> str | None:
    """Save every finished prefix without extending a request or advancing over a gap."""
    _validate_slice_request(bound, review_reserve)
    plan = bound.plan
    started = clock()
    bound.check_time(started)
    roster = load_pinned_cash_roster(root_checkpoint, options.roster_sha256, plan, started)
    codes = tuple(sorted(c.corp_code for c in roster.companies))
    start = options.start_index
    if start >= len(codes):
        raise ValueError("cash_slice_start_outside_roster")
    end = min(start + options.max_batches * plan.max_companies, len(codes))
    midnight = datetime.combine(roster.execution_date + timedelta(days=1), time.min, SEOUL)
    window = _SliceWindow(started, midnight)
    counts = Counter({"document_match": 0, "document_non_match": 0, "needs_review": 0})
    market_counts = Counter({"Y": 0, "K": 0, "N": 0})
    processed: list[dict[str, object]] = []
    batches: list[dict[str, object]] = []
    code_sha256 = code_fingerprint()
    plan_sha256 = plan_fingerprint(plan)
    api_requests = web_requests = 0

    def checked_fetch(endpoint: str, params: dict[str, str], reserve: Callable[[], None]) -> bytes:
        def checked_reserve() -> None:
            nonlocal api_requests
            if reason := window.stop(clock(), between_batches=False):
                raise CollectionError(reason)
            reserve()
            api_requests += 1

        return fetch_with_reservation(fetch, endpoint, params, checked_reserve)

    def checked_web(url: str) -> bytes:
        nonlocal web_requests
        if reason := window.stop(clock(), between_batches=False):
            raise CollectionError(reason)
        web_requests += 1
        return web(url)

    def persist(now: datetime, status: str, reason: str | None = None) -> None:
        next_index = start + len(processed)
        report = {
            "schema": "market-cash-slice-v1",
            "status": status,
            "stop_reason": reason,
            "roster_sha256": options.roster_sha256,
            "registry_sha256": roster.registry_sha256,
            "code_sha256": code_sha256,
            "plan_sha256": plan_sha256,
            "intake_sha256": bound.intake_sha256,
            "execution_date": roster.execution_date.isoformat(),
            "history_start": plan.history_start.isoformat(),
            "scope": plan.scope,
            "max_age_months": plan.request.max_age_months,
            "minimum_krw": str(plan.minimum_krw),
            "started_at": started.isoformat(),
            "updated_at": now.isoformat(),
            "start_index": start,
            "next_index": next_index,
            "requested_end": end,
            "universe_count": len(codes),
            "remaining_after_index": len(codes) - next_index,
            "processed_count": len(processed),
            "counts": {**counts, "not_processed": end - next_index},
            "universe_market_counts": Counter(c.market for c in roster.companies),
            "processed_market_counts": market_counts,
            "api_requests": api_requests,
            "web_requests": web_requests,
            "batches": batches,
            "companies": processed,
        }
        save("slice.json", json.dumps(report, ensure_ascii=False).encode())

    persist(started, "collecting_slice")
    for index in range(start, end, plan.max_companies):
        if stop := window.stop(clock(), between_batches=True):
            persist(clock(), "stopped_slice", stop)
            return stop
        selected = codes[index : min(index + plan.max_companies, end)]
        api_before, web_before = api_requests, web_requests
        try:
            result = collect_universe_cash(
                replace(plan, target_codes=selected),
                fetch=GuardedFetch(checked_fetch),
                web=checked_web,
                clock=clock,
                prepared_universe=roster,
                full_company_history=True,
            )
        except (ValueError, CollectionError) as error:
            if str(error) not in (
                "universe_cash_execution_day_changed",
                "financial_api_execution_day_changed",
            ):
                raise
            reason = "cash_slice_execution_day_boundary"
            persist(clock(), "stopped_slice", reason)
            return reason
        entries = _checked_prefix(result.selected_codes, result.survey.entries, selected)
        if result.stop_reason is None and len(entries) != len(selected):
            raise ValueError("cash_slice_unexplained_company_gap")
        workbook_name = f"batches/{index:06d}/matches.xlsx"
        with tempfile.TemporaryDirectory(prefix="dartness-cash-slice-") as folder:
            path = Path(folder) / "matches.xlsx"
            write_cash_survey_workbook(result.survey, path)
            workbook = path.read_bytes()
        save(workbook_name, workbook)
        counts.update(e.status for e in entries)
        market_counts.update(e.company.market for e in entries)
        processed.extend(e.to_dict() for e in entries)
        batches.append(
            {
                "start_index": index,
                "next_index": index + len(entries),
                "selected_codes": list(selected),
                "executed_at": result.survey.run.executed_at.isoformat(),
                "api_requests": api_requests - api_before,
                "web_requests": web_requests - web_before,
                "stop_reason": result.stop_reason,
                "workbook_file": workbook_name,
                "workbook_sha256": hashlib.sha256(workbook).hexdigest(),
            }
        )
        if result.stop_reason is not None:
            persist(clock(), "stopped_slice", result.stop_reason)
            return result.stop_reason
        persist(clock(), "collecting_slice")
        if cell_review is not None or statement_review is not None:
            save_cash_reviews(
                result,
                index,
                cell_review,
                statement_review,
                lambda reserve: window.stop(clock() + reserve, between_batches=False) is not None,
                save,
                review_reserve,
            )
            if review_stop := window.stop(clock(), between_batches=False):
                persist(clock(), "stopped_slice", review_stop)
                return review_stop
    persist(clock(), "complete_slice")
    return None


def _checked_prefix(
    selected_codes: tuple[str, ...], entries: tuple[CashSurveyEntry, ...], expected: tuple[str, ...]
) -> tuple[CashSurveyEntry, ...]:
    if selected_codes != expected:
        raise ValueError("cash_slice_selected_companies_mismatch")
    by_code = {e.company.corp_code: e for e in entries if e.status != "not_processed"}
    prefix = expected[: len(by_code)]
    if set(by_code) != set(prefix):
        raise ValueError("cash_slice_noncontiguous_company_results")
    return tuple(by_code[code] for code in prefix)
