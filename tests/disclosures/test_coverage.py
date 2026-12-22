"""Synthetic, dated OpenDART observations for roster and all-type listing coverage."""

from dataclasses import replace
from datetime import date, timedelta

import pytest

from dartness.companies.universe import UniverseSnapshot, collect_universe
from dartness.disclosures.coverage import compare_listings, compare_roster, merge_market_windows
from dartness.disclosures.listing import ListRequest, ListResult
from dartness.disclosures.types import Disclosure
from tests.companies.test_listed_universe import (
    EXECUTED,
    NOW,
    REGISTRATIONS,
    FakeDart,
    archive,
    profile,
)

START = date(2026, 10, 31)
END = date(2026, 11, 25)
A, B, C, OTHER = "00000001", "00000002", "00000003", "00000004"
FIRST = Disclosure("20261031000001", A, "가람", "E", "", "분기보고서 (2026.09)", START, "가람", "")
LAST = Disclosure(
    "20261125000001", B, "누리", "K", "200002", "사업보고서 (2026.06)", END, "누리", ""
)
MARKET = ListResult(ListRequest(START, END), 2, (FIRST, LAST))
FINAL = ListResult(ListRequest(END, END), 1, (LAST,))
DIRECT = (
    ListResult(ListRequest(START, END, A, full_period=True), 1, (FIRST,)),
    ListResult(ListRequest(START, END, B), 2, (LAST,)),
    ListResult(ListRequest(START, END, C, full_period=True), 1, ()),
)


@pytest.fixture
def current() -> UniverseSnapshot:
    source = FakeDart()
    source.registry = archive([*REGISTRATIONS, (OTHER, "400004", "20261101")])
    source.profiles[OTHER] = profile("E", "")
    return collect_universe(EXECUTED, max_requests=5, fetch=source, clock=lambda: NOW)


def test_roster_checks_absent_prior_and_market_codes_against_current_profiles(
    current: UniverseSnapshot,
) -> None:
    # The old E filing for A must not remove the current Y company. OTHER is E today.
    market = replace(
        MARKET,
        items=(
            FIRST,
            LAST,
            replace(LAST, receipt="20261125000002", corp_code=OTHER),
            replace(LAST, receipt="20261125000003", corp_code="00000005"),
            replace(FIRST, receipt="20261031000002", corp_code="00000006"),
        ),
    )
    result = compare_roster(current, [A, B, OTHER, "00000007"], market)
    assert not result.complete
    assert result.missing_from_prior == (OTHER, "00000007")
    assert result.missing_from_market == (OTHER, "00000005")
    assert result.verified_exclusions == (OTHER,)
    assert result.recheck_codes == ("00000005", "00000007")
    assert result.to_dict()["complete"] is False
    assert compare_roster(current, [A, B, OTHER], MARKET).complete
    assert not compare_roster(current, None, MARKET).prior_checked


@pytest.mark.parametrize("previous", [(A, A), ("bad",), ()])
def test_previous_roster_must_be_valid(
    current: UniverseSnapshot, previous: tuple[str, ...]
) -> None:
    with pytest.raises(ValueError):
        compare_roster(current, previous, MARKET)


def test_missing_exclusion_evidence_and_ambiguous_membership_are_rejected(
    current: UniverseSnapshot,
) -> None:
    first, *others = current.companies
    for invalid in (
        replace(current, profile_sha256=current.profile_sha256[:-1]),
        replace(current, profile_sha256=current.profile_sha256 + ((OTHER, "0" * 64),)),
        replace(current, profile_sha256=current.profile_sha256[:-1] + ((OTHER, ""),)),
        replace(current, excluded_other_corps=(A, OTHER)),
        replace(current, companies=current.companies + (current.companies[0],)),
        replace(current, companies=(replace(first, stock_code="500005"), *others)),
        replace(current, companies=(replace(first, registry_modified_dates=(date.max,)), *others)),
        replace(current, observed_until=NOW - timedelta(days=1)),
        replace(current, observed_from=NOW - timedelta(days=1)),
        replace(current, profile_source="unknown"),
    ):
        with pytest.raises(ValueError):
            compare_roster(invalid, [A, B, C, OTHER], MARKET)


def test_matching_market_and_direct_includes_empty_companies_and_prior_markets(
    current: UniverseSnapshot,
) -> None:
    result = compare_listings(current, MARKET, reversed(DIRECT), final_day=FINAL)
    assert result.complete and result.final_day_checked
    assert result.recheck_codes == () and result.missing_companies == ()
    assert result.to_dict()["complete"] is True
    assert not compare_listings(current, MARKET, DIRECT).complete
    assert not compare_listings(current, MARKET, DIRECT).final_day_checked


def test_same_count_replacement_and_missing_empty_company_need_recheck(
    current: UniverseSnapshot,
) -> None:
    missing = replace(FIRST, receipt="20261031000002")
    market = replace(MARKET, items=(missing, LAST))
    result = compare_listings(current, market, DIRECT[:2], final_day=FINAL)
    assert not result.complete
    assert result.missing_companies == (C,)
    assert result.missing_from_market == (FIRST.receipt,)
    assert result.missing_from_direct == (missing.receipt,)
    assert result.recheck_codes == (A, C)


