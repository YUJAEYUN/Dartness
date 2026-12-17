"""Synthetic merged table with source-defined answers; no live model or new financial gold."""

import json
from dataclasses import replace
from decimal import Decimal

import pytest

from dartness.cash.contract import CashEvidence, CashNeedsReview, CashValue
from dartness.cash.evidence import CellSelection
from dartness.cash.extraction.source_cells import source_nodes
from dartness.cash.verification.cell_review import CellTask, cell_task, review_cells, validate_cells
from dartness.cash.workflows.report import inspect_cash_report
from dartness.disclosures.section import find_balance_section
from dartness.review.interpretation import AgentRole, AgentRun
from tests.cash.workflows.test_cash_report import ARCHIVE, NOW, QUERY, D, main_bytes, packed

HTML = """<TABLE-GROUP ACLASS="{XBRL}BS_S">
<TABLE><TR><TD>재무상태표</TD></TR>
<TR><TD>제1기2025.12.31현재</TD></TR><TR><TD>제0기2024.12.31현재</TD></TR>
<TR><TD>(단위:천원)</TD></TR></TABLE>
<TABLE><TR><TH rowspan="2">과목</TH><TH colspan="2">기간</TH></TR>
<TR><TH>제1기</TH><TH>제0기</TH></TR>
<TR><TD>현금및현금성자산</TD><TD>50,000,000</TD><TD>1</TD></TR>
<TR><TD>현금및예치금</TD><TD>100</TD><TD>2</TD></TR></TABLE></TABLE-GROUP>"""


def archive_for(text: str = HTML) -> bytes:
    raw = main_bytes()
    section = find_balance_section(raw, D.corp_code, "individual")
    return packed(raw.replace(section.text.encode(), text.encode()))


def selection(task: CellTask) -> CellSelection:
    def node(text: str) -> int:
        return next(n.id for n in task.nodes if n.text == text)

    return CellSelection(
        node("현금및현금성자산"),
        node("제1기"),
        node("50,000,000"),
        node("제1기2025.12.31현재"),
        node("(단위:천원)"),
    )


def choose(task: CellTask, role: AgentRole) -> AgentRun:
    return AgentRun(
        role,
        json.dumps(
            {
                "task_sha256": task.fingerprint,
                "decision": "select",
                "selection": selection(task).to_dict(),
                "reason": "Synthetic source-defined references",
            }
        ),
        "synthetic",
    )


def prepared() -> tuple[CellTask, CashEvidence, CashNeedsReview]:
    report = inspect_cash_report(D, QUERY, "individual", Decimal(0), archive_for(), NOW)
    assert report.section is not None and report.document_sha256 is not None
    assert isinstance(report.value, CashNeedsReview)
    evidence = CashEvidence(
        D.source_url, report.document_sha256, report.section.locator, "Synthetic source", D.receipt
    )
    return cell_task(QUERY, "individual", evidence, report.section), evidence, report.value


def test_merged_table_nodes_keep_positions_and_exact_source_answer() -> None:
    result = inspect_cash_report(
        D, QUERY, "individual", Decimal("50000000000"), archive_for(), NOW, cell_reviewer=choose
    )
    assert result.status == "document_match" and isinstance(result.value, CashValue)
    assert result.value.amount_krw == Decimal("50000000000")
    assert result.value.raw_amount.raw_value == "50,000,000"
    assert result.value.raw_amount.unit == "천원"
    assert result.cell_review_audit is not None
    assert result.to_dict()["latest_correction_verified"] is False
    assert "chars[" in result.value.evidence.locator


def test_original_code_success_spends_no_agent_calls() -> None:
    def forbidden(task: CellTask, role: AgentRole) -> AgentRun:
        pytest.fail("readable source must not call cell reviewers")

    result = inspect_cash_report(
        D, QUERY, "individual", Decimal(0), ARCHIVE, NOW, cell_reviewer=forbidden
    )
    assert result.status == "document_match"
    assert "cell_review_audit" not in result.to_dict()


@pytest.mark.parametrize(
    "field,text",
    [
        ("account", "현금및예치금"),
        ("header", "제0기"),
        ("period", "제0기2024.12.31현재"),
        ("value", "1"),
    ],
)
def test_agreement_does_not_bypass_wrong_account_row_or_date(field: str, text: str) -> None:
    task, evidence, previous = prepared()
    chosen = replace(selection(task), **{field: next(n.id for n in task.nodes if n.text == text)})
    with pytest.raises(ValueError):
        validate_cells(task, chosen, QUERY, "individual", evidence)

    def wrong(t: CellTask, role: AgentRole) -> AgentRun:
        return AgentRun(
            role,
            json.dumps(
                {
                    "task_sha256": t.fingerprint,
                    "decision": "select",
                    "selection": chosen.to_dict(),
                    "reason": "Synthetic invalid choice",
                }
            ),
            "synthetic",
        )

    value, audit = review_cells(task, QUERY, "individual", evidence, previous, wrong)
    assert isinstance(value, CashNeedsReview) and audit.selection is None


