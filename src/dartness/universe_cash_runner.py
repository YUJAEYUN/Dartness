"""Explicit manual public evaluation adapter; ordinary CI never executes this main function."""

import hashlib
import io
import json
import os
import re
import sys
import tempfile
import threading
import urllib.request
import zipfile
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Protocol, cast

from dartness.cash.checkpoint import CashCheckpoint, CheckpointError
from dartness.cash.contract import CashBasis, CashScope, bases_for_scope
from dartness.cash.verification.cell_review import CellTask
from dartness.cash.verification.statement_review import StatementReviewTask
from dartness.cash.workbook import write_cash_survey_workbook
from dartness.cash.workflows.crosscheck import xbrl_absence
from dartness.cash.workflows.full_evaluation import (
    CashSliceOptions,
    parse_cash_slice_config,
    run_cash_slice,
    save_cash_reviews,
)
from dartness.cash.workflows.intake import (
    IntakeExecution,
    execute_intake_cash,
    prepare_intake_execution,
    split_intake_execution,
)
from dartness.cash.workflows.universe import (
    UniverseCashPlan,
    UniverseCashResult,
    collect_universe_cash,
)
from dartness.disclosures.client import fetch_bytes
from dartness.disclosures.key_failover import DartKeyPool
from dartness.disclosures.receipts import ensure_no_credential
from dartness.disclosures.responses import CollectionError, check_provider_error
from dartness.disclosures.types import GuardedFetch
from dartness.disclosures.viewer_client import fetch_dart_viewer
from dartness.query.contract import SEOUL, SnapshotMode, SnapshotRequest
from dartness.review.interpretation import AgentRole, AgentRun
from dartness.review.native_cash_review import NativeCashReview


class CashReaders(Protocol):
    def cell_reader(self, task: CellTask, role: AgentRole) -> AgentRun: ...

    def statement_reader(self, task: StatementReviewTask) -> AgentRun: ...


def _now() -> datetime:
    return datetime.now(UTC)


def _validate_targets(bases: object, targets: object, scope: CashScope) -> None:
    if (
        not isinstance(bases, dict)
        or not isinstance(targets, list)
        or any(not isinstance(code, str) for code in targets)
        or any(
            not isinstance(code, str)
            or basis not in ("separate", "individual", "standalone", "consolidated")
            for code, basis in bases.items()
        )
    ):
        raise ValueError("explicit_evaluation_targets_and_bases_required")
    if not targets or (scope == "consolidated" and any(code not in bases for code in targets)):
        raise ValueError("confirmed_public_pilot_targets_required")
    allowed = bases_for_scope(scope)
    if any(bases.get(code, "standalone") not in allowed for code in targets):
        raise ValueError("confirmed_scope_mismatch")


def parse_plan(raw: str, history_start: str) -> UniverseCashPlan:
    if len(raw.encode()) > 16384:
        raise ValueError("evaluation_config_too_large")
    data = json.loads(raw)
    if not isinstance(data, dict):
        raise ValueError("evaluation_config_object_required")
    required = {
        "mode",
        "max_age_months",
        "scope",
        "minimum_krw",
        "max_api_requests",
        "max_web_requests",
        "max_companies",
        "max_reports_per_company",
        "basis_by_corp",
        "target_codes",
    }
    if not required <= set(data) or set(data) - required - {
        "as_of",
        "profile_workers",
        "financial_api_business_year",
    }:
        raise ValueError("explicit_evaluation_fields_required")
    mode, scope = data["mode"], data["scope"]
    if mode not in ("latest", "as_of") or scope not in ("standalone", "consolidated"):
        raise ValueError("evaluation_mode_and_scope_required")
    amount = data["minimum_krw"]
    if not isinstance(amount, str):
        raise ValueError("exact_amount_string_required")
    for key in (
        "max_age_months",
        "max_api_requests",
        "max_web_requests",
        "max_companies",
        "max_reports_per_company",
    ):
        if (
            not (key in ("max_api_requests", "max_web_requests") and data[key] is None)
            and type(data[key]) is not int
        ):
            raise ValueError("integer_evaluation_limits_required")
    bases, targets = data["basis_by_corp"], data["target_codes"]
    _validate_targets(bases, targets, cast(CashScope, scope))
    try:
        minimum = Decimal(amount)
    except InvalidOperation as error:
        raise ValueError("exact_amount_string_required") from error
    as_of = data.get("as_of")
    if as_of is not None and not isinstance(as_of, str):
        raise ValueError("iso_as_of_required")
    return UniverseCashPlan(
        SnapshotRequest(
            "cash",
            cast(SnapshotMode, mode),
            data["max_age_months"],
            date.fromisoformat(as_of) if as_of is not None else None,
        ),
        cast(CashScope, scope),
        minimum,
        date.fromisoformat(history_start),
        data["max_api_requests"],
        data["max_web_requests"],
        data["max_companies"],
        data["max_reports_per_company"],
        tuple((code, cast(CashBasis, basis)) for code, basis in bases.items()),
        tuple(targets),
        profile_workers=data.get("profile_workers", 1),
        financial_api_business_year=data.get("financial_api_business_year"),
    )


