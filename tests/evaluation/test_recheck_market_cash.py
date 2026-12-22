"""Real collection path with synthetic, in-memory DART transports only."""

import json
import os
from dataclasses import replace
from datetime import datetime, timedelta
from hashlib import sha256
from io import BytesIO
from itertools import batched
from pathlib import Path
from types import SimpleNamespace
from zipfile import ZipFile

import pytest

from dartness import universe_cash_runner as runner
from dartness.cash.workflows.intake import (
    IntakeExecution,
    prepare_intake_execution,
    split_intake_execution,
)
from dartness.disclosures import market_discovery
from dartness.query.contract import SEOUL
from scripts.recheck_market_cash import recheck_market_cash
from scripts.release_market_cash import MarketRun, audit_market
from tests.cash.test_cash_checkpoint import ThreeCompanies
from tests.cash.workflows.test_latest_cash import CORP, body, synthetic
from tests.evaluation import test_cash_market_release as captured
from tests.evaluation.test_assembly_statement_conflict import _archive
from tests.evaluation.test_m1_strict_assembly import _capture, _Sources

run = captured.run


def _now() -> datetime:
    return datetime.now(SEOUL).replace(hour=12, minute=0, second=0, microsecond=0)


@pytest.fixture(autouse=True)
def _morning_capture(monkeypatch: pytest.MonkeyPatch) -> None:
    # Keep the original day, but make test runs independent of the midnight safety window.
    noon = _now()
    monkeypatch.setattr(runner, "_now", lambda: noon - timedelta(hours=2))
    market = SimpleNamespace(now=lambda zone: (noon - timedelta(hours=1)).astimezone(zone))
    monkeypatch.setattr(market_discovery, "datetime", market)


@pytest.fixture
def bound(run: MarketRun) -> IntakeExecution:
    return _bound(run)


def _bound(run: MarketRun) -> IntakeExecution:
    raw, settings = split_intake_execution(os.environ["UNIVERSE_CASH_CONFIG"])
    assert raw
    return prepare_intake_execution(raw, settings, run.start.isoformat(), _now())


@pytest.fixture
def changed(run: MarketRun, tmp_path: Path) -> MarketRun:
    # The independent all-market observation is missing only the third filing.
    market = captured._market(tmp_path / "changed", run.start, drop=True)
    (closing,) = captured._market(tmp_path / "updated", run.day)
    return replace(run, market=market, closing=closing)


def test_only_changed_company_is_fetched_and_original_is_untouched(
    changed: MarketRun, bound: IntakeExecution
) -> None:
    source = ThreeCompanies()
    report = changed.root / "report.json"
    before = report.read_bytes()
    result = recheck_market_cash(changed, bound, fetch=source.fetch, web=source.web, clock=_now)
    assert result.target_codes == ("00000003",) and result.stop_reason is None
    (batch,) = result.batches
    assert batch.selected_codes == result.target_codes
    assert [endpoint for endpoint, _ in source.calls] == [
        "list.json",
        "document.xml",
        "fnlttSinglAcntAll.json",
    ]
    assert source.calls[0][1]["corp_code"] == source.calls[2][1]["corp_code"] == "00000003"
    assert source.calls[0][1]["bgn_de"] == changed.start.strftime("%Y%m%d")
    assert source.calls[0][1]["end_de"] == changed.day.strftime("%Y%m%d")
    assert source.calls[1][1] == {"rcept_no": source.receipt(3)}
    assert source.web_calls and all(source.receipt(3) in url for url in source.web_calls)
    entry = batch.survey.entries[2]
    assert entry.status == "document_match" and entry.result
    assert entry.result.minimum_krw == 700 and entry.result.financial_api
    assert result.to_dict()["status"] == "comparison_only"
    assert report.read_bytes() == before
    assert not (changed.root / "release.json").exists()


def test_no_differences_never_falls_back_to_the_whole_roster(
    run: MarketRun, bound: IntakeExecution
) -> None:
    source = ThreeCompanies()
    result = recheck_market_cash(run, bound, fetch=source.fetch, web=source.web, clock=_now)
    assert not result.target_codes and not result.batches
    assert not source.calls and not source.web_calls


def test_provider_stop_returns_the_pending_company_only(
    changed: MarketRun, bound: IntakeExecution
) -> None:
    source = ThreeCompanies()
    calls = []

    def fetch(endpoint: str, params: dict[str, str]) -> bytes:
        calls.append((endpoint, params["corp_code"]))
        return b'{"status":"020"}'

    result = recheck_market_cash(changed, bound, fetch=fetch, web=source.web, clock=_now)
    assert result.stop_reason == "rate_limit" and result.remaining == 1
    assert calls == [("list.json", "00000003")] and not source.web_calls
    assert result.batches[0].survey.entries[2].status == "not_processed"