@pytest.mark.parametrize(
    "changed",
    [
        HTML.replace('rowspan="2"', 'rowspan="0"'),
        HTML.replace('colspan="2"', 'colspan="999999999999999999"'),
        HTML.replace('rowspan="2"', 'rowspan="2" ROWSPAN="2"'),
        HTML.replace("</TABLE></TABLE-GROUP>", "</TABLE-GROUP>"),
    ],
)
def test_invalid_merged_source_is_rejected(changed: str) -> None:
    with pytest.raises(ValueError):
        source_nodes(changed)


@pytest.mark.parametrize(
    "kind", ["same_session", "disagreement", "injection", "different_task", "bool_id", "abstain"]
)
def test_same_session_disagreement_and_response_injection_are_held(kind: str) -> None:
    task, evidence, previous = prepared()

    def execute(t: CellTask, role: AgentRole) -> AgentRun:
        data = json.loads(choose(t, role).response)
        if kind == "disagreement" and role == "reviewer":
            data["selection"]["value"] += 1
        if kind == "injection":
            data["amount_krw"] = "50000000000"
        if kind == "different_task":
            data["task_sha256"] = "0" * 64
        if kind == "bool_id":
            data["selection"]["value"] = True
        if kind == "abstain":
            data.update(decision="abstain", selection=None)
        return AgentRun("same" if kind == "same_session" else role, json.dumps(data), "synthetic")

    value, audit = review_cells(task, QUERY, "individual", evidence, previous, execute)
    assert isinstance(value, CashNeedsReview) and audit.selection is None


@pytest.mark.parametrize(
    "kind", ["wide_header", "conflicting_unit", "duplicate_cash", "conflicting_period"]
)
def test_two_agents_cannot_choose_around_competing_financial_evidence(kind: str) -> None:
    html = HTML
    if kind == "wide_header":
        html = html.replace('colspan="2">기간', 'colspan="2">제1기').replace("50,000,000", "-")
    if kind == "conflicting_unit":
        html = html.replace(
            "(단위:천원)</TD></TR>", "(단위:천원)</TD></TR><TR><TD>(단위:원)</TD></TR>"
        )
    if kind == "conflicting_period":
        html = html.replace("제0기2024.12.31현재", "제1기2024.12.31현재")
    if kind == "duplicate_cash":
        html = html.replace(
            "</TABLE></TABLE-GROUP>",
            "<TR><TD>현금및현금성자산</TD><TD>999</TD><TD>0</TD></TR></TABLE></TABLE-GROUP>",
        )

    def selected(t: CellTask, role: AgentRole) -> AgentRun:
        def first(text: str) -> int:
            return next(n.id for n in t.nodes if n.text == text)

        refs = {
            "account": first("현금및현금성자산"),
            "header": first("제1기"),
            "value": first("1" if kind == "wide_header" else "50,000,000"),
            "period": first("제1기2025.12.31현재"),
            "unit": first("(단위:원)" if kind == "conflicting_unit" else "(단위:천원)"),
        }
        return AgentRun(
            role,
            json.dumps(
                {
                    "task_sha256": t.fingerprint,
                    "decision": "select",
                    "selection": refs,
                    "reason": "Synthetic competing evidence",
                }
            ),
            "synthetic",
        )

    report = inspect_cash_report(
        D, QUERY, "individual", Decimal(0), archive_for(html), NOW, cell_reviewer=selected
    )
    assert report.status == "needs_review" and isinstance(report.value, CashNeedsReview)
    assert report.to_dict()["amount_krw"] is None
    assert report.cell_review_audit is not None and report.cell_review_audit.selection is None


def test_paragraph_context_cannot_hide_earlier_competing_unit() -> None:
    start = HTML.index("<TABLE>")
    end = HTML.index("</TABLE>") + len("</TABLE>")
    paragraphs = (
        "<P>재무상태표</P><P>(단위:천원)</P><P>(단위:원)</P>"
        "<P>제1기2025.12.31현재</P><P>제0기2024.12.31현재</P>"
    )
    html = HTML[:start] + paragraphs + HTML[end:]

    def pick(task: CellTask, role: AgentRole) -> AgentRun:
        selected = selection(task).to_dict()
        selected["unit"] = next(n.id for n in task.nodes if n.text == "(단위:원)")
        return AgentRun(
            role,
            json.dumps(
                {
                    "task_sha256": task.fingerprint,
                    "decision": "select",
                    "selection": selected,
                    "reason": "Synthetic competing paragraph unit",
                }
            ),
            "synthetic",
        )

    report = inspect_cash_report(
        D, QUERY, "individual", Decimal(0), archive_for(html), NOW, cell_reviewer=pick
    )
    assert report.status == "needs_review" and report.to_dict()["amount_krw"] is None
    assert report.cell_review_audit is not None
    assert report.cell_review_audit.reason == "conflicting_cell_units"


