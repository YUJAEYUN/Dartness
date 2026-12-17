"""Choose a filing from dates and publication metadata, without reading cash amounts."""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date

from dartness.cash.extraction.candidates import StoredCashReport
from dartness.disclosures.document import NativeReportMetadata
from dartness.query.contract import QueryRun, SelectedDate, select_date


@dataclass(frozen=True)
class FilingTarget:
    receipt: str
    actual_date: date


def _correction(
    receipts: tuple[str, ...],
    metadata: Mapping[str, NativeReportMetadata],
    actual_date: date,
) -> str:
    if len(receipts) != 2:
        raise ValueError("same_day_publication_ambiguous")
    left, right = (metadata[r] for r in receipts)
    if (
        left.report_code != "11013"
        or right.report_code != left.report_code
        or left.period_start != right.period_start
        or left.period_end != right.period_end
        or left.period_end != actual_date
        or (left.correction is None) == (right.correction is None)
    ):
        raise ValueError("same_day_publication_ambiguous")
    # Direction must still be confirmed against the official relationship and errata.
    return receipts[0] if left.correction is not None else receipts[1]


def choose_filing(
    run: QueryRun,
    archives: Mapping[str, StoredCashReport],
    metadata: Mapping[str, NativeReportMetadata],
    dates: Iterable[tuple[str, date]],
) -> FilingTarget:
    periods = tuple(dates)
    selected = select_date(run, (actual for _, actual in periods))
    if not isinstance(selected, SelectedDate):
        raise ValueError("period_unavailable")
    eligible = {
        key: archives[key].disclosure.filed_on
        for key, actual in periods
        if actual == selected.actual_date
    }
    day = max(eligible.values())
    latest = tuple(key for key, published in eligible.items() if published == day)
    receipt = latest[0] if len(latest) == 1 else _correction(latest, metadata, selected.actual_date)
    return FilingTarget(receipt, selected.actual_date)
