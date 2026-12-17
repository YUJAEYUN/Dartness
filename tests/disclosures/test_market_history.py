"""Synthetic market pages with independent expected issuer rows for raw replay."""

import hashlib
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta

import pytest

from dartness.disclosures.listing import ListRequest, collect_list
from dartness.disclosures.market_history import MarketFilingHistory, collect_market_history
from dartness.disclosures.responses import CollectionError
from dartness.disclosures.types import Disclosure
from tests.disclosures.test_disclosure_list import page, row

COMPANY = "00123456"
NO_FILINGS = "00654321"
REQUEST = ListRequest(date(2026, 1, 31), date(2026, 2, 2))
NOW = datetime(2026, 2, 1, 15, tzinfo=UTC)  # February 2 in Korea.

ORIGINAL = row(1, filed="20260131") | {
    "corp_cls": "E",
    "report_nm": "사업보고서 (2025.12)",
    "rm": "정",
}
AD_HOC = row(101, filed="20260131") | {"corp_cls": "E", "report_nm": "주요사항보고서", "rm": ""}
CORRECTION = row(2, filed="20260202") | {
    "corp_cls": "K",
    "report_nm": "[기재정정]사업보고서 (2025.12)",
    "rm": "",
}


class FixtureMarket:
    def __init__(self) -> None:
        unrelated = [row(i, filed="20260131") | {"corp_code": "00987654"} for i in range(2, 101)]
        self.pages = {
            ("20260131", "1"): page([ORIGINAL, *unrelated], total=101),
            ("20260131", "2"): page([AD_HOC], number=2, total=101),
            ("20260201", "1"): page([CORRECTION]),
        }
        self.calls: list[dict[str, str]] = []

    def __call__(self, endpoint: str, params: dict[str, str]) -> bytes:
        assert endpoint == "list.json"
        assert set(params) == {
            "bgn_de",
            "end_de",
            "page_no",
            "page_count",
            "sort",
            "sort_mth",
            "last_reprt_at",
        }
        assert params["last_reprt_at"] == "N"
        self.calls.append(params.copy())
        return self.pages[params["bgn_de"], params["page_no"]]


@pytest.fixture
def market() -> MarketFilingHistory:
    return collect_market_history(FixtureMarket(), REQUEST, max_requests=5, clock=lambda: NOW)


def test_collects_all_windows_and_pages_and_matches_independent_issuer_evidence() -> None:
    fetch = FixtureMarket()
    market = collect_market_history(fetch, REQUEST, max_requests=3, clock=lambda: NOW)
    assert market.requests == len(fetch.calls) == 3
    assert [(p["bgn_de"], p["end_de"], p["page_no"]) for p in fetch.calls] == [
        ("20260131", "20260131", "1"),
        ("20260131", "20260131", "2"),
        ("20260201", "20260202", "1"),
    ]

    company = market.for_company(COMPANY)
    projection = company.replay(NOW)
    assert company.request == ListRequest(REQUEST.start, REQUEST.end, COMPANY)
    assert projection.items == (
        Disclosure(
            "20260131000001",
            COMPANY,
            "합성 사례",
            "E",
            "123456",
            "사업보고서 (2025.12)",
            date(2026, 1, 31),
            "제출인",
            "정",
        ),
        Disclosure(
            "20260131000101",
            COMPANY,
            "합성 사례",
            "E",
            "123456",
            "주요사항보고서",
            date(2026, 1, 31),
            "제출인",
            "",
        ),
        Disclosure(
            "20260202000002",
            COMPANY,
            "합성 사례",
            "K",
            "123456",
            "[기재정정]사업보고서 (2025.12)",
            date(2026, 2, 2),
            "제출인",
            "",
        ),
    )
    assert projection.requests == 0

    def direct(endpoint: str, params: dict[str, str]) -> bytes:
        assert endpoint == "list.json" and params["corp_code"] == COMPANY
        if params["bgn_de"] == "20260131":
            return page([ORIGINAL, AD_HOC])
        return page([CORRECTION])

    assert collect_list(company.request, max_requests=2, fetch=direct).items == projection.items
    assert market.for_company(NO_FILINGS).replay(NOW).items == ()
    assert market.for_company("00987654").replay(NOW).items

    manifest = market.to_dict()
    assert manifest["request_count"] == 3 and manifest["sha256"] == market.sha256
    records = manifest["responses"]
    assert isinstance(records, list)
    assert [r["parameters"] for r in records] == fetch.calls
    assert [r["response_sha256"] for r in records] == [
        hashlib.sha256(payload).hexdigest() for payload in fetch.pages.values()
    ]
    assert company.to_dict()["market_history_sha256"] == market.sha256
    assert "responses" not in company.to_dict()


