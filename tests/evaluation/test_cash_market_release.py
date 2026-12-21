"""Fault injection at the public release boundary, using synthetic OpenDART responses."""

import hashlib
import json
from dataclasses import replace
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest

from dartness.disclosures.market_discovery import discover_market_filings
from dartness.query.contract import SEOUL
from scripts.release_market_cash import MarketRun, audit_market, release
from tests.cash.test_cash_checkpoint import ThreeCompanies
from tests.evaluation.test_m1_strict_assembly import _capture


def _market(folder: Path, start: date, *, drop: bool = False) -> tuple[Path, ...]:
    source = ThreeCompanies()

    def fetch(endpoint: str, params: dict[str, str]) -> bytes:
        if endpoint != "list.json":
            return source.fetch(endpoint, params)
        payload = json.loads(source.payloads["list.json"])
        day = payload["list"][0]["rcept_dt"]
        if not params["bgn_de"] <= day <= params["end_de"]:
            return b'{"status":"013"}'
        rows = [
            json.loads(source.fetch(endpoint, dict(params, corp_code=f"{i:08}")))["list"][0]
            for i in range(1, 3 if drop else 4)
        ]
        return json.dumps(dict(payload, list=rows, total_count=len(rows))).encode()

    def save(name: str, data: bytes) -> None:
        path = folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)

    discover_market_filings(fetch, start, source.today, max_requests=None, save=save)
    return tuple(sorted(folder.glob("windows/*/manifest.json")))


@pytest.fixture
def run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> MarketRun:
    root, pin, start = _capture(tmp_path, monkeypatch, "api", "700")
    day = ThreeCompanies().today
    # A dated, separately pinned earlier roster, with identical synthetic membership.
    prior = tmp_path / "previous"
    checkpoint = json.loads((root / "checkpoint/checkpoint.json").read_bytes())
    snapshot = checkpoint["universe"]
    snapshot["execution_date"] = (day - timedelta(days=1)).isoformat()
    for key in ("observed_from", "observed_until"):
        snapshot[key] = (datetime.fromisoformat(snapshot[key]) - timedelta(days=1)).isoformat()
    path = prior / "checkpoint/checkpoint.json"
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps(checkpoint))
    previous_pin = hashlib.sha256(path.read_bytes()).hexdigest()
    market = _market(tmp_path / "all", start)
    (close,) = _market(tmp_path / "last", day)
    return MarketRun(root, pin, (), start, day, 12, 700, prior, previous_pin, market, close)


def test_one_release_for_workbook_and_chat(run: MarketRun, tmp_path: Path) -> None:
    output = tmp_path / "delivery"
    result = release(run, output)
    assert result["status"] == "verified_market_cash"
    assert result["target_count"] == result["match_count"] == 3
    assert (
        result["workbook_sha256"]
        == hashlib.sha256((output / "matches.xlsx").read_bytes()).hexdigest()
    )
    assert result == json.loads((output / "release.json").read_bytes())
    with pytest.raises(ValueError, match="new_output"):
        release(run, output)


def test_missing_from_market_identifies_the_affected_company(
    run: MarketRun, tmp_path: Path
) -> None:
    broken = replace(run, market=_market(tmp_path / "changed", run.start, drop=True))
    audit = audit_market(broken)
    assert audit.recheck_codes == ("00000003",)
    assert not audit.complete
    with pytest.raises(ValueError, match="coverage"):
        release(broken, tmp_path / "delivery")
    assert not (tmp_path / "delivery").exists()


@pytest.mark.parametrize(
    "fault", ["prior_pin", "prior_day", "gap", "old_close", "mutated", "amount", "age", "day"]
)
def test_bad_evidence_or_request_cannot_publish(fault: str, run: MarketRun, tmp_path: Path) -> None:
    if fault == "prior_pin":
        run = replace(run, previous_pin="0" * 64)
    if fault == "prior_day":
        run = replace(run, previous=run.root, previous_pin=run.pin)
    if fault == "gap":
        run = replace(run, market=run.market[1:])
    if fault == "old_close":
        meta = json.loads(run.closing.read_bytes())
        meta["started_at"] = datetime.combine(run.day, datetime.min.time(), SEOUL).isoformat()
        run.closing.write_text(json.dumps(meta))
    if fault == "mutated":
        page = run.market[-1].parent / "page-0001.json"
        page.write_bytes(page.read_bytes() + b" ")
    if fault == "amount":
        run = replace(run, minimum_krw=699)
    if fault == "age":
        run = replace(run, max_age_months=11)
    if fault == "day":
        run = replace(run, day=run.day + timedelta(days=1))
    with pytest.raises(ValueError):
        release(run, tmp_path / "delivery")
    assert not (tmp_path / "delivery").exists()
