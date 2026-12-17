"""Replay official Kayang report bytes with synthetic, bounded collection and resume."""

import hashlib
import json
from collections.abc import Callable
from dataclasses import replace
from datetime import date, datetime, timedelta, tzinfo
from decimal import Decimal
from pathlib import Path

import pytest

from dartness.cash.checkpoint import CashCheckpoint, CheckpointError
from dartness.cash.contract import CashValue
from dartness.cash.workflows.latest import CorrectionPair
from dartness.cash.workflows.universe import (
    UniverseCashPlan,
    UniverseCashResult,
    collect_universe_cash,
)
from dartness.disclosures import collection
from dartness.disclosures.responses import CollectionError
from dartness.query.contract import SnapshotRequest
from tests.cash.corrections import test_same_day_cash_correction
from tests.cash.corrections.test_same_day_cash_correction import (
    AS_OF,
    CHECKED,
    CORP_CODE,
    CORRECTION,
    MINIMUM,
    ORIGINAL,
    Inputs,
)
from tests.companies.test_listed_universe import archive, listing, profile

official_pair = test_same_day_cash_correction.official_pair


class _FixedDateTime:
    @staticmethod
    def now(tz: tzinfo | None = None) -> datetime:
        return CHECKED.astimezone(tz)


def _now() -> datetime:
    return CHECKED


class ArchivedKayang:
    def __init__(self, inputs: Inputs, pair: CorrectionPair) -> None:
        history, reports, _ = inputs
        raw = json.loads(history.responses[0].payload)
        self.filings = [row for row in raw["list"] if row["rcept_no"] in (ORIGINAL, CORRECTION)]
        self.reports = {r.disclosure.receipt: r.archive for r in reports}
        self.original = reports[0].disclosure.source_url
        self.correction = reports[1].disclosure.source_url
        self.errata = pair.web.errata_url
        self.pages = {
            self.original: pair.web.original_main,
            self.correction: pair.web.correction_main,
            self.errata: pair.web.errata_html,
        }
        self.api_calls: list[str] = []
        self.web_calls: list[str] = []
        self.stop_at_errata = False

    def api(self, endpoint: str, params: dict[str, str]) -> bytes:
        self.api_calls.append(endpoint)
        if endpoint == "corpCode.xml":
            return archive(
                [
                    (CORP_CODE, "012200", "20261208"),
                    ("00000002", "200002", "20261208"),
                    ("00000003", "300003", "20261208"),
                ]
            )
        if endpoint == "company.json":
            market, stock = {
                CORP_CODE: ("Y", "012200"),
                "00000002": ("K", "200002"),
                "00000003": ("N", "300003"),
            }[params["corp_code"]]
            return profile(market, stock)
        if endpoint == "list.json":
            assert params["corp_code"] == CORP_CODE
            rows = [
                row
                for row in self.filings
                if params["bgn_de"] <= row["rcept_dt"] <= params["end_de"]
            ]
            return listing(rows) if rows else b'{"status":"013"}'
        if endpoint == "document.xml":
            return self.reports[params["rcept_no"]]
        raise AssertionError(endpoint)

    def web(self, url: str) -> bytes:
        self.web_calls.append(url)
        if self.stop_at_errata and url == self.errata:
            raise CollectionError("viewer_transport_error")
        return self.pages[url]

    def run(
        self,
        plan: UniverseCashPlan,
        checkpoint: CashCheckpoint | None = None,
        *,
        clock: Callable[[], datetime] = _now,
    ) -> UniverseCashResult:
        return collect_universe_cash(
            plan, fetch=self.api, web=self.web, clock=clock, checkpoint=checkpoint
        )


@pytest.fixture
def kayang(
    official_pair: tuple[Inputs, CorrectionPair], monkeypatch: pytest.MonkeyPatch
) -> ArchivedKayang:
    monkeypatch.setattr(collection, "datetime", _FixedDateTime)
    return ArchivedKayang(*official_pair)


PLAN = UniverseCashPlan(
    SnapshotRequest("cash", "latest", 12),
    "standalone",
    MINIMUM,
    date(2025, 12, 9),
    20,
    3,
    1,
    2,
    target_codes=(CORP_CODE,),
)


def _assert_corrected_cash(result: UniverseCashResult) -> None:
    entry = next(e for e in result.survey.entries if e.company.corp_code == CORP_CODE)
    assert entry.status == "document_non_match", entry.reason
    assert entry.result is not None and entry.result.report is not None
    report = entry.result.report
    assert report.disclosure.receipt == CORRECTION
    assert isinstance(report.value, CashValue)
    assert report.value.amount_krw == Decimal("10755725263") and report.value.as_of == AS_OF
    assert report.value.evidence.receipt_number == CORRECTION


def test_market_run_only_downloads_the_missing_official_errata(kayang: ArchivedKayang) -> None:
    result = kayang.run(PLAN)
    _assert_corrected_cash(result)
    assert kayang.web_calls == [kayang.original, kayang.correction, kayang.errata]
    assert result.web_requests == 3