@pytest.mark.parametrize("pick_second", [False, True])
def test_competing_cash_tables_in_same_verified_group_are_held(pick_second: bool) -> None:
    second = (
        HTML.replace('<TABLE-GROUP ACLASS="{XBRL}BS_S">', "")
        .replace("</TABLE-GROUP>", "")
        .replace("50,000,000", "999")
    )
    html = HTML.replace("</TABLE-GROUP>", second + "</TABLE-GROUP>")

    def pick(task: CellTask, role: AgentRole) -> AgentRun:
        refs = selection(task).to_dict()
        if pick_second:
            chosen = next(n for n in task.nodes if n.text == "999")
            table = chosen.table
            assert table is not None
            refs["value"] = chosen.id
            refs["account"] = next(
                n.id for n in task.nodes if n.table == table and n.text == "현금및현금성자산"
            )
            refs["header"] = next(
                n.id for n in task.nodes if n.table == table and n.text == "제1기"
            )
            refs["period"] = next(
                n.id for n in task.nodes if n.table == table - 1 and n.text == "제1기2025.12.31현재"
            )
            refs["unit"] = next(
                n.id for n in task.nodes if n.table == table - 1 and n.text == "(단위:천원)"
            )
        return AgentRun(
            role,
            json.dumps(
                {
                    "task_sha256": task.fingerprint,
                    "decision": "select",
                    "selection": refs,
                    "reason": "Synthetic competing tables",
                }
            ),
            "synthetic",
        )

    report = inspect_cash_report(
        D, QUERY, "individual", Decimal(0), archive_for(html), NOW, cell_reviewer=pick
    )
    assert report.to_dict()["amount_krw"] is None and report.status == "needs_review"
    assert report.cell_review_audit is not None
    assert report.cell_review_audit.reason == "ambiguous_cash_rows"


@pytest.mark.parametrize("name", ["lg-merged", "yuhwa"])
def test_recorded_native_selections_on_curated_source_replay(name: str) -> None:
    """Prior native outputs are replayed; this is not a fresh independent model evaluation."""
    import gzip
    from datetime import date
    from pathlib import Path

    from dartness.cash.extraction.source_cells import source_hash
    from dartness.disclosures.section import ReportSection
    from dartness.subagent_handoff import read_recorded_subagents

    root = Path("tests/fixtures/cash/cell-review")
    case = next(c for c in json.loads((root / "cases.json").read_text()) if c["case"] == name)
    text = gzip.decompress((root / (name + ".xml.gz")).read_bytes()).decode()
    assert source_hash(text) == case["section_sha256"]
    query = replace(QUERY, corp_code=case["corp_code"], as_of=date(2025, 12, 31))
    evidence = CashEvidence(
        case["source_url"],
        case["document_sha256"],
        case["locator"],
        "Curated source replay; not document authenticity",
        case["receipt"],
    )
    task = cell_task(
        query, "separate", evidence, ReportSection(text, case["locator"], case["section_sha256"])
    )
    records = read_recorded_subagents(root / (name + "-records.json"))
    assert records.task_sha256 == task.fingerprint

    def replay(t: CellTask, role: AgentRole) -> AgentRun:
        assert t.fingerprint == records.task_sha256
        return records.proposer if role == "proposer" else records.reviewer

    previous = CashNeedsReview(
        query,
        "extraction_failed",
        NOW,
        case["locator"],
        "Stored replay",
        "Inspect source",
        evidence,
    )
    value, audit = review_cells(task, query, "separate", evidence, previous, replay)
    if name == "lg-merged":
        assert isinstance(value, CashValue)
        assert value.amount_krw == Decimal("1035432000000")
        assert value.raw_amount.raw_value == "1,035,432" and value.raw_amount.unit == "백만원"
        assert audit.selection is not None
    else:
        assert isinstance(value, CashNeedsReview) and audit.selection is None


def test_replay_rechecks_title_even_after_selected_amount() -> None:
    changed = HTML.replace("</TABLE-GROUP>", "<P>연결재무상태표</P></TABLE-GROUP>")
    report = inspect_cash_report(D, QUERY, "individual", Decimal(0), archive_for(changed), NOW)
    assert report.section is not None and isinstance(report.value, CashNeedsReview)
    evidence = report.value.evidence
    assert evidence is not None
    task = cell_task(QUERY, "individual", evidence, report.section)
    with pytest.raises(ValueError, match="재무 범위와 표 제목"):
        validate_cells(task, selection(task), QUERY, "individual", evidence)
