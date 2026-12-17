"""2026년 OpenDART 개발용 발췌. 별도 현금흐름표의 당기 누계와 기말 잔액을 대조한다."""

from dataclasses import replace
from datetime import date
from decimal import Decimal

import pytest

from dartness.cash.verification.flow_history import ClosingFlow, compare_flows

MARCH = date(2026, 3, 31)
JUNE = date(2026, 6, 30)
SEPTEMBER = date(2026, 9, 30)


def _flow(
    receipt: str, corp_code: str, end: date, amounts: tuple[int, int, int, int, int, int]
) -> ClosingFlow:
    # XBRL SeparateMember, 원 단위. 기초, 영업, 투자, 재무, 환율변동효과, 기말 순서.
    return ClosingFlow(
        receipt, corp_code, "standalone", date(2026, 1, 1), end, "KRW", *map(Decimal, amounts)
    )


HANSEONG_JUNE = _flow(
    "20260814003054",
    "00389998",
    JUNE,
    (4_552_977_738, 7_604_430_489, 251_024_040, 2_730_980_984, 29_293_979, 15_168_707_230),
)
HANSEONG_SEPT = _flow(
    "20261116001473",
    "00389998",
    SEPTEMBER,
    (4_552_977_738, 7_604_430_489, 251_024_040, 2_730_980_984, 29_293_979, 15_168_707_230),
)
CELESTRA_MARCH = _flow(
    "20260515001003",
    "01201970",
    MARCH,
    (90_286_724, 5_248_841, 300_000_000, -103_294_611, 65_441, 292_306_395),
)
CELESTRA_JUNE = _flow(
    "20260814003475",
    "01201970",
    JUNE,
    (90_286_724, -438_898_967, 300_000_000, -103_294_611, 65_441, 292_306_395),
)
CELESTRA_SEPT = _flow(
    "20261116000746",
    "01201970",
    SEPTEMBER,
    (90_286_724, -1_294_775_106, 300_000_000, -103_294_611, 65_441, 292_306_395),
)
SLS_ORIGINAL = _flow(
    "20261116001190",
    "01112700",
    SEPTEMBER,
    (278_491_336, -2_310_914_673, 2_646_795_205, -2_575_779, -4, 611_796_085),
)
SLS_CORRECTED = _flow(
    "20261116002244",
    "01112700",
    SEPTEMBER,
    (278_491_336, -2_310_914_673, 2_609_495_205, -2_575_779, -4, 574_496_085),
)
# 피델릭스의 환율변동효과는 원문 Ⅵ행의 회사 정의 항목이다(XBRL 621행).
FIDELIX_ORIGINAL = _flow(
    "20261029000004",
    "00189538",
    SEPTEMBER,
    (7_197_075_440, 24_760_153_704, 1_224_642_977, 3_089_860_820, -692_412_747, 35_579_320_194),
)
FIDELIX_CORRECTED = _flow(
    "20261112000218",
    "00189538",
    SEPTEMBER,
    (7_197_075_440, 24_760_153_704, 1_224_642_977, 3_089_860_820, -692_412_747, 35_579_320_194),
)


@pytest.mark.parametrize(
    "current",
    [
        SLS_ORIGINAL,
        SLS_CORRECTED,
        FIDELIX_ORIGINAL,
        FIDELIX_CORRECTED,
        CELESTRA_MARCH,
        HANSEONG_JUNE,
    ],
)
def test_reconciled_filing_without_a_prior_period(current: ClosingFlow) -> None:
    result = compare_flows(current)
    assert result.unexplained == Decimal(0)
    assert result.repeats_closing is False
    assert result.repeats_activities is False


def test_hanseong_repeats_all_three_activities_even_though_the_total_reconciles() -> None:
    result = compare_flows(HANSEONG_SEPT, HANSEONG_JUNE)
    assert result.unexplained == Decimal(0)
    assert result.repeats_closing is True
    assert result.repeats_activities is True


@pytest.mark.parametrize(
    ("current", "prior", "difference"),
    [(CELESTRA_JUNE, CELESTRA_MARCH, 444_147_808), (CELESTRA_SEPT, CELESTRA_JUNE, 1_300_023_947)],
)
def test_celestra_repeats_closing_but_operating_flow_changes(
    current: ClosingFlow, prior: ClosingFlow, difference: int
) -> None:
    result = compare_flows(current, prior)
    assert isinstance(result.unexplained, Decimal)
    assert result.unexplained == Decimal(difference)
    assert result.repeats_closing is True
    assert result.repeats_activities is False


def test_modified_closing_keeps_signed_difference_separate_from_activity_repeat() -> None:
    current = replace(HANSEONG_SEPT, closing=HANSEONG_SEPT.closing - 1)
    result = compare_flows(current, HANSEONG_JUNE)
    assert result.unexplained == Decimal(-1)
    assert result.repeats_closing is False
    assert result.repeats_activities is True


@pytest.mark.parametrize(
    ("current", "prior"),
    [
        (SLS_CORRECTED, SLS_ORIGINAL),
        (FIDELIX_CORRECTED, FIDELIX_ORIGINAL),
        (CELESTRA_JUNE, CELESTRA_SEPT),
        (CELESTRA_SEPT, HANSEONG_JUNE),
        (CELESTRA_SEPT, replace(CELESTRA_JUNE, start=date(2026, 4, 1))),
        (CELESTRA_SEPT, replace(CELESTRA_JUNE, basis="consolidated")),
        (CELESTRA_SEPT, replace(CELESTRA_JUNE, currency="USD")),
        (CELESTRA_SEPT, replace(CELESTRA_JUNE, receipt=CELESTRA_SEPT.receipt)),
    ],
)
def test_reject_corrections_or_incomparable_prior_periods(
    current: ClosingFlow, prior: ClosingFlow
) -> None:
    with pytest.raises(ValueError):
        compare_flows(current, prior)