def test_resume_keeps_saved_correction_proof_without_refetching(
    kayang: ArchivedKayang, tmp_path: Path
) -> None:
    first = tmp_path / "first"
    with CashCheckpoint(first, PLAN, clock=_now) as checkpoint:
        first_result = kayang.run(PLAN, checkpoint)
        _assert_corrected_cash(first_result)
        source = dict(first_result.collected_sources)[CORP_CODE]
        assert len(source.pairs) == 1
        assert checkpoint.web_reserved == 3
        pin = checkpoint.digest

    before = (tuple(kayang.api_calls), tuple(kayang.web_calls))
    marker = first / "checkpoint.json"
    metadata = marker.read_bytes()
    state = json.loads(metadata)
    record = state["sources"][CORP_CODE]["same_day_correction"]
    blob = first / "blobs" / record["errata_blob"]
    errata = blob.read_bytes()
    blob.write_bytes(errata + b"corruption")
    with pytest.raises(CheckpointError, match="checkpoint_blob_hash_mismatch"):
        with CashCheckpoint(
            tmp_path / "corrupt", PLAN, clock=_now, resume_from=first, expected_sha256=pin
        ):
            pytest.fail("changed errata must not load")
    blob.write_bytes(errata)
    record["errata_url"] = kayang.original
    wrong_url = json.dumps(state).encode()
    marker.write_bytes(wrong_url)
    with pytest.raises(CheckpointError, match="checkpoint_correction_body_or_url_mismatch"):
        with CashCheckpoint(
            tmp_path / "wrong-url",
            PLAN,
            clock=_now,
            resume_from=first,
            expected_sha256=hashlib.sha256(wrong_url).hexdigest(),
        ):
            pytest.fail("an independently hashed wrong errata URL must not load")

    def resumed_at() -> datetime:
        return CHECKED + timedelta(minutes=1)

    record["errata_url"] = kayang.errata
    record["observed_at"] = (CHECKED + timedelta(seconds=30)).isoformat()
    wrong_time = json.dumps(state).encode()
    marker.write_bytes(wrong_time)
    with pytest.raises(CheckpointError, match="checkpoint_correction_observation_order"):
        with CashCheckpoint(
            tmp_path / "wrong-time",
            PLAN,
            clock=resumed_at,
            resume_from=first,
            expected_sha256=hashlib.sha256(wrong_time).hexdigest(),
        ):
            pytest.fail("errata cannot have been observed after its last saved checkpoint")
    marker.write_bytes(metadata)

    with CashCheckpoint(
        tmp_path / "second", PLAN, clock=resumed_at, resume_from=first, expected_sha256=pin
    ) as checkpoint:
        resumed = kayang.run(PLAN, checkpoint, clock=resumed_at)
        assert resumed.web_requests == 3
        assert dict(resumed.collected_sources)[CORP_CODE].pairs == source.pairs
        assert checkpoint.audit()["web_reserved_this_attempt"] == 0
    _assert_corrected_cash(resumed)
    assert before == (tuple(kayang.api_calls), tuple(kayang.web_calls))


def test_conflicting_original_family_does_not_request_errata(kayang: ArchivedKayang) -> None:
    original = kayang.pages[kayang.original]
    start = original.index(b'id="family"')
    end = original.index(b"</select>", start)
    marker = "[정정]".encode()
    assert marker in original[start:end]
    kayang.pages[kayang.original] = (
        original[:start] + original[start:end].replace(marker, b"") + original[end:]
    )

    result = kayang.run(PLAN)
    assert (
        next(e for e in result.survey.entries if e.company.corp_code == CORP_CODE).status
        == "needs_review"
    )
    assert kayang.web_calls == [kayang.original, kayang.correction]


def test_errata_correction_transport_stop_preserves_pending_company(
    kayang: ArchivedKayang, tmp_path: Path
) -> None:
    kayang.stop_at_errata = True
    first = tmp_path / "stopped"
    with CashCheckpoint(first, PLAN, clock=_now) as checkpoint:
        result = kayang.run(PLAN, checkpoint)
        assert result.stop_reason == "viewer_transport_error"
        assert (
            next(e for e in result.survey.entries if e.company.corp_code == CORP_CODE).status
            == "not_processed"
        )
        assert not checkpoint.sources
        assert checkpoint.web_reserved == 3
        pin = checkpoint.digest

    kayang.stop_at_errata = False
    continuing = replace(PLAN, max_api_requests=40, max_web_requests=6)
    with CashCheckpoint(
        tmp_path / "resumed", continuing, clock=_now, resume_from=first, expected_sha256=pin
    ) as checkpoint:
        resumed = kayang.run(continuing, checkpoint)
        assert checkpoint.web_reserved == 6
        assert checkpoint.attempts[CORP_CODE] == 2
    _assert_corrected_cash(resumed)
    assert kayang.api_calls.count("corpCode.xml") == 1
    assert kayang.web_calls == [kayang.original, kayang.correction, kayang.errata] * 2


def test_missing_errata_budget_keeps_correction_unconfirmed(kayang: ArchivedKayang) -> None:
    result = kayang.run(replace(PLAN, max_web_requests=2))
    entry = next(e for e in result.survey.entries if e.company.corp_code == CORP_CODE)
    assert entry.status == "needs_review"
    assert entry.reason == "universe_cash_web_budget"
    assert kayang.web_calls == [kayang.original, kayang.correction]
