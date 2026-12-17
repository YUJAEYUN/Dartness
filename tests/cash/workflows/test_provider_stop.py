"""Provider stop and nullable execution limits; synthetic, no real quota consumption."""

import json
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

import pytest

from dartness.cash.checkpoint import CashCheckpoint
from dartness.cash.workflows.universe import collect_universe_cash
from dartness.disclosures.bundle import load_history
from dartness.disclosures.collection import collect_history
from dartness.disclosures.listing import ListRequest
from dartness.disclosures.responses import CollectionError, ProviderStopped
from dartness.disclosures.types import GuardedFetch
from tests.cash.test_cash_checkpoint import ThreeCompanies
from tests.cash.workflows.test_intake_cash_execution import covered_fetch, prepared, settings


def now() -> datetime:
    return datetime.now(UTC)


@pytest.mark.parametrize("api,web", [(None, None), (40000, 10000), (5001, 101)])
def test_explicit_null_or_larger_caller_budget_reaches_collection(
    api: int | None, web: int | None
) -> None:
    source = ThreeCompanies()
    bound = prepared(source, control=settings(max_api_requests=api, max_web_requests=web))
    assert bound.plan.max_api_requests == api and bound.plan.max_web_requests == web
    result = collect_universe_cash(bound.plan, fetch=covered_fetch(source), web=source.web)
    assert result.api_requests == 18 and result.survey.counts["document_match"] == 1


@pytest.mark.parametrize("field", ["max_api_requests", "max_web_requests"])
@pytest.mark.parametrize("value", [True, 0, -1, "40000", 1.5])
def test_invalid_limit_types_and_nonpositive_values_stay_rejected(
    field: str, value: object
) -> None:
    source = ThreeCompanies()
    with pytest.raises(ValueError):
        prepared(source, control=settings(**{field: value}))


@pytest.mark.parametrize(
    "code,reason",
    [
        ("020", "rate_limit"),
        ("010", "authentication"),
        ("011", "authentication"),
        ("012", "ip_restricted"),
        ("800", "maintenance"),
        ("901", "authentication"),
        ("900", "api_error"),
    ],
)
def test_provider_error_stops_future_companies_and_preserves_completed_native_value(
    code: str, reason: str
) -> None:
    source = ThreeCompanies()
    plan = replace(source.plan(), max_companies=3, max_api_requests=None, max_web_requests=None)

    def fetch(endpoint: str, params: dict[str, str]) -> bytes:
        if endpoint == "list.json" and params["corp_code"] == "00000002":
            source.calls.append((endpoint, dict(params)))
            return json.dumps(
                {"status": code, "message": "upstream message is not the reason"}
            ).encode()
        return source.fetch(endpoint, params)

    result = collect_universe_cash(plan, fetch=fetch, web=source.web)
    assert result.stop_reason == reason and result.api_requests == 7
    assert result.survey.counts == {
        "document_match": 1,
        "document_non_match": 0,
        "needs_review": 0,
        "not_processed": 2,
    }
    assert result.survey.all_targets_processed is False
    assert not any(e == "list.json" and p["corp_code"] == "00000003" for e, p in source.calls)
    assert result.to_dict()["stop_reason"] == reason


def test_xml_limit_response_from_document_stops_without_reading_next_company() -> None:
    source = ThreeCompanies()
    plan = replace(source.plan(), max_companies=3, max_api_requests=None, max_web_requests=None)

    def fetch(endpoint: str, params: dict[str, str]) -> bytes:
        if endpoint == "document.xml":
            return b'<?xml version="1.0"?><result><status>020</status></result>'
        return source.fetch(endpoint, params)

    result = collect_universe_cash(plan, fetch=fetch, web=source.web)
    assert result.stop_reason == "rate_limit" and result.api_requests == 6
    assert result.survey.counts["not_processed"] == 3
    assert source.web_calls == []


