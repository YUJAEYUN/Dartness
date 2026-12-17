"""Concurrency failure/ordering contracts, using synthetic loads without external requests."""

import threading
import time
from datetime import timedelta

import pytest

from dartness.companies.profile_pool import run_profiles
from dartness.companies.universe import collect_universe
from dartness.dart_smoke import CollectionError
from tests.companies.test_listed_universe import EXECUTED, NOW, FakeDart


def test_parallel_results_equal_sequential_even_when_completion_order_changes() -> None:
    baseline = collect_universe(EXECUTED, max_requests=4, fetch=FakeDart(), clock=lambda: NOW)
    dart = FakeDart()
    both_started = threading.Event()

    def fetch(endpoint: str, params: dict[str, str]) -> bytes:
        if endpoint == "company.json" and params["corp_code"] == "00000001":
            assert both_started.wait(3)
        elif endpoint == "company.json":
            both_started.set()
        return dart(endpoint, params)

    actual = collect_universe(
        EXECUTED, max_requests=4, fetch=fetch, clock=lambda: NOW, profile_workers=2
    )
    assert actual == baseline
    assert len(dart.calls) == 4
    assert [item[0] for item in actual.profile_sha256] == ["00000001", "00000002", "00000003"]


def test_four_workers_are_bounded_and_start_spacing_is_preserved() -> None:
    starts: list[float] = []
    lock = threading.Lock()
    all_started = threading.Event()
    active = 0
    peak = 0

    def load(code: str) -> str:
        nonlocal active, peak
        with lock:
            active += 1
            peak = max(peak, active)
            starts.append(time.monotonic())
            if len(starts) == 4:
                all_started.set()
        try:
            assert all_started.wait(3)
            return code
        finally:
            with lock:
                active -= 1

    assert run_profiles(("a", "b", "c", "d"), load, workers=4) == ("a", "b", "c", "d")
    assert peak == 4 and active == 0
    assert all(b - a >= 0.23 for a, b in zip(starts, starts[1:], strict=False))


def test_first_error_prevents_later_requests_without_retry() -> None:
    calls: list[str] = []

    def load(code: str) -> str:
        calls.append(code)
        raise CollectionError("rate_limit")

    with pytest.raises(CollectionError, match="rate_limit"):
        run_profiles(tuple(str(n) for n in range(30)), load, workers=4)
    assert calls == ["0"]


def test_running_peer_drains_before_error_returns() -> None:
    two_started = threading.Event()
    finished = threading.Event()
    calls: list[str] = []

    def load(code: str) -> str:
        calls.append(code)
        if code == "a":
            assert two_started.wait(3)
            raise CollectionError("network_error")
        two_started.set()
        # The first task's finally signals stop while this peer is still active.
        time.sleep(0.05)
        finished.set()
        return code

    with pytest.raises(CollectionError, match="network_error"):
        run_profiles(("a", "b", "c", "d", "e"), load, workers=2)
    assert calls == ["a", "b"] and finished.is_set()


def test_observation_failure_stops_before_profile_fetch() -> None:
    dart = FakeDart()
    moments = iter((NOW, NOW, NOW + timedelta(days=1)))
    with pytest.raises(CollectionError, match="universe_date_changed"):
        collect_universe(
            EXECUTED,
            max_requests=4,
            fetch=dart,
            clock=lambda: next(moments),
            profile_workers=2,
        )
    assert len(dart.calls) == 2


@pytest.mark.parametrize("workers", [0, 3, 5, True])
def test_unsupported_workers_rejected_before_io(workers: int) -> None:
    dart = FakeDart()
    with pytest.raises(ValueError, match="invalid_profile_workers"):
        collect_universe(EXECUTED, max_requests=4, fetch=dart, profile_workers=workers)
    assert not dart.calls


def test_parallel_budget_preflight_keeps_full_universe_requirement() -> None:
    dart = FakeDart()
    with pytest.raises(CollectionError, match="universe_request_budget"):
        collect_universe(EXECUTED, max_requests=3, fetch=dart, clock=lambda: NOW, profile_workers=4)
    assert len(dart.calls) == 1


def test_invalid_profile_aborts_collection_without_dropping_the_company() -> None:
    dart = FakeDart()
    dart.profiles["00000001"] = b'{"status":"020"}'
    with pytest.raises(CollectionError, match="rate_limit"):
        collect_universe(EXECUTED, max_requests=4, fetch=dart, clock=lambda: NOW, profile_workers=4)
    assert len(dart.calls) == 2
