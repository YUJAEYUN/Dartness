"""Synthetic contradictions inside a single quarterly BS_S section."""

from dataclasses import replace
from io import BytesIO
from zipfile import ZipFile

import pytest

from dartness.cash.extraction.candidates import StoredCashReport
from dartness.cash.workflows.latest import query_latest_cash
from tests.cash.workflows.test_latest_cash import CORP, body, history_for, request, synthetic
from tests.cash.workflows.test_latest_cash_cell_review import MINIMUM, recheck, selected


def changed_report(old: str, new: str) -> StoredCashReport:
    source = synthetic(True)
    filename = f"{source.disclosure.receipt}.xml"
    with ZipFile(BytesIO(source.archive)) as archive:
        original = archive.read(filename).decode()
    assert original.count(old) == 1
    out = BytesIO()
    with ZipFile(out, "w") as archive:
        archive.writestr(filename, original.replace(old, new))
    return replace(source, archive=out.getvalue())


@pytest.mark.parametrize(
    ("before", "after"),
    [
        ("재무상태표", "연결재무상태표"),
        ("제9기말 2025.12.31 현재", "제11기말 2025.12.31 현재"),
        ("(단위:원)", "(단위:원)</TD></TR><TR><TD>(단위：천원)"),
        ("<TD>700</TD>", '<TE ADECIMAL="-3">700</TE>'),
    ],
)
def test_agreeing_cell_reviews_cannot_override_a_source_conflict(before: str, after: str) -> None:
    source = changed_report(before, after)
    result = recheck(source, selected(source))
    assert result.status == "needs_review"
    assert result.report is None


@pytest.mark.parametrize(
    ("before", "after"),
    [
        (
            "제10기3분기말 2026.09.30 현재</TD></TR><TR><TD>제9기말 2025.12.31 현재",
            "제10기3분기말 2025.12.31 현재</TD></TR><TR><TD>제9기말 2026.09.30 현재",
        ),
        ("(단위:원)", "(단위:원)</TD></TR><TR><TD>(단위：천원)"),
        ("<TD>700</TD>", '<TE ADECIMAL="-3">700</TE>'),
    ],
)
def test_latest_report_cannot_resolve_conflicting_periods_or_units(before: str, after: str) -> None:
    source = changed_report(before, after)
    result = query_latest_cash(
        request(None),
        CORP,
        "separate",
        MINIMUM,
        history_for((source.disclosure,)),
        (source,),
        (body(source),),
        latest_period_only=True,
    )
    assert result.status == "needs_review"
    assert result.report is None