def test_unresolved_market_identity_blocks_all_requests(
    changed: MarketRun, bound: IntakeExecution
) -> None:
    manifest = json.loads(changed.market[-1].read_bytes())
    record = manifest["responses"][0]
    path = changed.market[-1].parent / record["file"]
    page = json.loads(path.read_bytes())
    page["list"][0]["corp_code"] = "00000999"
    path.write_text(json.dumps(page))
    record["response_sha256"] = sha256(path.read_bytes()).hexdigest()
    changed.market[-1].write_text(json.dumps(manifest))
    source = ThreeCompanies()
    with pytest.raises(ValueError, match="roster"):
        recheck_market_cash(changed, bound, fetch=source.fetch, web=source.web, clock=_now)
    assert not source.calls and not source.web_calls


def test_date_and_plan_drift_stop_before_collection(
    changed: MarketRun, bound: IntakeExecution
) -> None:
    source = ThreeCompanies()
    for request, approval in (
        (replace(changed, minimum_krw=699), bound),
        (changed, replace(bound, plan=replace(bound.plan, max_companies=1))),
        (changed, replace(bound, plan=replace(bound.plan, max_reports_per_company=2))),
        (changed, replace(bound, resume_sha256="0" * 64)),
    ):
        with pytest.raises((ValueError, OSError)):
            recheck_market_cash(request, approval, fetch=source.fetch, web=source.web, clock=_now)
    with pytest.raises(ValueError):
        recheck_market_cash(
            changed,
            bound,
            fetch=source.fetch,
            web=source.web,
            clock=lambda: _now() + timedelta(days=1),
        )
    assert not source.calls and not source.web_calls


def test_day_rollover_during_listing_stops_before_document(
    changed: MarketRun, bound: IntakeExecution
) -> None:
    source = ThreeCompanies()

    def clock() -> datetime:
        return _now() + timedelta(days=int(bool(source.calls)))

    with pytest.raises(ValueError):
        recheck_market_cash(changed, bound, fetch=source.fetch, web=source.web, clock=clock)
    assert [endpoint for endpoint, _ in source.calls] == ["list.json"]
    assert not source.web_calls