def test_projection_never_replays_the_whole_capture(
    market: MarketFilingHistory, monkeypatch: pytest.MonkeyPatch
) -> None:
    def unexpected(*args: object, **kwargs: object) -> None:
        pytest.fail("The shared pages must already be checked and indexed")

    monkeypatch.setattr("dartness.disclosures.market_history._replay_pages", unexpected)
    rows = market.for_company(COMPANY).replay(NOW).items
    for index in range(50):
        assert market.for_company(f"008{index:05d}").replay(NOW).items == ()
        assert market.for_company(COMPANY).replay(NOW).items is rows


@pytest.mark.parametrize(
    "filtered_request",
    [
        replace(REQUEST, corp_code=COMPANY),
        replace(REQUEST, corp_cls="K"),
        replace(REQUEST, disclosure_type="A"),
    ],
)
def test_rejects_every_filter_before_transport_and_on_restore(
    market: MarketFilingHistory, filtered_request: ListRequest
) -> None:
    fetch = FixtureMarket()
    with pytest.raises(ValueError, match="all_type_market_history_required"):
        collect_market_history(fetch, filtered_request, max_requests=3, clock=lambda: NOW)
    assert fetch.calls == []
    with pytest.raises(ValueError, match="all_type_market_history_required"):
        replace(market, request=filtered_request)


def test_stored_pages_refuse_missing_extra_reordered_and_unbound_raw_bytes(
    market: MarketFilingHistory,
) -> None:
    first, second, third = market.responses
    cases = (
        ((first, second), "history_response_missing"),
        ((first, second, third, third), "unexpected_history_response"),
        ((second, first, third), "history_response_mismatch"),
        (
            (replace(first, parameters=first.parameters + (("corp_cls", "E"),)), second, third),
            "history_response_mismatch",
        ),
        (
            (first, replace(second, payload=second.payload + b" "), third),
            "history_response_mismatch",
        ),
    )
    for pages, error in cases:
        with pytest.raises(ValueError, match=error):
            replace(market, responses=pages)

    wrong_date = page([row(2, filed="20260203")])
    changed = replace(third, payload=wrong_date, sha256=hashlib.sha256(wrong_date).hexdigest())
    with pytest.raises(CollectionError, match="listing_scope_mismatch"):
        replace(market, responses=(first, second, changed))


def test_aggregate_limits_stop_without_exposing_partial_projections(
    market: MarketFilingHistory, monkeypatch: pytest.MonkeyPatch
) -> None:
    fetch = FixtureMarket()
    with pytest.raises(CollectionError, match="listing_request_budget"):
        collect_market_history(fetch, REQUEST, max_requests=2, clock=lambda: NOW)
    assert len(fetch.calls) == 2

    monkeypatch.setattr("dartness.disclosures.market_history.MAX_HISTORY_BYTES", 8)
    fetch = FixtureMarket()
    with pytest.raises(CollectionError, match="history_responses_too_large"):
        collect_market_history(fetch, REQUEST, max_requests=3, clock=lambda: NOW)
    assert len(fetch.calls) == 1
    with pytest.raises(ValueError, match="history_responses_too_large"):
        replace(market)


def test_provider_stop_propagates_and_stops_requests() -> None:
    fetch = FixtureMarket()
    fetch.pages["20260131", "2"] = b'{"status":"020","message":"private upstream message"}'
    with pytest.raises(CollectionError, match="^rate_limit$"):
        collect_market_history(fetch, REQUEST, max_requests=5, clock=lambda: NOW)
    assert len(fetch.calls) == 2


def test_same_korean_day_and_observation_order_required(market: MarketFilingHistory) -> None:
    fetch = FixtureMarket()
    tomorrow = NOW + timedelta(days=1)
    times = iter((NOW, NOW, tomorrow))
    with pytest.raises(ValueError, match="history_execution_day_required"):
        collect_market_history(fetch, REQUEST, max_requests=5, clock=lambda: next(times))
    assert len(fetch.calls) == 1

    before_capture = NOW - timedelta(days=1)
    with pytest.raises(ValueError, match="history_execution_day_required"):
        replace(market, started_at=before_capture)
    with pytest.raises(ValueError, match="history_execution_day_required"):
        replace(market, collected_at=tomorrow)
    with pytest.raises(ValueError, match="aware_history_times_required"):
        replace(market, collected_at=NOW.replace(tzinfo=None))
    earlier_same_day = NOW + timedelta(seconds=1)
    with pytest.raises(ValueError, match="history_observation_time_mismatch"):
        replace(market, started_at=earlier_same_day)

    with pytest.raises(ValueError, match="history_execution_day_required"):
        market.for_company(COMPANY).replay(tomorrow)
    later_market = replace(market, collected_at=NOW + timedelta(seconds=20))
    with pytest.raises(ValueError, match="history_observation_time_mismatch"):
        later_market.for_company(COMPANY).replay(NOW)
