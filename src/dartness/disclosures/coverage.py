"""Compare a pinned OpenDART roster and independently collected, all-type listings.

Callers supply the verified results of collect_list, history replay or verified_list.
The comparison cannot authenticate unverified summaries or establish exchange membership.
"""

import re
from collections.abc import Iterable
from dataclasses import asdict, dataclass
from datetime import date

from dartness.companies.universe import UniverseSnapshot
from dartness.disclosures.listing import ListRequest, ListResult, month_windows
from dartness.disclosures.types import Disclosure
from dartness.query.contract import SEOUL

_CODE = re.compile(r"[0-9]{8}")
_STOCK = re.compile(r"[0-9A-Z]{6}")
_RECEIPT = re.compile(r"[0-9]{14}")
_HASH = re.compile(r"[0-9a-f]{64}")
_LISTED = {"Y", "K", "N"}


@dataclass(frozen=True)
class RosterCoverage:
    """Both missing sets are codes absent from today's roster, grouped by source."""

    prior_checked: bool
    missing_from_prior: tuple[str, ...]
    missing_from_market: tuple[str, ...]
    verified_exclusions: tuple[str, ...]
    recheck_codes: tuple[str, ...]

    @property
    def complete(self) -> bool:
        return self.prior_checked and not self.recheck_codes

    def to_dict(self) -> dict[str, object]:
        return {**asdict(self), "complete": self.complete}


@dataclass(frozen=True)
class ListingCoverage:
    """Receipts that differ and the full set of companies needing fresh evidence."""

    final_day_checked: bool
    missing_companies: tuple[str, ...]
    missing_from_direct: tuple[str, ...]
    missing_from_market: tuple[str, ...]
    changed: tuple[str, ...]
    day_changes: tuple[str, ...]
    recheck_codes: tuple[str, ...]

    @property
    def complete(self) -> bool:
        return self.final_day_checked and not self.recheck_codes

    def to_dict(self) -> dict[str, object]:
        return {**asdict(self), "complete": self.complete}


def _codes(values: Iterable[str]) -> set[str]:
    result: set[str] = set()
    for code in values:
        if not isinstance(code, str) or not _CODE.fullmatch(code) or code in result:
            raise ValueError("invalid_or_duplicate_roster_code")
        result.add(code)
    return result


def _roster(current: UniverseSnapshot) -> tuple[set[str], set[str]]:
    members = _codes(company.corp_code for company in current.companies)
    excluded = _codes(current.excluded_other_corps)
    profiles = dict(current.profile_sha256)
    if (
        current.registry_source != "https://opendart.fss.or.kr/api/corpCode.xml"
        or current.profile_source != "https://opendart.fss.or.kr/api/company.json"
        or current.observed_from.utcoffset() is None
        or current.observed_until.utcoffset() is None
        or current.observed_from > current.observed_until
        or current.observed_from.astimezone(SEOUL).date() != current.execution_date
        or current.observed_until.astimezone(SEOUL).date() != current.execution_date
        or not _HASH.fullmatch(current.registry_sha256)
    ):
        raise ValueError("invalid_roster_observation")
    if (
        {c.market for c in current.companies} != _LISTED
        or len({c.stock_code for c in current.companies}) != len(members)
        or any(
            not c.name.strip()
            or not _STOCK.fullmatch(c.stock_code)
            or c.stock_code not in c.registry_stock_codes
            or not c.registry_modified_dates
            or max(c.registry_modified_dates) > current.execution_date
            for c in current.companies
        )
        or members & excluded
        or profiles.keys() != members | excluded
        or len(profiles) != len(current.profile_sha256)
        or current.requests != 1 + len(profiles)
        or any(not _HASH.fullmatch(digest) for digest in profiles.values())
    ):
        raise ValueError("invalid_roster_profile_coverage")
    return members, excluded


def _add_rows(result: ListResult, expected: ListRequest, rows: dict[str, Disclosure]) -> None:
    if result.request != expected or type(result.requests) is not int or result.requests < 1:
        raise ValueError("independent_listing_scope_required")
    windows = 1 if expected.full_period else len(month_windows(expected.start, expected.end))
    if result.requests < windows or len(result.items) > result.requests * 100:
        raise ValueError("incomplete_listing_coverage")
    for row in result.items:
        if (
            not _RECEIPT.fullmatch(row.receipt)
            or row.receipt in rows
            or not _CODE.fullmatch(row.corp_code)
            or row.corp_cls not in ("Y", "K", "N", "E")
            or (row.stock_code and not _STOCK.fullmatch(row.stock_code))
            or not row.corp_name.strip()
            or not row.report_name.strip()
            or not expected.start <= row.filed_on <= expected.end
            or (expected.corp_code and row.corp_code != expected.corp_code)
        ):
            raise ValueError("invalid_or_duplicate_coverage_row")
        rows[row.receipt] = row


