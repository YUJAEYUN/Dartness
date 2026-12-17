"""Synthetic checks for the same-day full cash slices and provider stop boundary."""

import hashlib
import io
import json
from collections.abc import Callable
from datetime import UTC, datetime, timedelta, tzinfo
from pathlib import Path
from typing import Self

import pytest
from openpyxl import load_workbook

from dartness import universe_cash_runner
from dartness.cash.checkpoint import CashCheckpoint
from dartness.cash.workflows import full_evaluation
from dartness.cash.workflows.full_evaluation import CashSliceOptions, parse_cash_slice_config
from dartness.cash.workflows.intake import IntakeExecution, prepare_intake_execution
from dartness.cash.workflows.survey import CashSurveyEntry
from dartness.cash.workflows.universe import UniverseCashPlan
from dartness.companies.universe import UniverseSnapshot, collect_universe
from dartness.disclosures import collection
from dartness.disclosures.types import GuardedFetch
from tests.cash.test_cash_checkpoint import ThreeCompanies
from tests.cash.workflows import test_small_cash_e2e
from tests.cash.workflows.test_intake_cash_execution import intake, settings

PIN = "a" * 64
NOW = datetime(2026, 12, 8, 3, tzinfo=UTC)
HISTORY = "2025-12-08"


class FixedTime(datetime):
    @classmethod
    def now(cls, tz: tzinfo | None = None) -> Self:
        return cls.fromtimestamp(NOW.timestamp(), tz)


def bound(**changes: object) -> IntakeExecution:
    options = {
        "max_api_requests": None,
        "max_web_requests": None,
        "max_companies": 2,
        "checkpoint": {},
        **changes,
    }
    return prepare_intake_execution(intake(), settings(**options), HISTORY, NOW)


def pinned_setup(
    monkeypatch: pytest.MonkeyPatch, path: Path, expected: IntakeExecution
) -> tuple[ThreeCompanies, UniverseSnapshot]:
    monkeypatch.setattr(test_small_cash_e2e, "datetime", FixedTime)
    monkeypatch.setattr(collection, "datetime", FixedTime)
    source = ThreeCompanies()
    roster = collect_universe(NOW, max_requests=4, fetch=source.fetch, clock=lambda: NOW)
    source.calls.clear()

    def pinned(
        checkpoint: Path, pin: str, plan: UniverseCashPlan, now: datetime
    ) -> UniverseSnapshot:
        assert (checkpoint, pin, plan) == (path, PIN, expected.plan)
        assert now >= NOW
        return roster

    monkeypatch.setattr(full_evaluation, "load_pinned_cash_roster", pinned)
    return source, roster


def test_parse_keeps_ordinary_envelope_and_removes_slice_before_intake() -> None:
    ordinary = '{ "intake": {"source":"현금"}, "execution": {}}'
    assert parse_cash_slice_config(ordinary) == (ordinary, None)
    extended = json.dumps(
        {
            **json.loads(ordinary),
            "slice": {"roster_sha256": PIN, "start_index": 0, "max_batches": 2},
        }
    )
    base, options = parse_cash_slice_config(extended)
    assert json.loads(base) == json.loads(ordinary)
    assert options == CashSliceOptions(PIN, 0, 2)


@pytest.mark.parametrize(
    "field,value",
    [
        ("roster_sha256", "a" * 63),
        ("roster_sha256", 100),
        ("start_index", True),
        ("start_index", -1),
        ("max_batches", 0),
        ("max_batches", 16),
        ("max_batches", 1.0),
    ],
)
def test_reject_slice_selector_outside_supported_range(field: str, value: object) -> None:
    selector = {"roster_sha256": PIN, "start_index": 0, "max_batches": 2, field: value}
    with pytest.raises(ValueError):
        parse_cash_slice_config(json.dumps({"intake": {}, "execution": {}, "slice": selector}))


def test_duplicate_nested_input_cannot_be_hidden_when_stripping_slice() -> None:
    raw = '{"intake": {}, "execution": {"setting": 1,"setting": 2}, "slice": {}}'
    with pytest.raises(ValueError, match="duplicate_execution_setting"):
        parse_cash_slice_config(raw)


