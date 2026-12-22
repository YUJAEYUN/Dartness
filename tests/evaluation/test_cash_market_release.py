"""Fault injection at the public release boundary, using synthetic OpenDART responses."""

import hashlib
import json
import shutil
from dataclasses import replace
from datetime import date, datetime, timedelta
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest

from dartness.disclosures.market_discovery import discover_market_filings
from dartness.query.contract import SEOUL
from scripts import release_market_cash
from scripts.release_market_cash import MarketRun, audit_market, release
from tests.cash.test_cash_checkpoint import ThreeCompanies
from tests.evaluation.test_assemble_cash_evaluation import WithNoFiling
from tests.evaluation.test_m1_strict_assembly import _capture, _Sources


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
    # Base test only serves the second company's viewer. Give every positive a distinct link.
    def complete_viewer(source: _Sources, url: str) -> bytes:
        receipt = parse_qs(urlsplit(url).query)["rcpNo"][0]
        main = WithNoFiling.web(source, url)
        if urlsplit(url).path == "/report/viewer.do" or receipt == source.receipt(2):
            return main
        template = WithNoFiling.web(source, url.replace(receipt, source.receipt(2)))
        return main + template[template.rindex(b"<script>var node1") :].replace(
            source.receipt(2).encode(), receipt.encode()
        )

    monkeypatch.setattr(_Sources, "web", complete_viewer)
    root, pin, start = _capture(tmp_path, monkeypatch, "api", "700")
    day = ThreeCompanies().today
    # A dated, separately pinned earlier roster, with identical synthetic membership.
    prior = tmp_path / "previous"
    checkpoint = json.loads((root / "checkpoint/checkpoint.json").read_bytes())
    snapshot = checkpoint["universe"]
    snapshot["execution_date"] = (day - timedelta(days=1)).isoformat()
    for key in ("observed_from", "observed_until"):
        snapshot[key] = (datetime.fromisoformat(snapshot[key]) - timedelta(days=1)).isoformat()
    checkpoint["execution_date"] = snapshot["execution_date"]
    for key in ("created_at", "updated_at"):
        checkpoint[key] = (datetime.fromisoformat(checkpoint[key]) - timedelta(days=1)).isoformat()
    shutil.copytree(root / "raw", prior / "raw")
    shutil.copyfile(root / "progress.json", prior / "progress.json")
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
    broken = replace(broken, closing=_market(tmp_path / "refreshed", run.day)[0])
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


def test_report_from_another_day_or_after_cutoff_does_not_publish(
    run: MarketRun, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    times = iter((datetime.now(SEOUL), datetime.now(SEOUL) + timedelta(days=1)))
    monkeypatch.setattr(release_market_cash, "_now", lambda: next(times))
    with pytest.raises(ValueError, match="issue_time"):
        release(run, tmp_path / "late")
    assert not (tmp_path / "late").exists()


def test_earlier_roster_with_inconsistent_dates_is_invalid(run: MarketRun) -> None:
    path = run.previous / "checkpoint/checkpoint.json"
    data = json.loads(path.read_bytes())
    data["execution_date"] = run.day.isoformat()
    path.write_text(json.dumps(data))
    with pytest.raises(ValueError, match="checkpoint_date"):
        audit_market(replace(run, previous_pin=hashlib.sha256(path.read_bytes()).hexdigest()))


def test_closing_check_follows_last_api_response(run: MarketRun) -> None:
    manifest = json.loads(run.closing.read_bytes())
    path = run.root / "checkpoint/checkpoint.json"
    checkpoint = json.loads(path.read_bytes())
    checkpoint["updated_at"] = (
        datetime.fromisoformat(manifest["started_at"]) + timedelta(microseconds=1)
    ).isoformat()
    path.write_text(json.dumps(checkpoint))
    with pytest.raises(ValueError, match="closing_before"):
        audit_market(replace(run, pin=hashlib.sha256(path.read_bytes()).hexdigest()))


def test_audit_flags_lack_of_corroboration_even_for_a_nonmatch(
    tmp_path: Path, run: MarketRun, monkeypatch: pytest.MonkeyPatch
) -> None:
    temp = tmp_path / "unconfirmed"
    temp.mkdir()
    root, pin, _ = _capture(temp, monkeypatch, "plain", "701")
    (close,) = _market(temp / "last", run.day)
    checked = audit_market(replace(run, root=root, pin=pin, minimum_krw=701, closing=close))
    assert not checked.complete
    assert [(row["corp_code"], row["action"]) for row in checked.review] == [
        ("00000002", "compare_evidence")
    ]


def test_missing_amount_link_blocks_delivery_without_reclassifying_cash(
    run: MarketRun, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder = tmp_path / "no-links"
    folder.mkdir()
    monkeypatch.setattr(_Sources, "web", WithNoFiling.web)
    root, pin, _ = _capture(folder, monkeypatch, "api", "700")
    (close,) = _market(folder / "last", run.day)
    missing = replace(run, root=root, pin=pin, closing=close)
    with pytest.raises(ValueError, match="highlight"):
        release(missing, tmp_path / "file")
    assert not (tmp_path / "file").exists()
    assert (
        json.loads((root / "report.json").read_bytes())["survey"]["counts"]["document_match"] == 3
    )