def test_partial_stop_is_saved_and_manual_resume_keeps_cumulative_calls(tmp_path: Path) -> None:
    source = ThreeCompanies()
    plan = replace(source.plan(), max_companies=3, max_api_requests=None, max_web_requests=None)

    def fetch(endpoint: str, params: dict[str, str]) -> bytes:
        if endpoint == "list.json" and params["corp_code"] == "00000002":
            return b'{"status":"020"}'
        return source.fetch(endpoint, params)

    with CashCheckpoint(tmp_path / "parent", plan, clock=now) as state:
        first = collect_universe_cash(plan, fetch=fetch, web=source.web, checkpoint=state)
        assert first.stop_reason == "rate_limit" and state.api_reserved == 7
        assert len(state.sources) == 1
        record = state.audit()["last_provider_stop"]
        assert isinstance(record, dict) and record["reason"] == "rate_limit"
        pin = state.digest
    with CashCheckpoint(
        tmp_path / "child", plan, clock=now, resume_from=tmp_path / "parent", expected_sha256=pin
    ) as state:
        result = collect_universe_cash(plan, fetch=source.fetch, web=source.web, checkpoint=state)
        assert result.stop_reason is None and result.survey.counts["document_match"] == 3
        assert result.api_requests == 11 and state.api_reserved == 11


@pytest.mark.parametrize("limit", [5, 7])
def test_rotated_attempts_reserve_checkpoint_and_respect_total_cap(
    tmp_path: Path, limit: int
) -> None:
    source = ThreeCompanies()
    plan = replace(source.plan(), max_api_requests=limit)

    def send(endpoint: str, params: dict[str, str], reserve: Callable[[], None]) -> bytes:
        reserve()
        if endpoint == "list.json":
            # The first key received a quota response. The adapter asks to send again.
            source.calls.append((endpoint, dict(params)))
            reserve()
        return source.fetch(endpoint, params)

    with CashCheckpoint(tmp_path / "checkpoint", plan, clock=now) as state:
        result = collect_universe_cash(
            plan, fetch=GuardedFetch(send), web=source.web, checkpoint=state
        )
        assert result.api_requests == state.api_reserved == len(source.calls) == limit
        assert result.stop_reason is None
        assert state.audit()["last_provider_stop"] is None

    listings = [params for endpoint, params in source.calls if endpoint == "list.json"]
    if limit == 5:
        assert len(listings) == 1
        assert result.survey.entries[0].reason == "universe_cash_api_budget"
    else:
        assert len(listings) == 2 and listings[0] == listings[1]
        assert result.survey.counts["document_match"] == 1


def test_financial_api_stop_keeps_first_verified_result_and_no_third_request() -> None:
    source = ThreeCompanies()
    plan = replace(
        source.plan(),
        max_companies=3,
        max_api_requests=None,
        max_web_requests=None,
        financial_api_business_year=str(source.today.year - 1),
    )
    financial = []

    def fetch(endpoint: str, params: dict[str, str]) -> bytes:
        if endpoint == "fnlttSinglAcntAll.json":
            financial.append(params["corp_code"])
            if params["corp_code"] == "00000002":
                return b'{"status":"020"}'
        return source.fetch(endpoint, params)

    result = collect_universe_cash(plan, fetch=fetch, web=source.web)
    assert financial == ["00000001", "00000002"]
    assert result.stop_reason == "rate_limit"
    assert (
        result.survey.counts["document_match"] == 1 and result.survey.counts["not_processed"] == 2
    )


@pytest.mark.parametrize("reason", ["http_error", "network_error"])
def test_transport_error_is_not_misreported_as_quota(reason: str) -> None:
    source = ThreeCompanies()

    def fetch(endpoint: str, params: dict[str, str]) -> bytes:
        raise CollectionError(reason)

    with pytest.raises(ProviderStopped, match=reason):
        collect_universe_cash(
            replace(source.plan(), max_api_requests=None, max_web_requests=None),
            fetch=fetch,
            web=source.web,
        )
    assert source.calls == []