@pytest.mark.parametrize(
    "changed",
    [
        replace(FIRST, corp_name="바뀜"),
        replace(FIRST, corp_cls="N"),
        replace(FIRST, stock_code="100001"),
        replace(FIRST, report_name="[기재정정]분기보고서 (2026.09)"),
        replace(FIRST, filed_on=START + timedelta(days=1)),
        replace(FIRST, filer_name="다른 제출인"),
        replace(FIRST, remarks="정"),
    ],
)
def test_changed_metadata_requires_recheck(current: UniverseSnapshot, changed: Disclosure) -> None:
    result = compare_listings(
        current, replace(MARKET, items=(changed, LAST)), DIRECT, final_day=FINAL
    )
    assert not result.complete
    assert result.changed == (FIRST.receipt,)
    assert result.recheck_codes == (A,)


def test_changed_issuer_flags_both_corporations(current: UniverseSnapshot) -> None:
    market = replace(MARKET, items=(replace(FIRST, corp_code=B), LAST))
    result = compare_listings(current, market, DIRECT, final_day=FINAL)
    assert not result.complete
    assert result.recheck_codes == (A, B)


def test_same_day_refresh_finds_late_correction_and_disappearing_filing(
    current: UniverseSnapshot,
) -> None:
    corrected = replace(LAST, receipt="20261125000002", report_name="[기재정정]" + LAST.report_name)
    for rows, expected in (
        ((replace(LAST, remarks="정"), corrected), (LAST.receipt, corrected.receipt)),
        ((replace(LAST, remarks="철"),), (LAST.receipt,)),
        ((), (LAST.receipt,)),
    ):
        result = compare_listings(current, MARKET, DIRECT, final_day=replace(FINAL, items=rows))
        assert not result.complete
        assert result.day_changes == expected
        assert result.recheck_codes == (B,)


def test_new_market_company_on_final_day_needs_current_profile(current: UniverseSnapshot) -> None:
    extra = replace(LAST, receipt="20261125000002", corp_code="00000005")
    result = compare_listings(
        current, MARKET, DIRECT, final_day=replace(FINAL, items=(LAST, extra))
    )
    assert not result.complete
    assert result.recheck_codes == ("00000005",)

    # A pre-existing omission is unresolved even when neither capture changed.
    market = replace(MARKET, items=(*MARKET.items, extra))
    unchanged = compare_listings(
        current, market, DIRECT, final_day=replace(FINAL, items=(LAST, extra))
    )
    assert not unchanged.complete and unchanged.recheck_codes == ("00000005",)
    assert unchanged.day_changes == ()
    # A current E profile is sufficient to keep the old Y/K/N row outside the comparison.
    excluded = replace(extra, corp_code=OTHER)
    known = replace(MARKET, items=(*MARKET.items, excluded))
    assert compare_listings(current, known, DIRECT, final_day=FINAL).complete


def test_monthly_windows_cover_the_whole_inclusive_range() -> None:
    first = ListResult(ListRequest(START, START), 1, (FIRST,))
    second = ListResult(ListRequest(date(2026, 11, 1), END), 1, (LAST,))
    assert merge_market_windows([first, second], start=START, end=END) == MARKET
    for windows in (
        (),
        (first,),
        (second,),
        (first, first, second),
        (first, replace(second, request=ListRequest(date(2026, 11, 2), END))),
        (first, replace(second, items=(replace(LAST, receipt=FIRST.receipt),))),
        (first, replace(second, request=replace(second.request, corp_cls="K"))),
    ):
        with pytest.raises(ValueError):
            merge_market_windows(windows, start=START, end=END)


def test_direct_listing_must_be_independent_complete_and_bound_to_one_company(
    current: UniverseSnapshot,
) -> None:
    first = DIRECT[0]
    for invalid in (
        DIRECT,
        (replace(first, requests=0),),
        (replace(first, items=(LAST,)),),
        (replace(first, request=replace(first.request, end=END - timedelta(days=1))),),
        (replace(first, request=ListRequest(START, END, A, disclosure_type="A")),),
        (replace(first, request=ListRequest(START, END, OTHER), items=()),),
        (replace(first, items=(FIRST, FIRST)),),
        (replace(first, items=(replace(FIRST, receipt=LAST.receipt),)),),
    ):
        with pytest.raises(ValueError):
            compare_listings(current, MARKET, (*invalid, *DIRECT[1:]), final_day=FINAL)


def test_filtered_wrong_day_duplicate_or_invalid_market_data_is_rejected(
    current: UniverseSnapshot,
) -> None:
    for invalid in (
        replace(MARKET, request=ListRequest(START, END, corp_cls="Y")),
        replace(MARKET, request=ListRequest(START, END, A)),
        replace(MARKET, request=ListRequest(START, END + timedelta(days=1))),
        replace(MARKET, items=(FIRST, FIRST)),
        replace(MARKET, items=(replace(FIRST, receipt="x"),)),
        replace(MARKET, items=(replace(FIRST, corp_code="x"),)),
        replace(MARKET, items=(replace(FIRST, filed_on=START - timedelta(days=1)),)),
        replace(MARKET, items=(replace(FIRST, corp_cls="X"),)),
        replace(MARKET, items=(replace(FIRST, report_name=" "),)),
        replace(MARKET, items=(replace(FIRST, stock_code="invalid"),)),
    ):
        with pytest.raises(ValueError):
            compare_roster(current, [A], invalid)
    with pytest.raises(ValueError):
        compare_listings(current, MARKET, DIRECT, final_day=MARKET)
