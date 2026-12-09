"""Explicit manual public evaluation adapter; ordinary CI never executes this main function."""

import hashlib
import json
import os
import re
import sys
import threading
import urllib.request
from datetime import UTC, date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import cast

from dartness.cash.checkpoint import CashCheckpoint, CheckpointError
from dartness.cash.contract import CashBasis, CashScope
from dartness.cash.workflows.full_evaluation import parse_cash_slice_config, run_cash_slice
from dartness.cash.workflows.intake import (
    execute_intake_cash,
    prepare_intake_execution,
    split_intake_execution,
)
from dartness.cash.workflows.survey import write_cash_survey_workbook
from dartness.cash.workflows.universe import UniverseCashPlan, collect_universe_cash
from dartness.disclosures.client import fetch_bytes
from dartness.disclosures.key_failover import DartKeyPool
from dartness.disclosures.receipts import ensure_no_credential
from dartness.disclosures.responses import CollectionError, check_provider_error
from dartness.disclosures.types import GuardedFetch
from dartness.disclosures.viewer_client import fetch_dart_viewer
from dartness.query_contract import SnapshotMode, SnapshotRequest


def _now() -> datetime:
    return datetime.now(UTC)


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
    allowed = (
        ("separate", "individual", "standalone") if scope == "standalone" else ("consolidated",)
    )
    if any(bases.get(code, "standalone") not in allowed for code in targets):
        raise ValueError("confirmed_scope_mismatch")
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