def test_null_history_limit_roundtrips_and_default_ten_is_preserved(tmp_path: Path) -> None:
    source = ThreeCompanies()
    req = ListRequest(source.today.replace(day=1), source.today, "00000001")
    manifest, files = collect_history(lambda e, p: b'{"status":"013"}', req, max_requests=None)
    for name, payload in files.items():
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(payload)
    (tmp_path / "manifest.json").write_text(json.dumps(manifest))
    history, rows = load_history(tmp_path, now())
    assert history.max_requests is None and rows == ()
    assert history.replay(now()).requests == 1
    default, _ = collect_history(lambda e, p: b'{"status":"013"}', req)
    assert "max_requests" not in default


@pytest.mark.parametrize("encoding", ["utf-8-sig", "utf-16", "utf-32"])
@pytest.mark.parametrize("endpoint", ["list.json", "document.xml"])
def test_bom_error_envelopes_cannot_bypass_run_stop(encoding: str, endpoint: str) -> None:
    source = ThreeCompanies()
    text = (
        '{"status":"020"}'
        if endpoint.endswith(".json")
        else '<?xml version="1.0"?><result><status>020</status></result>'
    )

    def fetch(name: str, params: dict[str, str]) -> bytes:
        if name == endpoint:
            return text.encode(encoding)
        return source.fetch(name, params)

    result = collect_universe_cash(
        replace(source.plan(), max_companies=3, max_api_requests=None, max_web_requests=None),
        fetch=fetch,
        web=source.web,
    )
    assert result.stop_reason == "rate_limit" and result.survey.counts["not_processed"] == 3
    assert not any(e == "list.json" and p["corp_code"] == "00000002" for e, p in source.calls)


def test_provider_no_data_is_not_a_global_stop() -> None:
    source = ThreeCompanies()

    def fetch(endpoint: str, params: dict[str, str]) -> bytes:
        if endpoint == "list.json" and params["corp_code"] == "00000001":
            return b'{"status":"013"}'
        return source.fetch(endpoint, params)

    result = collect_universe_cash(
        replace(source.plan(), max_companies=3, max_api_requests=None, max_web_requests=None),
        fetch=fetch,
        web=source.web,
    )
    assert result.stop_reason is None and result.survey.counts["document_match"] == 2


@pytest.mark.parametrize("reason", ["viewer_transport_error", "viewer_rate_limit"])
def test_viewer_transport_stop_does_not_request_later_companies(reason: str) -> None:
    source = ThreeCompanies()

    def web(url: str) -> bytes:
        raise ValueError(reason)

    result = collect_universe_cash(
        replace(source.plan(), max_companies=3, max_api_requests=None, max_web_requests=None),
        fetch=source.fetch,
        web=web,
    )
    assert result.stop_reason == reason and result.survey.counts["not_processed"] == 3


