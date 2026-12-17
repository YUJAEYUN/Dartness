"""A verified filing can exist even when there is no verified cash value."""

from dataclasses import replace
from hashlib import sha256

import pytest

from dartness.cash.extraction.candidates import StoredCashReport
from dartness.cash.workflows.latest import BodyObservation, LatestCashResult, query_latest_cash
from tests.cash.workflows.test_latest_cash import CORP, body, history_for, request, synthetic
from tests.cash.workflows.test_latest_cash_cell_review import MINIMUM, sample
from tests.cash.workflows.test_latest_cash_guards import archive_with


def latest(source: StoredCashReport, *proofs: BodyObservation) -> LatestCashResult:
    return query_latest_cash(
        request(None),
        CORP,
        "separate",
        MINIMUM,
        history_for((source.disclosure,)),
        (source,),
        proofs,
        latest_period_only=True,
    )


def test_unreadable_table_still_identifies_the_verified_current_filing() -> None:
    source = sample()
    result = latest(source, body(source))
    assert result.status == "needs_review" and result.report is None
    assert result.reason and result.reason.startswith("source_incomplete:")
    assert result.validity is not None
    assert result.validity["receipt"] == source.disclosure.receipt
    assert result.validity["period_end"] == "2026-09-30"
    assert result.validity["archive_sha256"] == sha256(source.archive).hexdigest()
    assert result.to_dict()["selected_receipt"] is None
    assert result.selected_candidate is None


@pytest.mark.parametrize("readable", [False, True])
def test_missing_body_stops_before_table_read_or_review(readable: bool) -> None:
    source = synthetic(True) if readable else sample()
    result = latest(source)
    assert result.status == "needs_review" and result.report is None
    assert result.reason == "selected_body_observation_required"
    assert not result.sources and result.validity is None


def test_table_problem_cannot_mask_unresolved_correction() -> None:
    filing = sample()
    source = replace(filing, disclosure=replace(filing.disclosure, remarks="정"))
    result = latest(source, body(source))
    assert result.reason == "correction_unresolved"
    assert result.validity is None and not result.sources


def test_wrong_native_company_cannot_pin_an_unreadable_filing() -> None:
    source = archive_with(sample(), CORP.encode(), b"00000001")
    result = latest(source, body(source))
    assert result.status == "needs_review" and result.validity is None
    assert not result.sources and result.report is None
