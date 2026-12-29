"""Modified copies of the dated fiscal fixtures, including synthetic reporting periods."""

import pytest

from dartness.cash.contract import CashNeedsReview
from dartness.cash.extraction.cash_flow import read_cash_flow_cash
from dartness.cash.verification.statements import matches_quarter_term
from tests.cash.verification.test_cash_statement_comparison import DART_CLOSING, IFRS_CASH
from tests.cash.workflows.test_latest_cash import NOW
from tests.evaluation.test_cash_fiscal_periods import CASES, _inspect, _statement


@pytest.mark.parametrize("header", ["제 65 기 1분기", "제 65 기 3분기", "제 65 기 반기"])
def test_twelve_month_annual_cover_cannot_confirm_an_interim_flow(header: str) -> None:
    annual = dict(CASES["00122348"], start="2025-01-01", end="2025-12-31", cf_term=header)
    pair = _inspect(annual).statement_comparison
    assert pair is not None and pair.status == "not_compared" and pair.cash_flow is None


@pytest.mark.parametrize(
    ("field", "text"),
    [
        ("bs_term", "제 16 기 3분기말"),
        ("bs_term", "제 45 기 반기말"),
        ("cf_term", "제 16 기 3분기"),
        ("cf_label", "반기말의 현금및현금성자산"),
    ],
)
def test_regular_quarterly_cells_with_inconsistent_terms_or_label(field: str, text: str) -> None:
    row = dict(CASES["00115676"], cf_label="기말현금및현금성자산")
    row[field] = text
    pair = _inspect(row).statement_comparison
    assert pair is not None and pair.status == "not_compared" and pair.cash_flow is None


@pytest.mark.parametrize("corp", ["00122348", "00544452", "00115676", "00399694"])
def test_extension_requires_native_balance_and_dedicated_closing_codes(corp: str) -> None:
    row = CASES[corp]
    untagged = _statement(row, "bs").replace(f'ACODE="{IFRS_CASH}"', "")
    generic = _statement(row, "cf").replace(DART_CLOSING, IFRS_CASH)
    for result in (_inspect(row, balance=untagged), _inspect(row, flow=generic)):
        pair = result.statement_comparison
        assert pair is not None and pair.status == "not_compared" and pair.cash_flow is None


@pytest.mark.parametrize("corp", ["00115676", "01708163", "00245472", "00399694"])
@pytest.mark.parametrize("rendered", [False, True])
def test_quarterly_labels_cannot_supply_a_single_statement_value(corp: str, rendered: bool) -> None:
    row = CASES[corp]
    pair = _inspect(row).statement_comparison
    assert pair is not None and pair.cash_flow is not None
    flow = pair.cash_flow
    section = _statement(row, "cf").replace(DART_CLOSING, IFRS_CASH)
    value = read_cash_flow_cash(
        flow.query, section, flow.basis, flow.evidence, NOW, rendered=rendered
    )
    assert isinstance(value, CashNeedsReview) and value.reason == "extraction_failed"


@pytest.mark.parametrize("label", ["기말현금및현금성자산(Ⅳ+Ⅴ+Ⅵ)", "현금및현금성자산 기말잔액"])
@pytest.mark.parametrize("amount", ["1", "98,192,760,406"])
def test_unrecognized_second_row_with_same_current_closing_code_is_ambiguous(
    label: str, amount: str
) -> None:
    row = CASES["00115676"]
    flow = _statement(row, "cf")
    original = flow[flow.rindex("<TR>") : flow.rindex("</TR>") + 5]
    second = original.replace(row["cf_label"], label).replace(row["cf_amount"], amount)
    pair = _inspect(row, flow=flow.replace(original, original + second)).statement_comparison
    assert pair is not None and pair.status == "not_compared" and pair.cash_flow is None


def test_third_quarter_term_must_match_both_cells_and_the_explicit_term() -> None:
    pair = _inspect(CASES["00115676"]).statement_comparison
    assert pair is not None
    assert matches_quarter_term(pair, "45")
    assert not matches_quarter_term(pair, "16")
    annual = _inspect(CASES["00122348"]).statement_comparison
    assert annual is not None and not matches_quarter_term(annual, "65")
