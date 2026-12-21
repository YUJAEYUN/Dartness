"""Verify that historical listing labels can never remove a current company."""

import json
from dataclasses import replace
from datetime import datetime
from hashlib import sha256
from pathlib import Path

import pytest

from dartness.companies.exclusions import collect_exclusions
from dartness.query.contract import SEOUL
from scripts.release_market_cash import MarketRun, audit_market, release
from tests.evaluation import test_cash_market_release as captured

run = captured.run
OLD = "00000099"


def _old_listing(path: Path, day: str) -> None:
    # Synthetic extra filing from a past month by an issuer absent from today's registry.
    manifest = json.loads(path.read_bytes())
    page = path.parent / "page-0001.json"
    raw = json.loads(page.read_bytes())
    assert raw["status"] == "013"
    row = dict(
        corp_cls="Y",
        corp_name="이전 상장사",
        corp_code=OLD,
        stock_code="100099",
        report_nm="주요사항보고서",
        rcept_no=day + "000099",
        flr_nm="이전 상장사",
        rcept_dt=day,
        rm="",
    )
    page.write_text(
        json.dumps(
            dict(status="000", page_no=1, page_count=100, total_count=1, total_page=1, list=[row])
        )
    )
    manifest["filing_count"] = 1
    manifest["responses"][0]["response_sha256"] = sha256(page.read_bytes()).hexdigest()
    path.write_text(json.dumps(manifest))


def _profiles(folder: Path, code: str, cls: str) -> str:
    def now() -> datetime:
        return datetime.now(SEOUL)

    response = json.dumps(dict(status="000", corp_code=code, corp_cls=cls)).encode()
    return collect_exclusions(
        folder, (code,), now(), fetch=lambda *_: response, clock=now
    ).manifest_sha256


@pytest.mark.parametrize("classification", ["E", "K"])
def test_only_current_e_can_clear_an_old_listing(
    run: MarketRun, tmp_path: Path, classification: str
) -> None:
    _old_listing(run.market[0], run.start.strftime("%Y%m%d"))
    audit = audit_market(run, diagnose=False)
    assert audit.roster.recheck_codes == audit.listings.recheck_codes == (OLD,)
    extra = tmp_path / "extra"
    pin = _profiles(extra, OLD, classification)
    late = replace(run, exclusions=extra, exclusions_pin=pin)
    with pytest.raises(ValueError, match="exclusion_observation"):
        audit_market(late, diagnose=False)
    (fresh,) = captured._market(tmp_path / "fresh", run.day)
    current = replace(late, closing=fresh)
    checked = audit_market(current, diagnose=False)
    assert pin in checked.observed_files
    if classification == "K":
        assert checked.recheck_codes == (OLD,)
        with pytest.raises(ValueError, match="coverage"):
            release(current, tmp_path / "out")
        assert not (tmp_path / "out").exists()
    else:
        assert checked.complete and checked.roster.verified_exclusions == (OLD,)
        assert release(current, tmp_path / "out")["target_count"] == 3
    with pytest.raises(ValueError, match="pin"):
        audit_market(replace(current, exclusions_pin="a" * 64), diagnose=False)


def test_an_extra_profile_cannot_be_used_to_drop_a_current_company(
    run: MarketRun, tmp_path: Path
) -> None:
    extra = tmp_path / "extra"
    pin = _profiles(extra, "00000001", "E")
    (fresh,) = captured._market(tmp_path / "fresh", run.day)
    with pytest.raises(ValueError):
        audit_market(
            replace(run, closing=fresh, exclusions=extra, exclusions_pin=pin), diagnose=False
        )