def claim_checkpoint_parent(pin: str) -> None:
    """GitHub creates a ref atomically and rejects duplicate parents, even sequentially."""
    repository = os.environ.get("GITHUB_REPOSITORY", "")
    revision = os.environ.get("GITHUB_SHA", "")
    token = os.environ.get("GITHUB_TOKEN", "")
    if (
        not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repository)
        or not re.fullmatch(r"[0-9a-f]{40}", revision)
        or not re.fullmatch(r"[0-9a-f]{64}", pin)
        or not token
    ):
        raise CheckpointError("checkpoint_remote_claim_configuration_required")
    request = urllib.request.Request(
        f"https://api.github.com/repos/{repository}/git/refs",
        data=json.dumps(
            {"ref": f"refs/tags/dartness-checkpoint-parent/{pin}", "sha": revision}
        ).encode(),
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
            "Content-Type": "application/json",
            "X-GitHub-Api-Version": "2022-11-28",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            if response.status != 201:
                raise CheckpointError("checkpoint_remote_claim_rejected")
    except OSError as error:
        raise CheckpointError("checkpoint_remote_claim_rejected_or_unconfirmed") from error


class _RunRecorder:
    """Keep request order, progress and guarded output files together for one run."""

    def __init__(
        self, target: Path, pool: DartKeyPool, profile_workers: int, *, is_slice: bool
    ) -> None:
        self.target = target
        self.pool = pool
        self.profile_workers = profile_workers
        self.is_slice = is_slice
        self.calls: list[dict[str, object]] = []
        self.record_lock = threading.RLock()
        self.checkpoint: CashCheckpoint | None = None
        self.raw_bytes = 0

    @property
    def api(self) -> GuardedFetch:
        return GuardedFetch(
            lambda endpoint, params, reserve: self.pool.request(
                endpoint, params, self.send_api, reserve
            )
        )

    def save(self, name: str, payload: bytes) -> None:
        is_slice_source = self.is_slice and name.startswith("raw/")
        if is_slice_source and self.raw_bytes + len(payload) > 512 * 1024 * 1024:
            raise CollectionError("cash_slice_storage_budget")
        ensure_no_credential("", _scan_files(name, payload), self.pool.keys)
        path = self.target / name
        path.parent.mkdir(parents=True, exist_ok=True)
        temp = path.with_suffix(path.suffix + ".part")
        temp.write_bytes(payload)
        temp.replace(path)
        if is_slice_source:
            self.raw_bytes += len(payload)

    def progress(self, status: str) -> None:
        with self.record_lock:
            self.save(
                "progress.json",
                json.dumps(
                    {
                        "status": status,
                        "profile_workers": self.profile_workers,
                        "requests": self.calls,
                        **(
                            {"checkpoint": self.checkpoint.audit()}
                            if self.checkpoint and self.checkpoint.digest
                            else {}
                        ),
                    },
                    ensure_ascii=False,
                ).encode(),
            )

    def send_api(self, endpoint: str, params: dict[str, str], key: str) -> bytes:
        record: dict[str, object] = {"endpoint": endpoint, "parameters": dict(params)}
        with self.record_lock:
            self.calls.append(record)
            request_number = len(self.calls)
        try:
            payload = fetch_bytes(endpoint, params, key)
            check_provider_error(endpoint, payload)
            with self.record_lock:
                record.update(bytes=len(payload), sha256=hashlib.sha256(payload).hexdigest())
            # Full company profiles contain fields outside this evaluation's retained scope.
            if endpoint != "company.json":
                suffix = (
                    ".zip" if endpoint in ("corpCode.xml", "document.xml", "fnlttXbrl.xml") else ""
                )
                name = f"raw/api-{request_number:05}-{endpoint}{suffix}"
                self.save(name, payload)
                record["file"] = name
            return payload
        except CollectionError as error:
            with self.record_lock:
                record["failure"] = str(error)
            raise
        finally:
            if endpoint != "company.json" or request_number % 50 == 0 or "failure" in record:
                self.progress("collecting")

    def web(self, url: str) -> bytes:
        record: dict[str, object] = {"url": url}
        self.calls.append(record)
        try:
            payload = fetch_dart_viewer(url)
            name = f"raw/web-{len(self.calls):05}.html"
            self.save(name, payload)
            record.update(bytes=len(payload), sha256=hashlib.sha256(payload).hexdigest(), file=name)
            return payload
        except (CollectionError, ValueError) as error:
            record["failure"] = str(error)
            raise
        finally:
            self.progress("collecting")

    def record_stop(
        self, error: KeyboardInterrupt | ValueError | CollectionError | OSError
    ) -> None:
        resumable = self.checkpoint is not None and bool(self.checkpoint.digest)
        if isinstance(error, KeyboardInterrupt):
            if not resumable:
                return
            status = "interrupted"
            warning = "Universe cash interrupted: progress_file_unavailable"
        else:
            if not (self.calls or resumable):
                return
            status = "failed:" + str(error) if isinstance(error, CollectionError) else "failed"
            warning = "Universe cash failed: progress_file_unavailable; run is not complete"
        try:
            self.progress(status)
        except OSError:
            print(warning)


def _scan_files(name: str, payload: bytes) -> dict[str, bytes]:
    """An official "no XBRL" reply is XML, so scan it as an archive member instead of a ZIP."""
    if not name.endswith("-fnlttXbrl.xml.zip") or xbrl_absence(payload) is None:
        return {name: payload}
    wrapped = io.BytesIO()
    with zipfile.ZipFile(wrapped, "w") as archive:
        archive.writestr("reply.xml", payload)
    return {name.removesuffix(".zip"): payload, name: wrapped.getvalue()}


def _prepare(
    pool: DartKeyPool,
) -> tuple[UniverseCashPlan, IntakeExecution | None, CashSliceOptions | None]:
    raw_config, options = parse_cash_slice_config(os.environ.get("UNIVERSE_CASH_CONFIG", ""))
    raw_intake, settings = split_intake_execution(raw_config)
    if not raw_intake:
        if options is not None:
            raise ValueError("cash_slice_confirmed_intake_required")
        return parse_plan(raw_config, os.environ.get("HISTORY_START", "")), None, None

    ensure_no_credential("", {"intake": raw_intake.encode()}, pool.keys)
    bound = prepare_intake_execution(
        raw_intake, settings, os.environ.get("HISTORY_START", ""), _now()
    )
    return bound.plan, bound, options


def _review_reserve(review: CashReaders | None) -> timedelta:
    # External readers enforce their own deadlines. The built-in parent waits on stdin.
    return (
        timedelta(seconds=review.timeout) if isinstance(review, NativeCashReview) else timedelta()
    )


def _run_slice(
    bound: IntakeExecution,
    options: CashSliceOptions,
    reuse: str,
    recorder: _RunRecorder,
    review: CashReaders | None,
) -> int:
    if not reuse:
        raise ValueError("cash_slice_pinned_roster_required")
    stop = run_cash_slice(
        bound,
        options,
        Path(reuse) / "checkpoint" / "checkpoint.json",
        fetch=recorder.api,
        web=recorder.web,
        clock=_now,
        save=recorder.save,
        cell_review=review.cell_reader if review else None,
        statement_review=review.statement_reader if review else None,
        review_reserve=_review_reserve(review),
    )
    recorder.progress("stopped:" + stop if stop else "completed_cash_slice")
    if stop:
        print(f"Universe cash slice stopped: {stop}; partial results saved")
        return 2
    print("Universe cash slice saved; inspect coverage before merging results")
    return 0


def _collect_confirmed(
    bound: IntakeExecution, reuse: str, recorder: _RunRecorder
) -> UniverseCashResult:
    if not bound.checkpoint_enabled:
        if reuse:
            raise ValueError("checkpoint_required_for_reuse")
        return execute_intake_cash(bound, fetch=recorder.api, web=recorder.web, clock=_now)
    if bool(bound.resume_sha256) != bool(reuse):
        raise ValueError("checkpoint_resume_source_and_digest_required")
    remote = claim_checkpoint_parent if os.environ.get("GITHUB_ACTIONS") == "true" else None
    with CashCheckpoint(
        recorder.target / "checkpoint",
        bound.plan,
        clock=_now,
        resume_from=Path(reuse) / "checkpoint" if reuse else None,
        expected_sha256=bound.resume_sha256,
        guard=lambda payload: ensure_no_credential("", {"checkpoint": payload}, recorder.pool.keys),
        remote_claim=remote,
    ) as checkpoint:
        # Only an opened checkpoint can be used for progress after a stop.
        recorder.checkpoint = checkpoint
        return execute_intake_cash(
            bound, fetch=recorder.api, web=recorder.web, clock=_now, checkpoint=checkpoint
        )


def _write_results(
    result: UniverseCashResult,
    bound: IntakeExecution | None,
    recorder: _RunRecorder,
    plan: UniverseCashPlan,
    review: CashReaders | None,
) -> None:
    report = result.to_dict()
    if bound is not None:
        report["intake"] = bound.audit()
    if recorder.checkpoint is not None:
        report["checkpoint"] = recorder.checkpoint.audit()
    if bound is not None:
        bound.check_time(_now())
    recorder.save("report.json", json.dumps(report, ensure_ascii=False, indent=2).encode())
    write_cash_survey_workbook(result.survey, recorder.target / "matches.xlsx")
    if bound is not None:
        bound.check_time(_now())
    _review_latest(result, plan, recorder, review)
    recorder.progress(
        "stopped:" + result.stop_reason if result.stop_reason else "completed_bounded_run"
    )
    if bound is not None:
        bound.check_time(_now())


def _review_latest(
    result: UniverseCashResult,
    plan: UniverseCashPlan,
    recorder: _RunRecorder,
    review: CashReaders | None,
) -> None:
    if (
        review is None
        or result.stop_reason is not None
        or plan.request.mode != "latest"
        or plan.scope != "standalone"
        or plan.financial_api_business_year is not None
    ):
        return
    save_cash_reviews(
        result,
        None,
        review.cell_reader,
        review.statement_reader,
        lambda reserve: (_now() + reserve).astimezone(SEOUL).date()
        != result.survey.run.execution_date,
        recorder.save,
        _review_reserve(review),
    )
    if _now().astimezone(SEOUL).date() != result.survey.run.execution_date:
        raise ValueError("universe_cash_execution_day_changed")


def main(*, review: CashReaders | None = None) -> int:
    if review is not None and os.environ.get("GITHUB_ACTIONS") == "true":
        print("Universe cash failed: native_review_requires_local_parent")
        return 1
    try:
        pool = DartKeyPool.from_environment(os.environ)
    except CollectionError:
        print("Universe cash failed: missing_or_invalid_key")
        return 1
    target = Path(os.environ.get("OUTPUT_DIR", "work/universe-cash"))
    if target.exists():
        print("Universe cash failed: unused_output_directory_required")
        return 1
    recorder = None
    try:
        ensure_no_credential(str(target.absolute()), {}, pool.keys)
        plan, bound, options = _prepare(pool)
        recorder = _RunRecorder(target, pool, plan.profile_workers, is_slice=options is not None)
        if bound is None:
            result = collect_universe_cash(plan, fetch=recorder.api, web=recorder.web)
        else:
            reuse = os.environ.get("REUSE_DIR", "")
            if options is not None:
                return _run_slice(bound, options, reuse, recorder, review)
            result = _collect_confirmed(bound, reuse, recorder)
        _write_results(result, bound, recorder, plan, review)
    except (KeyboardInterrupt, ValueError, CollectionError, OSError) as error:
        if recorder is not None:
            recorder.record_stop(error)
        if isinstance(error, KeyboardInterrupt):
            return 130
        print("Universe cash failed: invalid_input_or_incomplete_run; no complete result")
        return 1
    if result.stop_reason is not None:
        print(f"Universe cash stopped: {result.stop_reason}; partial results saved")
        return 2
    print(f"Universe cash bounded run: {result.survey.counts}; not full-market value verification")
    return 0


def run_command(args: list[str]) -> int:
    if not args:
        return main()
    if args != ["--native-review"]:
        print("Usage: python -m dartness.universe_cash_runner [--native-review]")
        return 1
    with tempfile.TemporaryDirectory(prefix="dartness-cash-review-") as tmp:
        review = NativeCashReview(Path(tmp), input_fd=sys.stdin.fileno(), output=sys.stdout)
        return main(review=review)


if __name__ == "__main__":
    sys.exit(run_command(sys.argv[1:]))
