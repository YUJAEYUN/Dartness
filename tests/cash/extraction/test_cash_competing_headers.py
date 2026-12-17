"""Synthetic merged headings with two competing periods or two answers for one date."""

import json
from decimal import Decimal

import pytest

from dartness.cash.result import CashReportResult
from dartness.cash.verification.cell_review import CellTask
from dartness.cash.workflows.report import inspect_cash_report
from dartness.review.interpretation import AgentRole, AgentRun
from tests.cash.verification.test_cash_cell_review import HTML, archive_for, choose
from tests.cash.workflows.test_cash_report import NOW, QUERY, D


def _review(parent: str, left: str, right: str, column: int) -> CashReportResult:
    # The two amounts are 50,000,000 and 1 in thousands of won. Only the first meets 500억.
    html = HTML.replace('<TH colspan="2">기간</TH>', f"<TH>{parent}</TH><TH>기간</TH>").replace(
        "<TH>제1기</TH><TH>제0기</TH>", f"<TH>{left}</TH><TH>{right}</TH>"
    )

    def select(task: CellTask, role: AgentRole) -> AgentRun:
        ids = {node.text: node.id for node in task.nodes}
        header = next(n for n in task.nodes if n.table == 1 and n.row == 1 and n.column == column)
        selection = {
            "account": ids["현금및현금성자산"],
            "header": header.id,
            "value": ids["50,000,000" if column == 1 else "1"],
            "period": ids["제1기2025.12.31현재"] if header.text == "제1기" else header.id,
            "unit": ids["(단위:천원)"],
        }
        reply = {
            "task_sha256": task.fingerprint,
            "decision": "select",
            "selection": selection,
            "reason": "Synthetic selection",
        }
        return AgentRun(role, json.dumps(reply), "synthetic")

    return inspect_cash_report(
        D, QUERY, "individual", Decimal("50000000000"), archive_for(html), NOW, cell_reviewer=select
    )


@pytest.mark.parametrize("column", [1, 2])
@pytest.mark.parametrize("second", ["제1기", "2025.12.31"])
def test_matching_date_in_two_amount_columns_cannot_be_resolved_by_agreement(
    column: int, second: str
) -> None:
    report = _review("기간", "제1기", second, column)
    assert report.status == "needs_review" and report.to_dict()["amount_krw"] is None
    assert report.cell_review_audit and report.cell_review_audit.selection is None


@pytest.mark.parametrize("parent", ["전기", "제0기"])
def test_date_alone_does_not_override_another_period_above_it(parent: str) -> None:
    report = _review(parent, "2025.12.31", "제0기", 1)
    assert report.status == "needs_review" and report.to_dict()["amount_krw"] is None
    assert report.cell_review_audit and report.cell_review_audit.selection is None


@pytest.mark.parametrize("parent", ["기간", "제1기"])
def test_unique_date_still_matches_with_a_neutral_or_consistent_header(parent: str) -> None:
    report = _review(parent, "2025.12.31", "2024.12.31", 1)
    assert report.status == "document_match"
    assert report.cell_review_audit and report.cell_review_audit.selection is not None


def test_a_merged_amount_starting_under_notes_still_covers_another_current_column() -> None:
    # The last cell spans both the notes column and another column labelled 제1기.

    html = (
        HTML.replace('colspan="2">기간', 'colspan="3">기간')
        .replace("<TH>제0기</TH>", "<TH>주석</TH><TH>제1기</TH>")
        .replace("<TD>1</TD>", '<TD colspan="2">1</TD>')
    )
    report = inspect_cash_report(
        D,
        QUERY,
        "individual",
        Decimal("50000000000"),
        archive_for(html),
        NOW,
        cell_reviewer=choose,
    )
    assert report.status == "needs_review" and report.to_dict()["amount_krw"] is None
    assert report.cell_review_audit
    assert report.cell_review_audit.reason == "ambiguous_cell_amount_columns"


def test_an_amount_from_above_can_span_another_cash_column() -> None:
    html = HTML.replace("<TH>제0기</TH>", "<TH>제1기</TH>").replace(
        "<TR><TD>현금및현금성자산</TD><TD>50,000,000</TD><TD>1</TD></TR>",
        '<TR><TD>기타</TD><TD></TD><TD rowspan="2">1</TD></TR>'
        "<TR><TD>현금및현금성자산</TD><TD>50,000,000</TD></TR>",
    )
    report = inspect_cash_report(
        D,
        QUERY,
        "individual",
        Decimal("50000000000"),
        archive_for(html),
        NOW,
        cell_reviewer=choose,
    )
    assert report.status == "needs_review" and report.to_dict()["amount_krw"] is None
    assert report.cell_review_audit
    assert report.cell_review_audit.reason == "ambiguous_cell_amount_columns"
