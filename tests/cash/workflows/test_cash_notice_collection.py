"""Synthetic saved and collected sources, including a notice that has no report ZIP."""

import json
from dataclasses import replace
from datetime import date
from pathlib import Path

import pytest

from dartness.cash.checkpoint import CashCheckpoint
from dartness.cash.workflows.bundle import load_reports
from dartness.cash.workflows.universe import collect_universe_cash
from dartness.disclosures.bundle import load_history
from dartness.query.contract import SnapshotRequest
from dartness.small_cash_e2e import run_sample
from tests.cash.test_cash_checkpoint import now
from tests.cash.workflows.test_cash_filing_notices import EXTENSION, MEETING, notice
from tests.cash.workflows.test_collection_bundle import bundle
from tests.cash.workflows.test_latest_cash import NOW
from tests.cash.workflows.test_small_cash_e2e import fixture
from tests.cash.workflows.test_universe_cash import Sources


def with_notices(payload: bytes, *, only_notices: bool = False) -> bytes:
    page = json.loads(payload)
    report = page["list"][0]
    notices = [
        {**report, "report_nm": title, "rcept_no": f"2026112010000{index}"}
        for index, title in enumerate((EXTENSION, MEETING))
    ]
    page["list"] = notices if only_notices else [report, *notices]
    page["total_count"] = len(page["list"])
    return json.dumps(page).encode()


@pytest.mark.parametrize("latest", [True, False])
def test_collect_and_resume_use_the_same_report_set(tmp_path: Path, latest: bool) -> None:
    source = Sources()
    source.payloads["list.json"] = with_notices(source.payloads["list.json"])
    plan = source.plan()
    if not latest:
        day = date(source.today.year - 1, 12, 31)
        plan = replace(plan, request=SnapshotRequest("cash", "as_of", 0, day))
    first = tmp_path / "first"
    with CashCheckpoint(first, plan, clock=now) as state:
        result = collect_universe_cash(plan, fetch=source.fetch, web=source.web, checkpoint=state)
        pin = state.digest
    assert result.survey.counts["document_match"] == 1
    assert [p["rcept_no"] for e, p in source.calls if e == "document.xml"] == [
        source.rows["list"][0]["rcept_no"]
    ]
    with CashCheckpoint(
        tmp_path / "next", plan, clock=now, resume_from=first, expected_sha256=pin
    ) as restored:
        assert set(restored.sources) == {"00000001"}


def test_no_report_cannot_be_inferred_from_a_notice() -> None:
    source = Sources()
    source.payloads["list.json"] = with_notices(source.payloads["list.json"], only_notices=True)
    result = collect_universe_cash(source.plan(), fetch=source.fetch, web=source.web)
    assert result.survey.entries[0].reason == "no_periodic_sources_in_captured_history"
    assert not source.web_calls and all(e != "document.xml" for e, _ in source.calls)


def test_saved_bundle_requires_only_the_reports(tmp_path: Path) -> None:
    history, sources, _, _ = bundle(tmp_path)
    _, rows = load_history(history, NOW)
    reports = load_reports((sources,), (*rows, notice(EXTENSION), notice(MEETING, 2)))
    assert tuple(report.disclosure for report in reports) == rows


def test_notices_do_not_consume_the_small_sample_report_limit() -> None:
    today, payloads = fixture()
    payloads["list.json"] = with_notices(payloads["list.json"])
    result, _ = run_sample(
        lambda e, p: payloads[e],
        lambda u: payloads["body"],
        ("267270",),
        today.replace(day=1),
        today,
    )
    assert result["counts"] == {"document_non_match": 1}
    assert result["api_requests"] == 4
