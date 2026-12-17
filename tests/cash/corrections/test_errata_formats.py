"""Deliberate variants of the HD correction, keeping the cover and filing dates fixed."""

from dataclasses import replace
from datetime import date

import pytest

from dartness.cash.corrections.binding import bind_native_correction
from tests.cash.corrections.test_native_correction import INPUTS, A, B, modified_archive, wanted
from tests.corrections.test_correction_observation import ERRATA, observe


def _date_variant(first: str, corrected: str = "2026.06.02") -> bytes:
    return (
        ERRATA.decode()
        .replace("2026년 03월 18일", first)
        .replace("2026년 06월 02일", corrected)
        .encode()
    )


def test_dotted_dates_still_identify_two_distinct_filing_days() -> None:
    observed = observe(errata=_date_variant("2026.03.18"))
    assert observed.errata.first_submitted_on == date(2026, 3, 18)
    assert observed.errata.corrected_on == date(2026, 6, 2)


@pytest.mark.parametrize(
    "first,corrected,error",
    [
        ("2026.03.19", "2026.06.02", "first_submission_mismatch"),
        ("2026.03.18", "2026.06.03", "correction_date_mismatch"),
        ("2026.02.29", "2026.06.02", "day is out of range"),
        ("2026.3.18", "2026.06.02", "explicit_errata_date_required"),
        ("2026년03.18", "2026.06.02", "explicit_errata_date_required"),
        ("2026.03.18 추정", "2026.06.02", "explicit_errata_date_required"),
    ],
)
def test_dotted_date_is_not_permission_to_guess(first: str, corrected: str, error: str) -> None:
    with pytest.raises(ValueError, match=error):
        observe(errata=_date_variant(first, corrected))


@pytest.mark.parametrize(
    "target",
    ["사업보고서 표지", "분기보고서(2025.12)", "사업보고서(2025.13)", "사업보고서(2025.12) 등"],
)
def test_target_requires_the_entire_report_name(target: str) -> None:
    with pytest.raises(ValueError, match="report_kind_mismatch"):
        observe(errata=ERRATA.replace("사업보고서".encode(), target.encode()))


@pytest.mark.parametrize(
    "xml,web,listing_month,expected",
    [
        ("사업보고서", "사업보고서 (2025.12)", "2025.12", None),
        ("사업보고서(2025.12)", "사업보고서", "2025.12", None),
        ("사업보고서(2024.12)", "사업보고서", "2025.12", "report_period_mismatch"),
        ("사업보고서", "사업보고서(2025.09)", "2025.09", "report_period_mismatch"),
        ("사업보고서(2025.12)", "사업보고서(2025.12)", "2025.09", "report_period_mismatch"),
    ],
)
def test_qualified_target_must_agree_with_listing_and_both_covers(
    xml: str, web: str, listing_month: str, expected: str | None
) -> None:
    title = f"사업보고서 ({listing_month})"
    a = replace(A, disclosure=replace(A.disclosure, report_name=title))
    b = modified_archive(B, ">사업보고서</TD>".encode(), f">{xml}</TD>".encode())
    b = replace(b, disclosure=replace(B.disclosure, report_name="[기재정정]" + title))
    evidence = replace(INPUTS, errata_html=ERRATA.replace("사업보고서".encode(), web.encode()))
    result = bind_native_correction(wanted(), date(2025, 12, 31), a, b, evidence)
    assert result.failure == expected
    assert (result.comparison is not None) == (expected is None)


@pytest.mark.parametrize("place", ["before", "after", "duplicate"])
def test_a_stray_date_cannot_replace_or_duplicate_the_correction_date(place: str) -> None:
    extra = b"<TABLE><TR><TD>2026.06.02</TD></TR></TABLE>"
    payload = ERRATA if place == "duplicate" else ERRATA.replace("2026년 06월 02일".encode(), b"")
    with pytest.raises(ValueError, match="missing_or_ambiguous_errata_fields"):
        observe(errata=extra + payload if place == "before" else payload + extra)