def test_split_recheck_does_not_skip_or_repeat_changed_issuers(
    run: MarketRun, bound: IntakeExecution, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A smaller group limit exercises pagination without fabricating a huge universe.
    import scripts.recheck_market_cash as helper

    page = json.loads(run.market[-1].read_bytes())
    raw = page["responses"][0]
    path = run.market[-1].parent / raw["file"]
    data = json.loads(path.read_bytes())
    for row in data["list"]:
        row["flr_nm"] = "변경된 제출인"
    path.write_text(json.dumps(data))
    raw["response_sha256"] = sha256(path.read_bytes()).hexdigest()
    run.market[-1].write_text(json.dumps(page))
    source = ThreeCompanies()
    # A single company per group for this pagination test only.
    monkeypatch.setattr(helper, "batched", lambda group, size: batched(group, 1))
    first = recheck_market_cash(
        run, bound, fetch=source.fetch, web=source.web, clock=_now, max_batches=1
    )
    assert first.start_index == 0 and first.next_index == 1 and first.remaining == 2
    assert first.stop_reason == "batch_limit"
    second = recheck_market_cash(
        run, bound, fetch=source.fetch, web=source.web, clock=_now, resume=first
    )
    assert second.start_index == 1 and second.next_index == 3 and second.remaining == 0
    assert second.stop_reason is None
    assert [p["corp_code"] for e, p in source.calls if e == "list.json"] == [
        "00000001",
        "00000002",
        "00000003",
    ]
    run.market[-1].write_bytes(run.market[-1].read_bytes() + b" ")
    with pytest.raises(ValueError, match="resume"):
        recheck_market_cash(
            run, bound, fetch=source.fetch, web=source.web, clock=_now, resume=first
        )
    assert len(source.calls) == 9


def _add_to_close(path: Path, extra: dict[str, str]) -> None:
    manifest = json.loads(path.read_bytes())
    record = manifest["responses"][0]
    page = path.parent / record["file"]
    payload = json.loads(page.read_bytes())
    rows = [extra, *payload.get("list", [])]
    page.write_text(
        json.dumps(
            dict(
                status="000",
                page_no=1,
                page_count=100,
                total_page=1,
                total_count=len(rows),
                list=rows,
            )
        )
    )
    record["response_sha256"] = sha256(page.read_bytes()).hexdigest()
    manifest["filing_count"] = len(rows)
    path.write_text(json.dumps(manifest))


def test_closing_only_filing_changes_a_nonmatch_to_a_candidate(
    run: MarketRun, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Keep both financial periods inside a 36-month window throughout the calendar year.
    folder = tmp_path / "late"
    folder.mkdir()
    old_year = run.day.year - 2
    original_fetch = ThreeCompanies.fetch

    def earlier(source: ThreeCompanies, endpoint: str, params: dict[str, str]) -> bytes:
        payload = original_fetch(source, endpoint, params)
        receipt = source.receipt(3)
        if endpoint == "list.json" and params["corp_code"] == "00000003":
            return payload.replace(f"({old_year + 1}.12)".encode(), f"({old_year}.12)".encode())
        if endpoint == "document.xml" and params["rcept_no"] == receipt:
            with ZipFile(BytesIO(payload)) as archive:
                old = archive.read(receipt + ".xml")
            old = old.replace(str(old_year).encode(), str(old_year - 1).encode())
            return _archive(
                receipt, old.replace(str(old_year + 1).encode(), str(old_year).encode())
            )
        return payload

    monkeypatch.setattr(ThreeCompanies, "fetch", earlier)
    monkeypatch.setattr(_Sources, "web", ThreeCompanies.web)
    root, pin, start = _capture(folder, monkeypatch, "prior", "50000000000")
    market = captured._market(folder / "all", start)
    (close,) = captured._market(folder / "end", run.day)
    request = replace(
        run,
        root=root,
        pin=pin,
        start=start,
        max_age_months=36,
        minimum_krw=50_000_000_000,
        market=market,
        closing=close,
    )
    old_report = json.loads((root / "report.json").read_bytes())
    assert old_report["survey"]["companies"][2]["status"] == "document_non_match"
    source = ThreeCompanies()
    history = json.loads(source.fetch("list.json", {"corp_code": "00000003"}))
    new = synthetic(True)
    receipt = run.day.strftime("%Y%m%d") + "000476"
    extra = dict(
        history["list"][0],
        rcept_no=receipt,
        rcept_dt=run.day.strftime("%Y%m%d"),
        report_nm=f"분기보고서 ({old_year + 1}.09)",
    )
    _add_to_close(close, extra)
    diff = audit_market(request, diagnose=False).listings
    assert not (diff.missing_from_direct or diff.missing_from_market or diff.changed)
    assert diff.day_changes == (receipt,)
    history.update(total_count=2, list=[extra, *history["list"]])
    with ZipFile(BytesIO(new.archive)) as archive:
        xml = archive.read(new.disclosure.receipt + ".xml")
    xml = xml.replace(CORP.encode(), b"00000003").replace(b">700<", b">50000000000<")
    xml = (
        xml.replace(b"2025", b"PRIOR")
        .replace(b"2026", str(old_year + 1).encode())
        .replace(b"PRIOR", str(old_year).encode())
    )
    filing = replace(new.disclosure, receipt=receipt, filed_on=run.day, corp_code="00000003")
    seen = []

    def refresh(endpoint: str, params: dict[str, str]) -> bytes:
        seen.append(endpoint)
        if endpoint == "list.json":
            assert params["corp_code"] == "00000003"
            return json.dumps(history).encode()
        assert endpoint == "document.xml" and params["rcept_no"] == receipt
        return _archive(receipt, xml)

    result = recheck_market_cash(
        request,
        _bound(request),
        fetch=refresh,
        web=lambda url: body(replace(new, disclosure=filing)).payload,
        clock=_now,
    )
    assert seen == ["list.json", "document.xml"]
    assert result.target_codes == ("00000003",)
    row = result.batches[0].survey.entries[2]
    assert row.status == "document_match" and row.result and row.result.report
    assert row.result.report.disclosure.receipt == receipt
    assert row.result.minimum_krw == 50_000_000_000
    assert row.result.report.to_dict()["amount_krw"] == "50000000000"
    assert row.result.report.query.as_of.isoformat() == f"{old_year + 1}-09-30"
    assert json.loads((root / "report.json").read_bytes()) == old_report
    assert result.to_dict()["status"] == "comparison_only"


def test_audit_replays_each_slice_batch_at_its_own_execution_time(
    run: MarketRun, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from scripts import release_market_cash

    # Reuse the synthetic transports and prior roster. Split the three companies 1 + (1, 1).
    current = _now() - timedelta(hours=2)

    def clock() -> datetime:
        nonlocal current
        current += timedelta(milliseconds=1)
        return current

    root, part = tmp_path / "single", tmp_path / "two-batches"
    config = json.loads(os.environ["UNIVERSE_CASH_CONFIG"])
    config["execution"]["max_companies"] = 1
    monkeypatch.setattr(runner, "_now", clock)
    monkeypatch.setenv("OUTPUT_DIR", str(root))
    monkeypatch.setenv("UNIVERSE_CASH_CONFIG", json.dumps(config))
    assert runner.main() == 0
    pin = json.loads((root / "report.json").read_bytes())["checkpoint"]["sha256"]
    config["slice"] = {"roster_sha256": pin, "start_index": 1, "max_batches": 2}
    monkeypatch.setenv("REUSE_DIR", str(root))
    monkeypatch.setenv("OUTPUT_DIR", str(part))
    monkeypatch.setenv("UNIVERSE_CASH_CONFIG", json.dumps(config))
    assert runner.main() == 0
    path = part / "slice.json"
    data = json.loads(path.read_bytes())
    first, second = data["batches"]
    assert first["executed_at"] < second["executed_at"] < data["updated_at"]
    split = replace(run, root=root, pin=pin, slices=(part,))
    monkeypatch.setattr(release_market_cash, "_now", _now)
    receipt = release_market_cash.release(split, tmp_path / "delivery")
    assert receipt["match_count"] == 3
    diagnostic = audit_market(split)
    assert diagnostic.complete and not diagnostic.review

    # A changed batch time must not be silently replaced by the company's own claim.
    first["executed_at"] = second["executed_at"]
    path.write_text(json.dumps(data))
    assert [item["corp_code"] for item in audit_market(split).review] == ["00000002"]
