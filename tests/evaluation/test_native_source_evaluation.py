"""Replay recorded native responses; financial answers were source-fixed before model runs."""

import hashlib
import json
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path

import pytest

from dartness.cash.contract import CashEvidence, CashNeedsReview, CashQuery, CashValue
from dartness.cash.extraction.table import extract_cash_table
from dartness.cash.verification.interpretation import cash_interpretation_task
from dartness.disclosures.types import ReportSection
from dartness.review.interpretation import AgentRun, review_interpretation
from dartness.subagent_handoff import RecordedSubagents, prepare_handoff, verify_packet

ROOT = Path("tests/fixtures/cash/native-evaluation-2026")
ANSWERS = json.loads((ROOT / "answers.json").read_text())
RUNS = json.loads((ROOT / "responses.json").read_text())["runs"]
NOW = datetime(2026, 12, 1, tzinfo=UTC)


@pytest.mark.parametrize("case_id", [c["id"] for c in ANSWERS["cases"]])
def test_cached_native_pair_must_still_pass_financial_validation(
    case_id: str, tmp_path: Path
) -> None:
    entry = next(c for c in ANSWERS["cases"] if c["id"] == case_id)
    text = (ROOT / entry["section_file"]).read_text()
    assert hashlib.sha256(text.encode()).hexdigest() == entry["section_sha256"]
    section = ReportSection(text, "TABLE-GROUP ACLASS={XBRL}BS_S", entry["section_sha256"])
    evidence = CashEvidence(
        entry["source_url"],
        entry["document_sha256"],
        section.locator,
        "replay; no model invocation",
        entry["receipt"],
    )
    query = CashQuery(entry["corp_code"], date.fromisoformat(entry["as_of"]))
    task = cash_interpretation_task(query, "separate", evidence, section)
    runs = [r for r in RUNS if r["case"] == entry["id"] and r["phase"] == "chunked-e343"]
    assert [r["role"] for r in runs] == ["proposer", "reviewer"]
    for run in runs:
        assert hashlib.sha256(run["response"].encode()).hexdigest() == run["response_sha256"]
    packet = tmp_path / "packet"
    prepare_handoff(task, packet)
    assert verify_packet(packet, task.fingerprint).fingerprint == task.fingerprint
    execute = RecordedSubagents(
        task.fingerprint,
        AgentRun(runs[0]["session_id"], runs[0]["response"], runs[0]["provider"]),
        AgentRun(runs[1]["session_id"], runs[1]["response"], runs[1]["provider"]),
    )
    audit = review_interpretation(task, execute)
    assert audit.selection == (0, len(text))
    assert audit.to_dict()["semantic_truth_guaranteed"] is False
    a, b = audit.selection
    value = extract_cash_table(query, text[a:b], "separate", evidence, NOW)
    expected = entry["expected"]
    if expected["status"] == "needs_review":
        assert isinstance(value, CashNeedsReview)
        assert value.reason == "extraction_failed"
        assert not hasattr(value, "amount_krw")
        assert "현금및예치금" in text
    else:
        assert isinstance(value, CashValue)
        assert value.amount_krw == Decimal(expected["amount_krw"])
        assert value.raw_amount.raw_value == expected["raw_amount"]
        assert value.raw_amount.unit == expected["unit"]
        assert value.as_of == query.as_of
        assert value.amount_krw >= Decimal(expected["minimum_krw"])
        # CASH-003: the adjacent comparison-year value must remain a different value.
        previous = extract_cash_table(
            CashQuery(query.corp_code, date(2024, 12, 31)), text, "separate", evidence, NOW
        )
        assert isinstance(previous, CashValue)
        assert previous.raw_amount.raw_value == expected["previous_raw_amount"]
        assert previous.amount_krw != value.amount_krw


def test_initial_truncation_is_a_delivery_failure_not_a_financial_success() -> None:
    initial = [r for r in RUNS if r["phase"] == "baseline-e6"]
    assert len(initial) == 2
    for run in initial:
        assert hashlib.sha256(run["response"].encode()).hexdigest() == run["response_sha256"]
        payload = json.loads(run["response"])
        assert payload["decision"] == "abstain"
        assert payload["start"] is payload["end"] is payload["anchor"] is None
        assert "잘려" in payload["reason"]
    evidence = json.loads(Path("docs/evidence/native-source-evaluation-20261201.json").read_text())
    assert evidence["baseline"]["financial_understanding_verified"] is False
    assert evidence["overall_accuracy_claim"] is False
