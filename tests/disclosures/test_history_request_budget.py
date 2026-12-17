"""Synthetic twelve-month/page and saved-response guards; no live API calls."""

import json
from dataclasses import replace
from datetime import UTC, date, datetime, tzinfo
from pathlib import Path

import pytest

from dartness.cash import checkpoint
from dartness.cash.checkpoint import CashCheckpoint, CheckpointError
from dartness.cash.workflows.survey import CashSurveySources
from dartness.cash.workflows.universe import collect_universe_cash
from dartness.disclosures import bundle, collection, history
from dartness.disclosures.bundle import load_history
from dartness.disclosures.collection import collect_history
from dartness.disclosures.listing import ListRequest
from dartness.disclosures.responses import CollectionError
from dartness.disclosures.types import Fetch
from tests.cash.test_cash_checkpoint import ThreeCompanies

NOW = datetime(2026, 12, 4, 5, tzinfo=UTC)
EMPTY = b'{"status":"013"}'


class FixedTime:
    @staticmethod
    def now(tz: tzinfo | None = None) -> datetime:
        return NOW


def paged(calls: list[dict[str, str]], *, extra_page: bool = True) -> Fetch:
    def fetch(endpoint: str, params: dict[str, str]) -> bytes:
        assert endpoint == "list.json"
        calls.append(dict(params))
        if not extra_page or params["bgn_de"] != "20260101":
            return EMPTY
        page = int(params["page_no"])
        rows = [
            {
                "rcept_no": str(20260115000000 + i),
                "corp_code": "00000001",
                "corp_name": "합성 법인",
                "corp_cls": "Y",
                "stock_code": "100001",
                "report_nm": f"기타 공시{i}",
                "rcept_dt": "20260115",
                "flr_nm": "합성 법인",
                "rm": "",
            }
            for i in range(0 if page == 1 else 100, 100 if page == 1 else 101)
        ]
        return json.dumps(
            {
                "status": "000",
                "page_no": page,
                "page_count": 100,
                "total_count": 101,
                "total_page": 2,
                "list": rows,
            }
        ).encode()

    return fetch


def save(root: Path, manifest: dict[str, object], files: dict[str, bytes]) -> None:
    for name, payload in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(payload)
    (root / "manifest.json").write_text(json.dumps(manifest))


