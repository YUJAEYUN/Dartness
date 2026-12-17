"""Exercise the real runner's shared capture and budget with synthetic concurrent providers."""

import json
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from dartness import universe_cash_runner as runner
from dartness.cash.workflows.universe import _Budget
from dartness.dart_smoke import CollectionError
from tests.cash.workflows.test_universe_cash import Sources
from tests.cash.workflows.test_universe_cash_runner import config


def test_shared_budget_counts_actual_attempts_and_keeps_limit() -> None:
    calls: list[str] = []
    lock = threading.Lock()

    def fetch(endpoint: str, params: dict[str, str]) -> bytes:
        with lock:
            calls.append(endpoint)
        return b'{"status":"000"}'

    budget = _Budget(fetch, lambda url: b"", 3, 1)

    def request(index: int) -> str:
        try:
            budget.api("company.json", {"corp_code": str(index)})
            return "sent"
        except CollectionError as error:
            return str(error)

    with ThreadPoolExecutor(max_workers=4) as executor:
        statuses = list(executor.map(request, range(16)))
    assert statuses.count("sent") == len(calls) == budget.api_calls == 3
    assert statuses.count("universe_cash_api_budget") == 13


def test_parallel_runner_exports_consistent_capture(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = Sources()
    target = tmp_path / "success"
    plan = config()
    plan["profile_workers"] = 4
    monkeypatch.setenv("DART_API_KEY", "A" * 40)
    monkeypatch.setenv("OUTPUT_DIR", str(target))
    monkeypatch.setenv("UNIVERSE_CASH_CONFIG", json.dumps(plan))
    monkeypatch.setenv("HISTORY_START", source.today.replace(day=1).isoformat())
    monkeypatch.setattr(
        runner, "fetch_bytes", lambda endpoint, params, key: source.fetch(endpoint, params)
    )
    monkeypatch.setattr(runner, "fetch_dart_viewer", source.web)
    assert runner.main() == 0
    progress = json.loads((target / "progress.json").read_text())
    report = json.loads((target / "report.json").read_text())
    assert progress["status"] == "completed_bounded_run"
    requests = progress["requests"]
    api = [r for r in requests if "endpoint" in r]
    assert len(api) == report["api_requests"]
    assert len(requests) - len(api) == report["web_requests"]
    assert all("sha256" in row for row in requests)
    profiles = [r for r in api if r["endpoint"] == "company.json"]
    assert len(profiles) == len({r["parameters"]["corp_code"] for r in profiles}) == 3
    assert all("file" not in r for r in profiles)
    assert report["survey"]["counts"]["not_processed"] == 2
    assert report["survey"]["all_values_verified"] is False


def test_parallel_failure_preserves_all_started_requests_and_no_complete_result(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = Sources()
    target = tmp_path / "failure"
    second = threading.Event()
    sent: list[str] = []
    plan = config()
    plan["profile_workers"] = 4

    def fetch(endpoint: str, params: dict[str, str], key: str) -> bytes:
        if endpoint == "company.json":
            code = params["corp_code"]
            sent.append(code)
            if code == "00000001":
                assert second.wait(3)
                raise CollectionError("network_error")
            second.set()
        return source.fetch(endpoint, params)

    monkeypatch.setattr(runner, "fetch_bytes", fetch)
    monkeypatch.setattr(runner, "fetch_dart_viewer", source.web)
    monkeypatch.setenv("DART_API_KEY", "A" * 40)
    monkeypatch.setenv("OUTPUT_DIR", str(target))
    monkeypatch.setenv("UNIVERSE_CASH_CONFIG", json.dumps(plan))
    monkeypatch.setenv("HISTORY_START", source.today.replace(day=1).isoformat())
    assert runner.main() == 1
    progress = json.loads((target / "progress.json").read_text())
    assert progress["status"] == "failed:network_error"
    profiles = [r for r in progress["requests"] if r["endpoint"] == "company.json"]
    assert len(profiles) == len(sent) == 2
    assert sorted(r["parameters"]["corp_code"] for r in profiles) == sorted(sent)
    assert sum("failure" in r for r in profiles) == 1
    assert sum("sha256" in r for r in profiles) == 1
    assert not (target / "report.json").exists()


@pytest.mark.parametrize("workers", [0, 3, 8, True, "4"])
def test_invalid_worker_configuration_is_rejected(workers: object) -> None:
    plan = config()
    plan["profile_workers"] = workers
    with pytest.raises(ValueError, match="invalid_profile_workers"):
        runner.parse_plan(json.dumps(plan), "2026-11-01")