def main() -> int:
    try:
        pool = DartKeyPool.from_environment(os.environ)
    except CollectionError:
        print("Universe cash failed: missing_or_invalid_key")
        return 1
    target = Path(os.environ.get("OUTPUT_DIR", "work/universe-cash"))
    if target.exists():
        print("Universe cash failed: unused_output_directory_required")
        return 1
    calls: list[dict[str, object]] = []
    record_lock = threading.RLock()
    checkpoint: CashCheckpoint | None = None
    slice_options = None
    raw_bytes = 0

    def save(name: str, payload: bytes) -> None:
        nonlocal raw_bytes
        is_slice_source = slice_options is not None and name.startswith("raw/")
        if is_slice_source and raw_bytes + len(payload) > 512 * 1024 * 1024:
            raise CollectionError("cash_slice_storage_budget")
        ensure_no_credential("", {name: payload}, pool.keys)
        path = target / name
        path.parent.mkdir(parents=True, exist_ok=True)
        temp = path.with_suffix(path.suffix + ".part")
        temp.write_bytes(payload)
        temp.replace(path)
        if is_slice_source:
            raw_bytes += len(payload)

    def progress(status: str) -> None:
        with record_lock:
            save(
                "progress.json",
                json.dumps(
                    {
                        "status": status,
                        "profile_workers": plan.profile_workers,
                        "requests": calls,
                        **(
                            {"checkpoint": checkpoint.audit()}
                            if checkpoint and checkpoint.digest
                            else {}
                        ),
                    },
                    ensure_ascii=False,
                ).encode(),
            )

    def send_api(endpoint: str, params: dict[str, str], key: str) -> bytes:
        record: dict[str, object] = {"endpoint": endpoint, "parameters": dict(params)}
        with record_lock:
            calls.append(record)
            request_number = len(calls)
        try:
            payload = fetch_bytes(endpoint, params, key)
            check_provider_error(endpoint, payload)
            with record_lock:
                record.update(bytes=len(payload), sha256=hashlib.sha256(payload).hexdigest())
            # Full company profiles contain fields outside this evaluation's retained scope.
            if endpoint != "company.json":
                suffix = ".zip" if endpoint in ("corpCode.xml", "document.xml") else ""
                name = f"raw/api-{request_number:05}-{endpoint}{suffix}"
                save(name, payload)
                record["file"] = name
            return payload
        except CollectionError as error:
            with record_lock:
                record["failure"] = str(error)
            raise
        finally:
            if endpoint != "company.json" or request_number % 50 == 0 or "failure" in record:
                progress("collecting")

    def web(url: str) -> bytes:
        record: dict[str, object] = {"url": url}
        calls.append(record)
        try:
            payload = fetch_dart_viewer(url)
            name = f"raw/web-{len(calls):05}.html"
            save(name, payload)
            record.update(bytes=len(payload), sha256=hashlib.sha256(payload).hexdigest(), file=name)
            return payload
        except (CollectionError, ValueError) as error:
            record["failure"] = str(error)
            raise
        finally:
            progress("collecting")

    try:
        api = GuardedFetch(
            lambda endpoint, params, reserve: pool.request(endpoint, params, send_api, reserve)
        )
        ensure_no_credential(str(target.absolute()), {}, pool.keys)
        raw_config, slice_options = parse_cash_slice_config(
            os.environ.get("UNIVERSE_CASH_CONFIG", "")
        )
        raw_intake, execution_settings = split_intake_execution(raw_config)
        bound = None
        if raw_intake:
            ensure_no_credential("", {"intake": raw_intake.encode()}, pool.keys)
            bound = prepare_intake_execution(
                raw_intake,
                execution_settings,
                os.environ.get("HISTORY_START", ""),
                _now(),
            )
            plan = bound.plan
            reuse = os.environ.get("REUSE_DIR", "")
            if slice_options is not None:
                if not reuse:
                    raise ValueError("cash_slice_pinned_roster_required")
                stop = run_cash_slice(
                    bound,
                    slice_options,
                    Path(reuse) / "checkpoint" / "checkpoint.json",
                    fetch=api,
                    web=web,
                    clock=_now,
                    save=save,
                )
                progress("stopped:" + stop if stop else "completed_cash_slice")
                if stop:
                    print(f"Universe cash slice stopped: {stop}; partial results saved")
                    return 2
                print("Universe cash slice saved; inspect coverage before merging results")
                return 0
            if bound.checkpoint_enabled:
                if bool(bound.resume_sha256) != bool(reuse):
                    raise ValueError("checkpoint_resume_source_and_digest_required")
                remote = (
                    claim_checkpoint_parent if os.environ.get("GITHUB_ACTIONS") == "true" else None
                )
                with CashCheckpoint(
                    target / "checkpoint",
                    plan,
                    clock=_now,
                    resume_from=Path(reuse) / "checkpoint" if reuse else None,
                    expected_sha256=bound.resume_sha256,
                    guard=lambda payload: ensure_no_credential(
                        "", {"checkpoint": payload}, pool.keys
                    ),
                    remote_claim=remote,
                ) as checkpoint:
                    result = execute_intake_cash(
                        bound, fetch=api, web=web, clock=_now, checkpoint=checkpoint
                    )
            else:
                if reuse:
                    raise ValueError("checkpoint_required_for_reuse")
                result = execute_intake_cash(bound, fetch=api, web=web, clock=_now)
        else:
            if slice_options is not None:
                raise ValueError("cash_slice_confirmed_intake_required")
            plan = parse_plan(raw_config, os.environ.get("HISTORY_START", ""))
            result = collect_universe_cash(plan, fetch=api, web=web)
        report = result.to_dict()
        if bound is not None:
            report["intake"] = bound.audit()
        if checkpoint is not None:
            report["checkpoint"] = checkpoint.audit()
        if bound is not None:
            bound.check_time(_now())
        save("report.json", json.dumps(report, ensure_ascii=False, indent=2).encode())
        write_cash_survey_workbook(result.survey, target / "matches.xlsx")
        if bound is not None:
            bound.check_time(_now())
        progress("stopped:" + result.stop_reason if result.stop_reason else "completed_bounded_run")
        if bound is not None:
            bound.check_time(_now())
    except KeyboardInterrupt:
        if checkpoint is not None and checkpoint.digest:
            try:
                progress("interrupted")
            except OSError:
                print("Universe cash interrupted: progress_file_unavailable")
        return 130
    except (ValueError, CollectionError, OSError) as error:
        if calls or (checkpoint is not None and checkpoint.digest):
            try:
                progress("failed:" + str(error) if isinstance(error, CollectionError) else "failed")
            except OSError:
                print("Universe cash failed: progress_file_unavailable; run is not complete")
        print("Universe cash failed: invalid_input_or_incomplete_run; no complete result")
        return 1
    if result.stop_reason is not None:
        print(f"Universe cash stopped: {result.stop_reason}; partial results saved")
        return 2
    print(f"Universe cash bounded run: {result.survey.counts}; not full-market value verification")
    return 0


if __name__ == "__main__":
    sys.exit(main())
