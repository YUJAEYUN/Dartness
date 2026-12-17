"""Synthetic mixed-filing replies must hold the selected balance in either row order."""

import json
from datetime import UTC, datetime

import pytest

from dartness.cash.workflows.intake import execute_intake_cash
from tests.cash.test_cash_checkpoint import ThreeCompanies
from tests.cash.workflows.test_intake_cash_execution import covered_fetch
from tests.review.test_cash_automatic_routing import ENDPOINT, _bound, _filing, _requests


@pytest.mark.parametrize("field", ["corp_code", "rcept_no", "bsns_year", "reprt_code"])
@pytest.mark.parametrize("mismatch_first", [True, False])
def test_mixed_filing_cannot_be_hidden_by_unusable_cash_row(
    field: str, mismatch_first: bool
) -> None:
    source = ThreeCompanies()
    original = covered_fetch(source)
    changed = {
        "corp_code": "00000002",
        "rcept_no": source.receipt(2),
        "bsns_year": str(source.today.year - 2),
        "reprt_code": "11012",
    }

    def fetch(endpoint: str, params: dict[str, str]) -> bytes:
        payload = original(endpoint, params)
        if endpoint != ENDPOINT:
            return payload
        data = json.loads(payload)
        row = data["list"][0]
        unusable = dict(row, currency="USD")
        other = {**row, field: changed[field]}
        data["list"] = [other, unusable] if mismatch_first else [unusable, other]
        return json.dumps(data).encode()

    result = execute_intake_cash(
        _bound(source, _filing(source, 1)),
        fetch=fetch,
        web=source.web,
        clock=lambda: datetime.now(UTC),
    )
    assert len(_requests(source)) == 1
    held = result.survey.entries[0]
    assert held.status == "needs_review"
    assert held.reason == "financial_api_selected_source_mismatch"
    assert held.result and held.result.report and held.result.report.value is None
    assert held.result.report.disclosure.receipt == source.receipt(1)
    assert held.result.to_dict()["latest_correction_verified"] is False
