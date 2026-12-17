"""Viewer policy boundaries; source gold is reused, errors and scale are explicit variants."""

from dataclasses import replace

import pytest

from dartness.cash.verification.viewer_result import attach_verified_viewer
from dartness.disclosures.responses import ProviderStopped
from tests.cash.verification.test_cash_viewer import BALANCE, MAIN
from tests.cash.workflows.test_cash_financial_api import query
from tests.cash.workflows.test_cash_report import NOW


@pytest.mark.parametrize("mode", ["document", "api", "fallback"])
@pytest.mark.parametrize("error", [OSError("file_failure"), ProviderStopped("rate_limit")])
def test_attachment_does_not_swallow_file_or_provider_stop(mode: str, error: Exception) -> None:
    api, _ = query()
    if mode == "fallback":
        api = replace(api, fallback_reason="api_no_data")

    def failed(url: str) -> bytes:
        raise error

    with pytest.raises(type(error), match=str(error)):
        attach_verified_viewer(api.report, None if mode == "document" else api, MAIN, failed, NOW)


def test_attachment_requires_confirmed_cash_without_requesting_a_section() -> None:
    api, _ = query()

    def forbidden(url: str) -> bytes:
        pytest.fail("unconfirmed value must not request a viewer section")

    with pytest.raises(ValueError, match="cash_value_required_for_viewer"):
        attach_verified_viewer(replace(api.report, value=None), api, MAIN, forbidden, NOW)


def test_api_attachment_accepts_scaled_native_value_but_document_fallback_does_not() -> None:
    from dartness.cash.contract import CashValue
    from dartness.finance.amounts import AmountInput

    api, _ = query()
    assert isinstance(api.report.value, CashValue)
    # Explicit synthetic variant: same exact KRW value, different displayed raw scale.
    scaled = replace(api.report.value, raw_amount=AmountInput("43972786.132", "천원"))
    report = replace(api.report, value=scaled)
    for financial_api, verified in (
        (replace(api, report=report), True),
        (None, False),
        (replace(api, report=report, fallback_reason="api_no_data"), False),
    ):
        result, updated_api = attach_verified_viewer(
            report, financial_api, MAIN, lambda url: BALANCE, NOW
        )
        assert result.to_dict()["amount_krw"] == "43972786132"
        assert (result.viewer_link is not None) is verified
        assert result.viewer_link_failure == (None if verified else "viewer_cash_value_mismatch")
        if updated_api is not None:
            assert updated_api.report == result