def test_slice_uses_complete_one_window_lists_and_keeps_auditable_workbooks(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    checkpoint = tmp_path / "checkpoint.json"
    request = bound()
    source, _ = pinned_setup(monkeypatch, checkpoint, request)
    artifacts: dict[str, bytes] = {}
    stop = full_evaluation.run_cash_slice(
        request,
        CashSliceOptions(PIN, 0, 2),
        checkpoint,
        fetch=source.fetch,
        web=source.web,
        clock=lambda: NOW,
        save=artifacts.__setitem__,
    )
    assert stop is None
    report = json.loads(artifacts["slice.json"])
    assert report["status"] == "complete_slice"
    assert (report["start_index"], report["next_index"], report["requested_end"]) == (0, 3, 3)
    assert report["counts"] == {
        "document_match": 3,
        "document_non_match": 0,
        "needs_review": 0,
        "not_processed": 0,
    }
    assert report["processed_market_counts"] == {"Y": 1, "K": 1, "N": 1}
    assert report["api_requests"] == 6 and report["web_requests"] == 3
    assert [endpoint for endpoint, _ in source.calls] == ["list.json", "document.xml"] * 3
    assert all(
        params["bgn_de"] == "20251208" and params["end_de"] == "20261208"
        for endpoint, params in source.calls
        if endpoint == "list.json"
    )
    for batch, count in zip(report["batches"], (2, 1), strict=True):
        workbook = artifacts[batch["workbook_file"]]
        assert batch["workbook_sha256"] == hashlib.sha256(workbook).hexdigest()
        sheet = load_workbook(io.BytesIO(workbook)).worksheets[0]
        assert sheet.max_row == 2 + count


def test_provider_limit_stops_later_requests_and_preserves_only_completed_prefix(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    checkpoint = tmp_path / "checkpoint.json"
    request = bound()
    source, _ = pinned_setup(monkeypatch, checkpoint, request)
    artifacts: dict[str, bytes] = {}
    calls: list[tuple[str, dict[str, str]]] = []

    def stopped(endpoint: str, params: dict[str, str]) -> bytes:
        calls.append((endpoint, params))
        if endpoint == "list.json" and params["corp_code"] == "00000002":
            return b'{"status":"020"}'
        return source.fetch(endpoint, params)

    stop = full_evaluation.run_cash_slice(
        request,
        CashSliceOptions(PIN, 0, 2),
        checkpoint,
        fetch=stopped,
        web=source.web,
        clock=lambda: NOW,
        save=artifacts.__setitem__,
    )
    assert stop == "rate_limit"
    assert len(calls) == 3 and calls[-1][1]["corp_code"] == "00000002"
    report = json.loads(artifacts["slice.json"])
    assert report["status"] == "stopped_slice" and report["stop_reason"] == "rate_limit"
    assert report["next_index"] == 1 and report["requested_end"] == 3
    assert report["counts"]["not_processed"] == 2
    assert report["api_requests"] == 3 and report["web_requests"] == 1
    assert [entry["corp_code"] for entry in report["companies"]] == ["00000001"]
    assert len(report["batches"]) == 1
    assert report["batches"][0]["selected_codes"] == ["00000001", "00000002"]

    source.calls.clear()
    resumed: dict[str, bytes] = {}
    stop = full_evaluation.run_cash_slice(
        request,
        CashSliceOptions(PIN, report["next_index"], 2),
        checkpoint,
        fetch=source.fetch,
        web=source.web,
        clock=lambda: NOW,
        save=resumed.__setitem__,
    )
    assert stop is None
    companies_requested = [p["corp_code"] for e, p in source.calls if e == "list.json"]
    assert companies_requested == ["00000002", "00000003"]
    continued = json.loads(resumed["slice.json"])
    assert continued["status"] == "complete_slice" and continued["next_index"] == 3
    assert [e["corp_code"] for e in continued["companies"]] == companies_requested


@pytest.mark.parametrize("retry_after_deadline", [False, True])
def test_slice_counts_key_retries_and_rechecks_time_before_sending(
    retry_after_deadline: bool,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    checkpoint = tmp_path / "checkpoint.json"
    request = bound()
    source, _ = pinned_setup(monkeypatch, checkpoint, request)
    artifacts: dict[str, bytes] = {}
    clock = NOW

    def send(endpoint: str, params: dict[str, str], reserve: Callable[[], None]) -> bytes:
        nonlocal clock
        reserve()
        if not source.calls:
            # The quota response has already used the first attempt.
            source.calls.append((endpoint, dict(params)))
            if retry_after_deadline:
                clock += timedelta(minutes=49)
            reserve()
        return source.fetch(endpoint, params)

    stop = full_evaluation.run_cash_slice(
        request,
        CashSliceOptions(PIN, 0, 2),
        checkpoint,
        fetch=GuardedFetch(send),
        web=source.web,
        clock=lambda: clock,
        save=artifacts.__setitem__,
    )
    report = json.loads(artifacts["slice.json"])
    assert report["api_requests"] == len(source.calls)
    if retry_after_deadline:
        assert stop == "cash_slice_time_budget"
        assert report["api_requests"] == 1 and report["next_index"] == 0
    else:
        assert stop is None
        assert report["api_requests"] == 7 and report["next_index"] == 3
        assert source.calls[0] == source.calls[1]
        assert [batch["api_requests"] for batch in report["batches"]] == [5, 2]


def test_slice_rejects_a_result_after_a_missing_earlier_target(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _, roster = pinned_setup(monkeypatch, tmp_path / "checkpoint.json", bound())
    first, second, _ = roster.companies
    order = (first.corp_code, second.corp_code)
    outcomes = (
        CashSurveyEntry(first, skipped="provider_stopped"),
        CashSurveyEntry(second, failure="raw_source_requires_review"),
    )
    with pytest.raises(ValueError, match="noncontiguous_company_results"):
        full_evaluation._checked_prefix(order, outcomes, order)


@pytest.mark.parametrize(
    "minutes,reason",
    [
        (43, "cash_slice_time_budget"),
        (11 * 60 + 55, "cash_slice_execution_day_boundary"),
    ],
)
def test_next_group_respects_time_and_kst_boundaries(
    minutes: int,
    reason: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    checkpoint = tmp_path / "checkpoint.json"
    request = bound(max_companies=1)
    source, _ = pinned_setup(monkeypatch, checkpoint, request)
    artifacts: dict[str, bytes] = {}
    now = NOW

    def save(name: str, value: bytes) -> None:
        nonlocal now
        artifacts[name] = value
        if name == "slice.json" and json.loads(value)["processed_count"] == 1:
            now = NOW + timedelta(minutes=minutes)

    stop = full_evaluation.run_cash_slice(
        request,
        CashSliceOptions(PIN, 0, 2),
        checkpoint,
        fetch=source.fetch,
        web=source.web,
        clock=lambda: now,
        save=save,
    )
    assert stop == reason
    assert [e for e, _ in source.calls] == ["list.json", "document.xml"]
    report = json.loads(artifacts["slice.json"])
    assert report["next_index"] == 1 and report["status"] == "stopped_slice"
    assert report["counts"]["not_processed"] == 1


def test_bounded_cumulative_plan_is_rejected_before_read_or_network(tmp_path: Path) -> None:
    def forbidden(*args: object) -> bytes:
        pytest.fail("must reject the incompatible cumulative budget before network")

    outputs: dict[str, bytes] = {}
    with pytest.raises(ValueError, match="provider_budget"):
        full_evaluation.run_cash_slice(
            bound(max_api_requests=50),
            CashSliceOptions(PIN, 0, 1),
            tmp_path / "absent.json",
            fetch=forbidden,
            web=forbidden,
            clock=lambda: NOW,
            save=outputs.__setitem__,
        )
    assert outputs == {}


def test_runner_cli_reads_actual_pinned_roster_and_retains_raw_evidence(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(test_small_cash_e2e, "datetime", FixedTime)
    monkeypatch.setattr(collection, "datetime", FixedTime)
    source = ThreeCompanies()
    roster = collect_universe(NOW, max_requests=4, fetch=source.fetch, clock=lambda: NOW)
    source.calls.clear()
    root, output = tmp_path / "root", tmp_path / "slice"
    request = bound()
    with CashCheckpoint(root / "checkpoint", request.plan, clock=lambda: NOW) as checkpoint:
        checkpoint.save_universe(roster)
        pin = checkpoint.digest
    raw_config = {
        "intake": json.loads(intake()),
        "execution": json.loads(
            settings(max_api_requests=None, max_web_requests=None, max_companies=2, checkpoint={})
        ),
        "slice": {"roster_sha256": pin, "start_index": 0, "max_batches": 1},
    }
    for key, value in {
        "UNIVERSE_CASH_CONFIG": json.dumps(raw_config, ensure_ascii=False),
        "HISTORY_START": HISTORY,
        "REUSE_DIR": str(root),
        "OUTPUT_DIR": str(output),
        "DART_API_KEY": "d" * 40,
    }.items():
        monkeypatch.setenv(key, value)
    monkeypatch.setattr(universe_cash_runner, "_now", lambda: NOW + timedelta(seconds=1))
    monkeypatch.setattr(
        universe_cash_runner,
        "fetch_bytes",
        lambda endpoint, params, key: source.fetch(endpoint, params),
    )
    monkeypatch.setattr(universe_cash_runner, "fetch_dart_viewer", source.web)

    assert universe_cash_runner.main() == 0
    progress = json.loads((output / "progress.json").read_bytes())
    report = json.loads((output / "slice.json").read_bytes())
    assert report["next_index"] == 2 and report["remaining_after_index"] == 1
    assert (root / "checkpoint" / "checkpoint.json").exists()
    assert not (root / "checkpoint" / "consumed.json").exists()
    assert progress["status"] == "completed_cash_slice"
    assert len(progress["requests"]) == report["api_requests"] + report["web_requests"] == 6
    for call in progress["requests"]:
        raw = (output / call["file"]).read_bytes()
        assert hashlib.sha256(raw).hexdigest() == call["sha256"]
