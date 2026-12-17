"""Synthetic OpenDART pages for a complete one-company submission range."""

import hashlib
import json
from dataclasses import replace
from datetime import UTC, date, datetime, tzinfo
from pathlib import Path

import pytest

from dartness.disclosures import bundle, collection, history
from dartness.disclosures.bundle import load_history, load_saved_list
from dartness.disclosures.collection import collect_history
from dartness.disclosures.listing import ListRequest, collect_list
from dartness.disclosures.responses import CollectionError
from tests.disclosures.test_disclosure_list import page, row

NOW = datetime(2026, 12, 8, 2, tzinfo=UTC)
COMPANY = "00123456"
REQUEST = ListRequest(date(2025, 12, 8), date(2026, 12, 8), COMPANY)
ORIGINAL = row(1, filed="20251208") | {"report_nm": "사업보고서 (2025.11)", "rm": "정"}
CORRECTION = row(2, filed="20261208") | {"report_nm": "[기재정정]사업보고서 (2025.11)", "rm": ""}
MIDDLE = tuple(
    row(i, filed="20260521") | {"report_nm": "주요사항보고서", "rm": ""} for i in range(1, 100)
)
ROWS = (ORIGINAL, *MIDDLE, CORRECTION)
EMPTY = b'{"status":"013"}'


class FixedTime:
    @staticmethod
    def now(tz: tzinfo | None = None) -> datetime:
        return NOW


class FixtureListing:
    def __init__(self) -> None:
        self.calls: list[dict[str, str]] = []

    def __call__(self, endpoint: str, params: dict[str, str]) -> bytes:
        assert endpoint == "list.json" and params["corp_code"] == COMPANY
        assert params["last_reprt_at"] == "N" and params["page_count"] == "100"
        assert not {"corp_cls", "pblntf_ty"} & params.keys()
        self.calls.append(dict(params))
        selected = [r for r in ROWS if params["bgn_de"] <= str(r["rcept_dt"]) <= params["end_de"]]
        number = int(params["page_no"])
        return (
            page(selected[100 * (number - 1) : 100 * number], number=number, total=len(selected))
            if selected
            else EMPTY
        )


def test_explicit_full_range_collects_every_page_with_the_same_scope() -> None:
    fetch = FixtureListing()
    result = collect_list(replace(REQUEST, full_period=True), max_requests=2, fetch=fetch)
    assert result.requests == 2
    assert [(p["bgn_de"], p["end_de"], p["page_no"]) for p in fetch.calls] == [
        ("20251208", "20261208", "1"),
        ("20251208", "20261208", "2"),
    ]
    assert len(result.items) == 101
    assert result.items[0].receipt == "20251208000001" and result.items[0].remarks == "정"
    assert result.items[-1].receipt == "20261208000002"
    assert result.items[-1].report_name == "[기재정정]사업보고서 (2025.11)"
    legacy = collect_list(REQUEST, max_requests=13, fetch=FixtureListing())
    assert legacy.requests == 13 and legacy.items == result.items


@pytest.mark.parametrize(
    "filtered_request",
    [
        replace(REQUEST, corp_code=""),
        replace(REQUEST, corp_cls="K"),
        replace(REQUEST, disclosure_type="A"),
    ],
)
def test_full_range_cannot_be_market_or_type_filtered(filtered_request: ListRequest) -> None:
    with pytest.raises(ValueError, match="full_period_requires_one_company_all_types"):
        replace(filtered_request, full_period=True)


def test_one_request_budget_never_returns_the_first_page_as_complete() -> None:
    fetch = FixtureListing()
    with pytest.raises(CollectionError, match="listing_request_budget"):
        collect_history(fetch, replace(REQUEST, full_period=True), max_requests=1)
    assert len(fetch.calls) == 1


@pytest.mark.parametrize(
    "second_page,error",
    [
        (page([ORIGINAL], number=2, total=101), "duplicate_or_missing_listing"),
        (
            page([CORRECTION | {"rcept_dt": "20261209"}], number=2, total=101),
            "listing_scope_mismatch",
        ),
        (
            page([CORRECTION | {"corp_code": "00987654"}], number=2, total=101),
            "listing_scope_mismatch",
        ),
        (page([ORIGINAL, CORRECTION], number=2, total=102), "listing_changed_during_collection"),
        (b'{"status":"020","message":"upstream detail"}', "^rate_limit$"),
    ],
)
def test_requested_pages_keep_existing_scope_and_provider_guards(
    second_page: bytes, error: str
) -> None:
    def fetch(endpoint: str, params: dict[str, str]) -> bytes:
        return page([*ROWS[:100]], total=101) if params["page_no"] == "1" else second_page

    with pytest.raises(CollectionError, match=error):
        collect_list(replace(REQUEST, full_period=True), max_requests=2, fetch=fetch)


def test_full_range_manifest_round_trip_and_legacy_shape(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(collection, "datetime", FixedTime)
    manifest, files = collect_history(
        FixtureListing(), replace(REQUEST, full_period=True), max_requests=20
    )
    path = tmp_path / "manifest.json"
    path.write_text(json.dumps(manifest))
    for name, payload in files.items():
        target = tmp_path / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(payload)

    restored, rows = load_history(tmp_path, NOW)
    assert restored.request.full_period and restored.replay(NOW).requests == 2
    assert restored.to_dict()["full_period"] is True
    assert load_saved_list(path) == rows
    assert (
        restored.responses[1].sha256
        == hashlib.sha256(files["history/response-02.json"]).hexdigest()
    )

    bad = restored.responses[1]
    with pytest.raises(ValueError, match="history_response_mismatch"):
        replace(
            restored, responses=(restored.responses[0], replace(bad, payload=bad.payload + b" "))
        ).replay(NOW)
    with pytest.raises(ValueError, match="history_response_missing"):
        replace(restored, responses=restored.responses[:1]).replay(NOW)

    scope = manifest["request"]
    assert isinstance(scope, dict) and scope.pop("full_period") is True
    path.write_text(json.dumps(manifest))
    with pytest.raises(ValueError, match="history_response_mismatch"):
        load_history(tmp_path, NOW)
    scope["full_period"] = 1
    path.write_text(json.dumps(manifest))
    with pytest.raises(ValueError, match="full_period_must_be_boolean"):
        load_saved_list(path)

    legacy_manifest, _ = collect_history(FixtureListing(), REQUEST, max_requests=20)
    legacy_scope = legacy_manifest["request"]
    assert isinstance(legacy_scope, dict) and "full_period" not in legacy_scope
    assert "full_period" not in replace(restored, request=REQUEST).to_dict()


def test_small_full_range_budgets_still_bound_raw_payload_size(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(collection, "datetime", FixedTime)
    request = replace(REQUEST, full_period=True)
    manifest, files = collect_history(lambda endpoint, params: EMPTY, request, max_requests=1)
    path = tmp_path / "manifest.json"
    path.write_text(json.dumps(manifest))
    response = tmp_path / "history/response-01.json"
    response.parent.mkdir()
    response.write_bytes(files["history/response-01.json"])
    restored, rows = load_history(tmp_path, NOW)
    assert rows == () and restored.replay(NOW).requests == 1

    for module in (bundle, collection, history):
        monkeypatch.setattr(module, "MAX_HISTORY_BYTES", len(EMPTY) - 1)
    with pytest.raises(CollectionError, match="history_responses_too_large"):
        collect_history(lambda endpoint, params: EMPTY, request, max_requests=1)
    with pytest.raises(ValueError, match="history_responses_too_large"):
        load_saved_list(path)
    with pytest.raises(ValueError, match="history_responses_too_large"):
        restored.replay(NOW)
