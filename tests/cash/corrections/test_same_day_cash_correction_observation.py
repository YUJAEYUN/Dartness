"""Same-day correction evidence must agree with the captured run and its cutoff."""

import hashlib
import json
from dataclasses import replace
from datetime import timedelta

import pytest

from dartness.cash.workflows.latest import CorrectionPair
from tests.cash.corrections import test_same_day_cash_correction
from tests.cash.corrections.test_same_day_cash_correction import (
    CHECKED,
    CORRECTION,
    ORIGINAL,
    Inputs,
    replay,
)

official_pair = test_same_day_cash_correction.official_pair


@pytest.mark.parametrize("problem", ["conflicting_family", "after_cutoff"])
def test_same_day_proof_cannot_override_the_captured_original_body(
    official_pair: tuple[Inputs, CorrectionPair], problem: str
) -> None:
    (history, reports, bodies), pair = official_pair
    original, correction = bodies
    if problem == "conflicting_family":
        # The separately captured original viewer shows another correction in the family.
        end = original.payload.index(b"</select>", original.payload.index(b'id="family"'))
        extra = (
            '<option value="rcpNo=20261116002258" title="분기보고서">'
            "2026.11.16 [정정]분기보고서</option>"
        ).encode()
        original = replace(
            original, payload=original.payload[:end] + extra + original.payload[end:]
        )
    elif problem == "after_cutoff":
        original = replace(original, observed_at=CHECKED + timedelta(seconds=1))

    result = replay((history, reports, (original, correction)), (pair,))
    assert result.status == "needs_review"
    assert result.report is None and result.reason
    assert result.to_dict()["latest_correction_verified"] is False


def test_same_day_errata_captured_after_run_time_cannot_certify_the_cash_result(
    official_pair: tuple[Inputs, CorrectionPair],
) -> None:
    inputs, pair = official_pair
    future = replace(pair, web=replace(pair.web, observed_at=CHECKED + timedelta(seconds=1)))

    result = replay(inputs, (future,))
    assert result.status == "needs_review"
    assert result.report is None and result.reason
    assert result.to_dict()["latest_correction_verified"] is False


@pytest.mark.parametrize(
    ("receipt", "listing_title"),
    [
        (ORIGINAL, "[기재정정]분기보고서 (2026.09)"),
        (CORRECTION, "분기보고서 (2026.09)"),
    ],
)
def test_same_day_selection_cannot_ignore_a_conflicting_listing_correction_marker(
    official_pair: tuple[Inputs, CorrectionPair], receipt: str, listing_title: str
) -> None:
    (history, reports, bodies), pair = official_pair
    page = json.loads(history.responses[0].payload)
    item = next(row for row in page["list"] if row["rcept_no"] == receipt)
    item["report_nm"] = listing_title
    payload = json.dumps(page, ensure_ascii=False).encode()
    response = replace(
        history.responses[0], payload=payload, sha256=hashlib.sha256(payload).hexdigest()
    )
    history = replace(history, responses=(response,))
    listed = {row.receipt: row for row in history.replay(CHECKED).items}
    reports = tuple(
        replace(report, disclosure=listed[report.disclosure.receipt]) for report in reports
    )

    result = replay((history, reports, bodies), (pair,))
    assert result.status == "needs_review"
    assert result.report is None and result.reason
    assert result.to_dict()["latest_correction_verified"] is False