@pytest.mark.parametrize("backup", [False, True])
def test_runner_records_quota_and_continues_only_with_a_backup(
    backup: bool, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from dartness import universe_cash_runner as runner
    from tests.cash.workflows.test_universe_cash_runner import config

    source = ThreeCompanies()
    data = config()
    data.update(
        max_api_requests=None,
        max_web_requests=None,
        max_companies=3,
        target_codes=["00000001", "00000002", "00000003"],
    )
    primary, secondary = "A" * 40, "B" * 40
    api_calls: list[tuple[str, dict[str, str], str]] = []

    def fetch(endpoint: str, params: dict[str, str], key: str) -> bytes:
        api_calls.append((endpoint, dict(params), key))
        if endpoint == "list.json" and key == primary:
            return json.dumps({"status": "020", "message": f"diagnostic {secondary}"}).encode()
        return source.fetch(endpoint, params)

    target = tmp_path / "output"
    monkeypatch.setattr(runner, "fetch_bytes", fetch)
    monkeypatch.setattr(runner, "fetch_dart_viewer", source.web)
    monkeypatch.setenv("DART_API_KEY", primary)
    monkeypatch.setenv("DART_API_KEY_2", secondary if backup else "")
    monkeypatch.setenv("DART_API_KEY_3", "")
    monkeypatch.setenv("UNIVERSE_CASH_CONFIG", json.dumps(data))
    monkeypatch.setenv("OUTPUT_DIR", str(target))
    monkeypatch.setenv("HISTORY_START", source.today.replace(day=1).isoformat())
    assert runner.main() == (0 if backup else 2)
    report = json.loads((target / "report.json").read_text())
    progress = json.loads((target / "progress.json").read_text())
    (quota,) = [item for item in progress["requests"] if item.get("failure") == "rate_limit"]
    assert "file" not in quota
    assert report["api_requests"] == len(api_calls)
    assert all(secondary.encode() not in path.read_bytes() for path in target.rglob("*.json"))
    if backup:
        quota_index = next(
            i
            for i, (name, _, key) in enumerate(api_calls)
            if name == "list.json" and key == primary
        )
        assert api_calls[quota_index + 1] == (*api_calls[quota_index][:2], secondary)
        assert all(key == secondary for _, _, key in api_calls[quota_index + 1 :])
        assert report["survey"]["all_targets_processed"] is True
        assert progress["status"] == "completed_bounded_run"
    else:
        assert report["stop_reason"] == "rate_limit"
        assert report["survey"]["counts"]["not_processed"] == 3
        assert progress["status"] == "stopped:rate_limit"
    assert (target / "matches.xlsx").exists()


def test_incomplete_universe_stop_does_not_export_a_complete_report(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from dartness import universe_cash_runner as runner
    from tests.cash.workflows.test_universe_cash_runner import config

    source = ThreeCompanies()
    data = config()
    data.update(max_api_requests=None, max_web_requests=None)

    def fetch(endpoint: str, params: dict[str, str], key: str) -> bytes:
        if endpoint == "company.json":
            return b'{"status":"010"}'
        return source.fetch(endpoint, params)

    target = tmp_path / "output"
    monkeypatch.setattr(runner, "fetch_bytes", fetch)
    monkeypatch.setenv("DART_API_KEY", "A" * 40)
    monkeypatch.setenv("UNIVERSE_CASH_CONFIG", json.dumps(data))
    monkeypatch.setenv("OUTPUT_DIR", str(target))
    monkeypatch.setenv("HISTORY_START", source.today.replace(day=1).isoformat())
    assert runner.main() == 1
    assert not (target / "report.json").exists() and not (target / "matches.xlsx").exists()
    progress = json.loads((target / "progress.json").read_text())
    assert progress["status"] == "failed:authentication"


def test_no_data_exception_from_financial_fetch_keeps_native_fallback() -> None:
    source = ThreeCompanies()
    plan = replace(
        source.plan(),
        max_companies=3,
        max_api_requests=None,
        max_web_requests=None,
        financial_api_business_year=str(source.today.year - 1),
    )

    def fetch(endpoint: str, params: dict[str, str]) -> bytes:
        if endpoint == "fnlttSinglAcntAll.json":
            raise CollectionError("no_data")
        return source.fetch(endpoint, params)

    result = collect_universe_cash(plan, fetch=fetch, web=source.web)
    assert result.stop_reason is None and result.survey.counts["document_match"] == 3


def test_table_transport_stop_at_explicit_api_limit_keeps_remaining_unprocessed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from dartness.cash.workflows import universe

    source = ThreeCompanies()
    monkeypatch.setattr(
        universe,
        "cash_statement_viewer_url",
        lambda *args, **kwargs: "https://dart.fss.or.kr/report/viewer.do",
    )

    def web(url: str) -> bytes:
        if "/report/viewer.do" in url:
            raise ValueError("viewer_transport_error")
        return source.web(url)

    result = collect_universe_cash(
        replace(source.plan(), max_companies=3, max_api_requests=6, max_web_requests=None),
        fetch=source.fetch,
        web=web,
    )
    assert result.stop_reason == "viewer_transport_error" and result.api_requests == 6
    assert result.survey.counts["document_match"] == 1
    assert result.survey.counts["not_processed"] == 2 and result.survey.counts["needs_review"] == 0