def test_twelve_months_and_extra_page_are_collected_loaded_and_replayed(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(collection, "datetime", FixedTime)
    calls: list[dict[str, str]] = []
    manifest, files = collect_history(
        paged(calls), ListRequest(date(2026, 1, 1), NOW.date(), "00000001"), max_requests=13
    )
    assert len(calls) == 13 and manifest["max_requests"] == 13
    assert calls[0]["bgn_de"] == "20260101" and calls[1]["page_no"] == "2"
    assert calls[-1]["end_de"] == "20261204"
    save(tmp_path, manifest, files)
    loaded, rows = load_history(tmp_path, NOW)
    assert loaded.max_requests == 13 and len(rows) == 101
    assert loaded.replay(NOW).requests == 13
    with pytest.raises(ValueError, match="responses_exceed_budget"):
        replace(loaded, max_requests=12).replay(NOW)
    with pytest.raises(ValueError, match="response_missing"):
        replace(loaded, responses=loaded.responses[:-1]).replay(NOW)


def test_twelve_is_not_enough_when_an_extra_page_is_present(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(collection, "datetime", FixedTime)
    calls: list[dict[str, str]] = []
    with pytest.raises(CollectionError, match="listing_request_budget"):
        collect_history(
            paged(calls), ListRequest(date(2026, 1, 1), NOW.date(), "00000001"), max_requests=12
        )
    assert len(calls) == 12


@pytest.mark.parametrize("limit", [True, 0, -1])
def test_invalid_history_budgets_fail_before_fetch(limit: int) -> None:
    calls: list[dict[str, str]] = []
    with pytest.raises(ValueError, match="history_budget"):
        collect_history(
            paged(calls), ListRequest(date(2026, 1, 1), NOW.date(), "00000001"), max_requests=limit
        )
    assert calls == []


def test_enlarged_histories_keep_bounded_memory_on_capture_replay_and_load(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(collection, "datetime", FixedTime)
    request = ListRequest(date(2026, 1, 1), NOW.date(), "00000001")
    calls: list[dict[str, str]] = []
    manifest, files = collect_history(paged(calls, extra_page=False), request, max_requests=13)
    save(tmp_path, manifest, files)
    original, _ = load_history(tmp_path, NOW)
    monkeypatch.setattr(collection, "MAX_HISTORY_BYTES", len(EMPTY) * 2)
    with pytest.raises(CollectionError, match="responses_too_large"):
        collect_history(paged([], extra_page=False), request, max_requests=13)
    monkeypatch.setattr(history, "MAX_HISTORY_BYTES", len(EMPTY) * 2)
    with pytest.raises(ValueError, match="responses_too_large"):
        original.replay(NOW)
    monkeypatch.setattr(bundle, "MAX_HISTORY_BYTES", len(EMPTY) * 2)
    with pytest.raises(ValueError, match="responses_too_large"):
        load_history(tmp_path, NOW)


class YearSources(ThreeCompanies):
    def fetch(self, endpoint: str, params: dict[str, str]) -> bytes:
        if endpoint == "list.json" and params["end_de"] != self.today.strftime("%Y%m%d"):
            self.calls.append((endpoint, dict(params)))
            return EMPTY
        return super().fetch(endpoint, params)


def test_universe_remaining_budget_and_checkpoint_replay_support_twelve_months(
    tmp_path: Path,
) -> None:
    source = YearSources()
    month = source.today.year * 12 + source.today.month - 1 - 11
    year, zero = divmod(month, 12)
    plan = replace(source.plan(), history_start=date(year, zero + 1, 1), max_api_requests=40)
    with CashCheckpoint(tmp_path / "parent", plan, clock=lambda: datetime.now(UTC)) as state:
        result = collect_universe_cash(plan, fetch=source.fetch, web=source.web, checkpoint=state)
        assert result.api_requests == 17 and result.survey.counts["document_match"] == 1
        saved = state.sources["00000001"]
        assert isinstance(saved, CashSurveySources)
        pin = state.digest
    with CashCheckpoint(
        tmp_path / "child",
        plan,
        clock=lambda: datetime.now(UTC),
        resume_from=tmp_path / "parent",
        expected_sha256=pin,
    ) as state:
        result = collect_universe_cash(plan, fetch=source.fetch, web=source.web, checkpoint=state)
        assert result.api_requests == 30 and result.survey.counts["document_match"] == 2
        saved = state.sources["00000001"]
        assert isinstance(saved, CashSurveySources)
        assert isinstance(saved.history, history.FilingHistory)
        assert saved.history.max_requests == 36


def test_impossible_history_window_fails_before_universe_fetch() -> None:
    source = YearSources()
    plan = replace(
        source.plan(),
        history_start=source.today.replace(year=source.today.year - 2),
        max_api_requests=20,
    )
    with pytest.raises(ValueError, match="history_windows_exceed_total"):
        collect_universe_cash(plan, fetch=source.fetch, web=source.web)
    assert source.calls == []


def test_checkpoint_rejects_excess_records_before_reading_blobs(
    tmp_path: Path,
) -> None:
    source = YearSources()
    with CashCheckpoint(
        tmp_path / "state", source.plan(), clock=lambda: datetime.now(UTC)
    ) as state:
        # Deliberately incomplete: the count guard must run before blob or timestamp parsing.
        data = {
            "request": {
                "start": source.plan().history_start.isoformat(),
                "end": source.today.isoformat(),
                "corp_code": "00000001",
                "corp_cls": "",
                "disclosure_type": "",
            },
            "max_requests": 1,
            "responses": [{}, {}],
        }
        with pytest.raises(CheckpointError, match="responses_exceed_budget"):
            state._load_source(data, datetime.now(UTC), tmp_path)


def test_checkpoint_stops_reading_when_history_bytes_exceed_limit(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    source = YearSources()
    month = source.today.year * 12 + source.today.month - 1 - 11
    year, zero = divmod(month, 12)
    plan = replace(source.plan(), history_start=date(year, zero + 1, 1), max_api_requests=40)
    with CashCheckpoint(tmp_path / "state", plan, clock=lambda: datetime.now(UTC)) as state:
        collect_universe_cash(plan, fetch=source.fetch, web=source.web, checkpoint=state)
        pin = state.digest
    monkeypatch.setattr(checkpoint, "MAX_HISTORY_BYTES", len(EMPTY) * 2)
    with pytest.raises(CheckpointError, match="responses_too_large"):
        with CashCheckpoint(
            tmp_path / "child",
            plan,
            clock=lambda: datetime.now(UTC),
            resume_from=tmp_path / "state",
            expected_sha256=pin,
        ):
            pass
