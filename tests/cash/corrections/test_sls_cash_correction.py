"""Reconstructed SLS Bio excerpts, two-row listing and simulated 17 December run."""

import json
from datetime import UTC, date, datetime
from decimal import Decimal
from hashlib import sha256
from io import BytesIO
from zipfile import ZipFile

from dartness.cash.contract import CashValue
from dartness.cash.extraction.candidates import StoredCashReport
from dartness.cash.workflows.latest import (
    BodyObservation,
    CorrectionPair,
    LatestCashResult,
    query_latest_cash,
)
from dartness.disclosures.history import FilingHistory, HistoryResponse
from dartness.disclosures.listing import ListRequest
from dartness.query.contract import QueryRun, SnapshotRequest
from tests import FIXTURES as FIXTURES_ROOT
from tests.companies.test_listed_universe import listing

FIXTURES = FIXTURES_ROOT / "cash/sls-correction"
ORIGINAL = "20261116001190"
CORRECTION = "20261116002244"
CORP_CODE = "01112700"
CHECKED = datetime(2026, 12, 17, 2, tzinfo=UTC)


def _history(rows: list[dict[str, object]]) -> FilingHistory:
    params = {
        "bgn_de": "20251217",
        "end_de": "20261217",
        "corp_code": CORP_CODE,
        "page_no": "1",
        "page_count": "100",
        "sort": "date",
        "sort_mth": "asc",
        "last_reprt_at": "N",
    }
    payload = listing(rows)
    response = HistoryResponse(tuple(params.items()), payload, sha256(payload).hexdigest())
    observed = datetime(2026, 12, 17, 1, tzinfo=UTC)
    return FilingHistory(
        ListRequest(date(2025, 12, 17), date(2026, 12, 17), CORP_CODE, full_period=True),
        (response,),
        observed,
        observed,
    )


def _replay(*, wrong_period: bool = False) -> LatestCashResult:
    origin = json.loads((FIXTURES / "origin.json").read_text(encoding="utf-8"))
    history = _history(origin["listing"]["rows"])
    reports = []
    bodies = []

    def page(name: str) -> bytes:
        data = (FIXTURES / f"{name}.html").read_bytes()
        assert sha256(data).hexdigest() == origin[name]["fixture_sha256"] != origin[name]["sha256"]
        return data

    errata = page("errata")
    for disclosure in history.replay(CHECKED).items:
        receipt = disclosure.receipt
        document = (FIXTURES.parent / "filing-regressions" / f"{receipt}.xml").read_bytes()
        if receipt == CORRECTION:
            changes = (FIXTURES / "changes.xml").read_bytes()
            assert sha256(changes).hexdigest() == origin["changes_fixture_sha256"]
            document = document.replace(b"</CORRECTION>", changes + b"</CORRECTION>")
            if wrong_period:
                # Both copies agree with each other but contradict the cover and listing.
                document = document.replace(b"(2026.09)", b"(2026.06)")
                errata = errata.replace(b"(2026.09)", b"(2026.06)")
        buffer = BytesIO()
        with ZipFile(buffer, "w") as archive:
            archive.writestr(f"{receipt}.xml", document)
        reports.append(StoredCashReport(disclosure, buffer.getvalue()))
        observed = datetime.fromisoformat(origin[receipt]["observed_at"])
        bodies.append(BodyObservation(receipt, page(receipt), observed))

    run = QueryRun(SnapshotRequest("cash", "latest", 12), CHECKED)

    def query(pairs: tuple[CorrectionPair, ...] = ()) -> LatestCashResult:
        return query_latest_cash(
            run,
            CORP_CODE,
            "standalone",
            Decimal(50_000_000_000),
            history,
            tuple(reports),
            tuple(bodies),
            pairs,
            latest_period_only=True,
        )

    pending = query()
    assert pending.reason == "correction_pair_evidence_required" and pending.report is None
    assert pending.to_dict()["latest_correction_verified"] is False
    lookup = pending.correction_lookup
    assert lookup is not None and lookup.errata_url == origin["errata"]["url"]
    pair = lookup.with_errata(errata, datetime.fromisoformat(origin["errata"]["observed_at"]))
    return query((pair,))


def test_sls_same_day_correction_selects_the_reconciled_closing_balance() -> None:
    result = _replay()
    assert result.status == "document_non_match", result.reason
    assert result.reason is None and result.report is not None
    assert result.report.disclosure.receipt == CORRECTION
    value = result.report.value
    assert isinstance(value, CashValue)
    assert value.as_of == date(2026, 9, 30) and value.basis == "standalone"
    assert value.raw_amount.raw_value == "574,496,085" and value.raw_amount.unit == "원"
    assert value.amount_krw == 574_496_085 and value.currency == "KRW"
    assert value.evidence.receipt_number == CORRECTION
    comparison = result.report.statement_comparison
    assert comparison is not None and comparison.status == "matched"
    assert comparison.cash_flow is not None and comparison.cash_flow.amount_krw == 574_496_085
    assert result.to_dict()["latest_correction_verified"] is True
    assert result.validity is not None
    binding = result.validity["correction_binding"]
    assert isinstance(binding, dict) and binding["relation_status"] == "metadata_consistent"
    web = binding["web_observation"]
    assert (web["original_receipt"], web["correction_receipt"]) == (ORIGINAL, CORRECTION)
    assert web["first_submitted_on"] == web["corrected_on"] == "2026-11-16"
    assert binding["original"]["failure"] == "cash_statement_amount_mismatch"
    assert binding["original"]["amount_krw"] is None
    original = binding["original"]["statement_comparison"]
    assert original["cash_flow"]["amount_krw"] == "611796085"
    assert original["difference_krw"] == "-37300000"


def test_sls_matching_errata_for_another_period_cannot_authorize_the_correction() -> None:
    result = _replay(wrong_period=True)
    assert result.status == "needs_review" and result.report is None
    assert result.reason == "correction_binding_unresolved:report_period_mismatch"
    audit = result.to_dict()
    assert audit["selected_receipt"] is None and audit["selected_report"] is None
    assert audit["latest_correction_verified"] is False