def merge_market_windows(windows: Iterable[ListResult], *, start: date, end: date) -> ListResult:
    """Combine ordered, gap-free inclusive windows without retaining raw pages."""
    request = ListRequest(start, end)
    cursor = start.toordinal()
    requests = 0
    rows: dict[str, Disclosure] = {}
    for window in windows:
        scope = window.request
        if scope.start.toordinal() != cursor or scope.end > end:
            raise ValueError("market_window_gap_or_overlap")
        _add_rows(window, ListRequest(scope.start, scope.end), rows)
        requests += window.requests
        cursor = scope.end.toordinal() + 1
    if cursor != end.toordinal() + 1:
        raise ValueError("market_window_gap_or_overlap")
    return ListResult(request, requests, tuple(rows.values()))


def _market(current: UniverseSnapshot, market: ListResult) -> dict[str, Disclosure]:
    rows: dict[str, Disclosure] = {}
    _add_rows(market, ListRequest(market.request.start, current.execution_date), rows)
    return rows


def _unlisted_codes(rows: dict[str, Disclosure], members: set[str]) -> set[str]:
    return {row.corp_code for row in rows.values() if row.corp_cls in _LISTED} - members


def compare_roster(
    current: UniverseSnapshot, previous: Iterable[str] | None, market: ListResult
) -> RosterCoverage:
    """Use historical market labels only to flag omissions, never to add a member."""
    members, excluded = _roster(current)
    prior = _codes(previous) if previous is not None else set()
    if previous is not None and not prior:
        raise ValueError("empty_prior_roster")
    prior_missing = prior - members
    market_missing = _unlisted_codes(_market(current, market), members)
    candidates = prior_missing | market_missing
    return RosterCoverage(
        previous is not None,
        tuple(sorted(prior_missing)),
        tuple(sorted(market_missing)),
        tuple(sorted(candidates & excluded)),
        tuple(sorted(candidates - excluded)),
    )


def _direct(
    scope: ListRequest, sources: Iterable[ListResult], members: set[str]
) -> tuple[dict[str, Disclosure], set[str]]:
    missing = members.copy()
    rows: dict[str, Disclosure] = {}
    for result in sources:
        code = result.request.corp_code
        if code not in missing:
            raise ValueError("duplicate_or_unexpected_direct_listing")
        expected = ListRequest(scope.start, scope.end, code, full_period=result.request.full_period)
        _add_rows(result, expected, rows)
        missing.remove(code)
    return rows, missing


def _differences(
    left: dict[str, Disclosure], right: dict[str, Disclosure], recheck: set[str]
) -> set[str]:
    """Include both issuers if the same receipt moved between corporations."""
    differences = {key for key in left.keys() | right.keys() if left.get(key) != right.get(key)}
    for rows in (left, right):
        recheck.update(rows[key].corp_code for key in differences if key in rows)
    return differences


def compare_listings(
    current: UniverseSnapshot,
    market: ListResult,
    direct: Iterable[ListResult],
    *,
    final_day: ListResult | None = None,
) -> ListingCoverage:
    """Require a direct history even for a company with no filings.

    The caller must collect final_day after the last direct history. ListResult has
    no acquisition timestamps, so the caller must also retain the observation times.
    """
    members, excluded = _roster(current)
    rows = _market(current, market)
    projected = {key: row for key, row in rows.items() if row.corp_code in members}
    histories, missing = _direct(market.request, direct, members)
    unconfirmed = _unlisted_codes(rows, members) - excluded
    recheck = missing | unconfirmed
    differences = _differences(projected, histories, recheck)
    day_changes: set[str] = set()
    if final_day is not None:
        day = current.execution_date
        fresh: dict[str, Disclosure] = {}
        _add_rows(final_day, ListRequest(day, day), fresh)
        tracked = members | unconfirmed | (_unlisted_codes(fresh, members) - excluded)
        before = {k: r for k, r in rows.items() if r.filed_on == day and r.corp_code in tracked}
        after = {k: r for k, r in fresh.items() if r.corp_code in tracked}
        day_changes = _differences(before, after, recheck)
    return ListingCoverage(
        final_day is not None,
        tuple(sorted(missing)),
        tuple(sorted(projected.keys() - histories.keys())),
        tuple(sorted(histories.keys() - projected.keys())),
        tuple(sorted(differences & projected.keys() & histories.keys())),
        tuple(sorted(day_changes)),
        tuple(sorted(recheck)),
    )
