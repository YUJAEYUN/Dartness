"""Recorded cell selections for a synthetic merged quarterly report."""

import io
import json
from dataclasses import replace
from datetime import date
from decimal import Decimal
from pathlib import Path
from zipfile import ZipFile

import pytest

from dartness import cash_bundle_runner
from dartness.cash.contract import CashEvidence, CashQuery, CashValue
from dartness.cash.extraction.candidates import StoredCashReport
from dartness.cash.verification.cell_review import cell_task
from dartness.cash.workflows.latest import BodyObservation, LatestCashResult, query_latest_cash
from dartness.cash.workflows.report import inspect_cash_report
from dartness.cash.workflows.survey import CashSurveySources, query_cash_survey, survey_cell_tasks
from dartness.disclosures.receipts import collect_receipts
from dartness.review.interpretation import AgentRun
from dartness.subagent_handoff import RecordedSubagents
from tests.cash.workflows.test_cash_survey import roster
from tests.cash.workflows.test_collection_bundle import bundle
from tests.cash.workflows.test_latest_cash import CORP, NOW, body, history_for, request, synthetic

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
    audit = result.to_dict()["cell_review_audit"]
    assert isinstance(audit, dict) and audit["reason"] == "cell_execution_output_invalid"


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


def test_saved_cell_recheck_does_not_change_the_survey_roster() -> None:
    filing = sample()
    sources = {
        CORP: CashSurveySources(
            "separate",
            history_for((filing.disclosure,)),
            (filing,),
            (body(filing),),
            latest_period_only=True,
        )
    }
    survey = query_cash_survey(
        request(None),
        roster(),
        "standalone",
        MINIMUM,
        sources,
        max_companies=1,
        recorded_cell_reviews={CORP: selected(filing)},
    )
    assert survey.counts == {
        "document_match": 1,
        "document_non_match": 0,
        "needs_review": 0,
        "not_processed": 2,
    }
    assert survey.entries[-1].result is not None and survey.entries[-1].result.report is not None
    assert survey.entries[-1].result.report.cell_review_audit is not None


def test_survey_leaves_out_of_scope_recheck_with_original_hold() -> None:
    filing = sample()
    sources = {
        CORP: CashSurveySources(
            "separate", history_for((filing.disclosure,)), (filing,), (body(filing),)
        )
    }
    survey = query_cash_survey(
        request(None),
        roster(),
        "standalone",
        MINIMUM,
        sources,
        max_companies=1,
        recorded_cell_reviews={CORP: selected(filing)},
    )
    assert survey.counts["needs_review"] == 1 and survey.counts["not_processed"] == 2
    assert survey.entries[-1].result is not None
    assert "cell_review_audit" not in survey.entries[-1].result.to_dict()


def test_saved_bundle_replays_only_latest_original_and_writes_outputs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    history_dir, _, main, _ = bundle(tmp_path)
    filing = sample()
    source_dir = tmp_path / "latest-source"
    source_dir.mkdir()
    manifest, files = collect_receipts(
        lambda endpoint, params: filing.archive, [filing.disclosure.receipt]
    )
    for name, payload in files.items():
        location = source_dir / name
        location.parent.mkdir(parents=True, exist_ok=True)
        location.write_bytes(payload)
    (source_dir / "manifest.json").write_text(json.dumps(manifest))
    record_path = tmp_path / "cell-record.json"
    record_path.write_text(json.dumps(selected(filing).to_dict()))
    output = tmp_path / "result.json"
    monkeypatch.setattr(
        "sys.argv",
        [
            "cash_bundle_runner",
            "--history-dir",
            str(history_dir),
            "--source-dir",
            str(source_dir),
            "--corp-code",
            CORP,
            "--mode",
            "latest",
            "--latest-period-only",
            "--max-age-months",
            "12",
            "--minimum-krw",
            str(MINIMUM),
            "--basis",
            "separate",
            "--checked-at",
            NOW.isoformat(),
            "--body",
            filing.disclosure.receipt,
            str(main),
            NOW.isoformat(),
            "--recorded-cell-review",
            str(record_path),
            "--output",
            str(output),
        ],
    )
    assert cash_bundle_runner.main() == 0
    result = json.loads(output.read_text())
    assert result["run_scope"] == "captured_history_latest_period_family"
    assert result["selected_report"]["amount_krw"] == "700"
    assert result["selected_report"]["cell_review_audit"]["reason"] == "cell_checks_passed"
    assert result["selected_report"]["table_link"]["status"] == "unverified"
    assert output.with_suffix(".xlsx").is_file()


@pytest.mark.parametrize("case", ["merged", "readable", "no_body", "wrong_body", "full_history"])
def test_batch_only_prepares_reviewable_latest_cells(case: str) -> None:
    filing = synthetic(True) if case == "readable" else sample()
    proof = body(filing)
    if case == "wrong_body":
        proof = replace(proof, payload=b"<html></html>")
    source = CashSurveySources(
        "separate",
        history_for((filing.disclosure,)),
        (filing,),
        () if case == "no_body" else (proof,),
        latest_period_only=case != "full_history",
    )
    survey = query_cash_survey(
        request(None), roster(), "standalone", MINIMUM, {CORP: source}, max_companies=1
    )
    before = survey.counts
    tasks = survey_cell_tasks(survey, {CORP: source})
    assert survey.counts == before
    assert before["not_processed"] == 2
    if case == "merged":
        assert list(tasks) == [CORP]
        assert tasks[CORP].fingerprint == selected(filing).task_sha256
        assert before["needs_review"] == 1
    else:
        assert tasks == {}


def test_batch_does_not_retry_failed_cell_review_or_switch_source() -> None:
    filing = sample()
    source = CashSurveySources(
        "separate",
        history_for((filing.disclosure,)),
        (filing,),
        (body(filing),),
        latest_period_only=True,
    )
    bad = replace(selected(filing), task_sha256="0" * 64)
    failed = query_cash_survey(
        request(None),
        roster(),
        "standalone",
        MINIMUM,
        {CORP: source},
        max_companies=1,
        recorded_cell_reviews={CORP: bad},
    )
    assert failed.counts["needs_review"] == 1
    assert survey_cell_tasks(failed, {CORP: source}) == {}
    pending = query_cash_survey(
        request(None), roster(), "standalone", MINIMUM, {CORP: source}, max_companies=1
    )
    changed = replace(source, reports=(synthetic(True),))
    assert survey_cell_tasks(pending, {CORP: changed}) == {}
