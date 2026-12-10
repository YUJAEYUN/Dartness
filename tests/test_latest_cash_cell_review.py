"""Recorded cell selections for a synthetic merged quarterly report."""

import io
import json
from dataclasses import replace
from datetime import date
from decimal import Decimal
from zipfile import ZipFile

import pytest
from test_latest_cash import CORP, NOW, body, history_for, request, synthetic

from dartness.cash.contract import CashEvidence, CashQuery, CashValue
from dartness.cash.extraction.candidates import StoredCashReport
from dartness.cash.verification.cell_review import cell_task
from dartness.cash.workflows.latest import BodyObservation, LatestCashResult, query_latest_cash
from dartness.cash.workflows.report import inspect_cash_report
from dartness.interpretation import AgentRun
from dartness.subagent_handoff import RecordedSubagents

PERIOD_END = date(2026, 9, 30)
MINIMUM = Decimal(700)


def sample() -> StoredCashReport:
    source = synthetic(True)
    with ZipFile(io.BytesIO(source.archive)) as archive:
        filename = source.disclosure.receipt + ".xml"
        raw = archive.read(filename)
    merged = raw.replace(
        "<TR><TH></TH><TH>제10기3분기말</TH><TH>제9기말</TH></TR>".encode(),
        (
            '<TR><TH rowspan="2">과목</TH><TH colspan="2">기간</TH></TR>'
            "<TR><TH>제10기3분기말</TH><TH>제9기말</TH></TR>"
        ).encode(),
    )
    assert merged != raw
    buffer = io.BytesIO()
    with ZipFile(buffer, "w") as archive:
        archive.writestr(filename, merged)
    return replace(source, archive=buffer.getvalue())


def selected(source: StoredCashReport) -> RecordedSubagents:
    query = CashQuery(CORP, PERIOD_END)
    report = inspect_cash_report(
        source.disclosure, query, "separate", MINIMUM, source.archive, NOW, report_code="11013"
    )
    assert report.section is not None and report.document_sha256 is not None
    evidence = CashEvidence(
        source.disclosure.source_url,
        report.document_sha256,
        report.section.locator,
        "Synthetic source",
        source.disclosure.receipt,
    )
    task = cell_task(query, "separate", evidence, report.section)
    selection = {
        key: next(node.id for node in task.nodes if node.text == text)
        for key, text in (
            ("account", "현금및현금성자산"),
            ("header", "제10기3분기말"),
            ("value", "700"),
            ("period", "제10기3분기말 2026.09.30 현재"),
            ("unit", "(단위:원)"),
        )
    }
    response = json.dumps(
        {
            "task_sha256": task.fingerprint,
            "decision": "select",
            "selection": selection,
            "reason": "Synthetic source-defined references",
        }
    )
    return RecordedSubagents(
        task.fingerprint,
        AgentRun("synthetic-one", response, "synthetic"),
        AgentRun("synthetic-two", response, "synthetic"),
    )


def recheck(
    source: StoredCashReport,
    session: RecordedSubagents,
    bodies: tuple[BodyObservation, ...] | None = None,
    *,
    latest_period_only: bool = True,
) -> LatestCashResult:
    return query_latest_cash(
        request(None),
        CORP,
        "separate",
        MINIMUM,
        history_for((source.disclosure,)),
        (source,),
        (body(source),) if bodies is None else bodies,
        latest_period_only=latest_period_only,
        recorded_cell_review=session,
    )


def test_recorded_cells_can_verify_current_column_after_plain_parser_holds() -> None:
    source = sample()
    original = query_latest_cash(
        request(None),
        CORP,
        "separate",
        MINIMUM,
        history_for((source.disclosure,)),
        (source,),
        (body(source),),
        latest_period_only=True,
    )
    assert original.status == "needs_review" and original.report is None
    recovered = recheck(source, selected(source))
    assert recovered.status == "document_match" and recovered.reason is None
    assert recovered.report is not None and isinstance(recovered.report.value, CashValue)
    assert recovered.report.value.as_of == PERIOD_END
    assert recovered.report.value.amount_krw == Decimal(700)
    assert recovered.report.cell_review_audit is not None
    assert recovered.report.cell_review_audit.reason == "cell_checks_passed"
    assert recovered.to_dict()["latest_correction_verified"] is True


def test_wrong_task_records_never_create_a_result() -> None:
    source = sample()
    result = recheck(source, replace(selected(source), task_sha256="0" * 64))
    assert result.status == "needs_review" and result.report is None
    assert result.to_dict()["selected_receipt"] is None


def test_verified_cell_does_not_substitute_for_official_body() -> None:
    source = sample()
    result = recheck(source, selected(source), ())
    assert result.status == "needs_review" and result.report is None
    assert result.reason == "selected_body_observation_required"


def test_already_readable_report_does_not_use_saved_cell_responses() -> None:
    result = recheck(synthetic(True), selected(sample()))
    assert result.status == "document_match" and result.report is not None
    assert result.report.cell_review_audit is None


def test_recorded_cell_review_does_not_expand_historical_selection() -> None:
    with pytest.raises(ValueError, match="recorded_cell_review_requires_latest_period"):
        recheck(sample(), selected(sample()), latest_period_only=False)
