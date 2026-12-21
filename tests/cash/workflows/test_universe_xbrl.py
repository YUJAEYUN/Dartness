"""Synthetic full-history batches with separate native and XBRL ZIP responses."""

import json
from datetime import date
from decimal import Decimal
from hashlib import sha256

import pytest

from dartness.cash.contract import CashValue
from dartness.cash.workflows.universe import (
    UniverseCashPlan,
    UniverseCashResult,
    collect_universe_cash,
)
from dartness.disclosures.history import FilingHistory
from dartness.disclosures.responses import CollectionError
from dartness.query.contract import SnapshotRequest
from tests.cash.verification.test_cash_statement_comparison import FLOW
from tests.cash.workflows.test_cash_survey import roster, source
from tests.cash.workflows.test_latest_cash import NOW
from tests.cash.workflows.test_latest_cash_guards import archive_with
from tests.cash.workflows.test_periodic_notice_scope import OVERSEAS
from tests.disclosures.test_dart_collect import archive
from tests.disclosures.test_xbrl_facts import MEMBER, PERIOD_END, fact, instance

# source() has a BS_S cash row with 700 won on 2026-09-30 and 600 on 2025-12-31.
RECEIPT = "20261116000001"
LATEST = SnapshotRequest("cash", "latest", 12)


def collect(
    response: bytes | CollectionError,
    *,
    request: SnapshotRequest = LATEST,
    full: bool = True,
    notice: bool = True,
    unreadable: bool = False,
    closing: str | None = None,
    budget: int = 3,
) -> UniverseCashResult:
    universe = roster()
    native = source(universe.companies[0])
    assert isinstance(native.history, FilingHistory)
    page = json.loads(native.history.responses[-1].payload)
    if notice:
        row = {**page["list"][0], "report_nm": OVERSEAS, "rcept_no": "20261120000002"}
        page["list"].insert(0, {**row, "rcept_dt": "20261120"})
        page["total_count"] = 2
    report = native.reports[0]
    if unreadable:
        report = archive_with(report, b">700<", b">-<")
    if closing is not None:
        flow = FLOW.replace("292,306,395", closing)
        report = archive_with(report, b"</BODY>", flow.encode() + b"</BODY>")
    calls = []

    def fetch(endpoint: str, params: dict[str, str]) -> bytes:
        calls.append(endpoint)
        if endpoint == "list.json":
            return json.dumps(page).encode()
        if endpoint == "document.xml":
            assert params == {"rcept_no": RECEIPT}
            return report.archive
        assert endpoint == "fnlttXbrl.xml"
        assert params == {"rcept_no": RECEIPT, "reprt_code": "11014"}
        if isinstance(response, CollectionError):
            raise response
        return response

    plan = UniverseCashPlan(
        request,
        "standalone",
        Decimal(650),
        date(2026, 11, 1),
        max_api_requests=budget,
        max_web_requests=1,
        max_companies=1,
        max_reports_per_company=1,
        target_codes=("00000001",),
    )
    result = collect_universe_cash(
        plan,
        fetch=fetch,
        web=lambda _: native.bodies[0].payload,
        clock=lambda: NOW,
        prepared_universe=universe,
        full_company_history=full,
    )
    assert result.api_requests == len(calls)
    assert calls in (
        ["list.json", "document.xml"],
        ["list.json", "document.xml", "fnlttXbrl.xml"],
    )
    return result


def test_latest_batch_crosschecks_the_report_after_a_notice_and_keeps_native_cash() -> None:
    payload = archive({MEMBER: instance(fact("700") + fact("600", context="group"))})
    batch = collect(payload)
    assert batch.stop_reason is None and batch.api_requests == 3
    entry = batch.survey.entries[0]
    assert entry.status == "document_match"
    result = entry.result
    assert result is not None and result.report is not None
    assert result.report.disclosure.receipt == RECEIPT
    assert isinstance(result.report.value, CashValue)
    assert result.report.value.as_of == PERIOD_END and result.report.value.amount_krw == Decimal(
        700
    )
    assert result.validity is not None
    evidence = result.validity["xbrl"]
    assert isinstance(evidence, dict) and evidence["status"] == "matched"
    assert evidence["archive_sha256"] == sha256(payload).hexdigest()


@pytest.mark.parametrize(
    "xml",
    [
        pytest.param(instance(fact("701")), id="amount-differs-by-one-won"),
        pytest.param(instance(fact("700") * 2), id="duplicate-balance"),
        pytest.param(instance(fact("700", context="group")), id="consolidated-only"),
        pytest.param(instance(fact("700"), period_end=date(2025, 12, 31)), id="prior-instant"),
        pytest.param(instance(fact("700", unit="usd")), id="wrong-currency"),
    ],
)
def test_conflicting_or_inapplicable_facts_leave_no_verified_value(xml: bytes) -> None:
    batch = collect(archive({MEMBER: xml}))
    assert batch.stop_reason is None
    entry = batch.survey.entries[0]
    assert entry.status == "needs_review" and entry.reason
    assert entry.result is not None
    assert entry.result.report is None or not isinstance(entry.result.report.value, CashValue)
    assert batch.api_requests == 3


def test_xbrl_alone_cannot_supply_a_missing_native_amount() -> None:
    batch = collect(archive({MEMBER: instance(fact("700"))}), notice=False, unreadable=True)
    entry = batch.survey.entries[0]
    assert entry.status == "needs_review" and (entry.reason or "").startswith("source_incomplete:")
    assert entry.result is not None and entry.result.report is None
    assert batch.api_requests == 3


@pytest.mark.parametrize(
    "response,reason",
    [
        (b"<result><status>010</status></result>", "authentication"),
        (CollectionError("network_error"), "network_error"),
    ],
)
def test_provider_stop_during_xbrl_counts_the_attempt_and_prevents_success(
    response: bytes | CollectionError, reason: str
) -> None:
    batch = collect(response)
    assert batch.stop_reason == reason and batch.api_requests == 3
    assert batch.survey.entries[0].status == "not_processed"


def test_exhausted_budget_cannot_skip_the_required_crosscheck() -> None:
    batch = collect(archive({MEMBER: instance(fact("700"))}), budget=2)
    assert batch.api_requests == 2
    assert batch.survey.entries[0].status == "needs_review"


@pytest.mark.parametrize(
    "request_mode,full,notice",
    [
        (LATEST, False, True),
        (SnapshotRequest("cash", "as_of", 0, PERIOD_END), True, True),
        (LATEST, True, False),
    ],
)
def test_other_paths_keep_the_native_result_without_an_extra_request(
    request_mode: SnapshotRequest, full: bool, notice: bool
) -> None:
    batch = collect(
        CollectionError("network_error"), request=request_mode, full=full, notice=notice
    )
    assert batch.stop_reason is None and batch.api_requests == 2
    assert batch.survey.entries[0].status == "document_match"


def absent_xbrl(status: str) -> bytes:
    message = {"013": "조회된 데이타가 없습니다.", "014": "파일이 존재하지 않습니다."}[status]
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        f"<result><status>{status}</status><message>{message}</message></result>"
    ).encode()


@pytest.mark.parametrize("status", ["013", "014"])
def test_official_xbrl_absence_requires_two_matching_native_statements(status: str) -> None:
    response = absent_xbrl(status)
    batch = collect(response, closing="700")
    assert batch.stop_reason is None
    entry = batch.survey.entries[0]
    assert entry.status == "document_match"
    result = entry.result
    assert result is not None and result.report is not None
    assert isinstance(result.report.value, CashValue)
    assert result.report.value.amount_krw == Decimal(700)
    pair = result.report.statement_comparison
    assert pair is not None and pair.status == "matched"
    assert batch.api_requests == 3 and result.validity is not None
    evidence = result.validity["xbrl"]
    assert isinstance(evidence, dict) and evidence["status"] == "native_pair"


@pytest.mark.parametrize("status", ["013", "014"])
def test_official_xbrl_absence_and_only_one_native_statement_leave_cash_on_hold(
    status: str,
) -> None:
    batch = collect(absent_xbrl(status))
    assert batch.stop_reason is None
    entry = batch.survey.entries[0]
    assert entry.status == "needs_review" and entry.reason
    assert entry.result is None or entry.result.report is None or entry.result.report.value is None
    assert batch.api_requests == 3


@pytest.mark.parametrize(
    "response",
    [
        pytest.param(b"<html><body><status>013</status></body></html>", id="html"),
        pytest.param(b"<other><status>014</status></other>", id="wrong-root"),
        pytest.param(b"<result><status>013</status>", id="truncated-xml"),
        pytest.param(
            b"<result><status>014</status><status>010</status></result>", id="duplicate-status"
        ),
        pytest.param(archive({MEMBER: b"<xbrl>"}), id="malformed-instance"),
        pytest.param(archive({MEMBER: instance(fact("700") * 2)}), id="duplicate-balance"),
    ],
)
def test_invalid_xbrl_response_cannot_enable_native_pair_fallback(response: bytes) -> None:
    batch = collect(response, closing="700")
    entry = batch.survey.entries[0]
    assert entry.status in ("needs_review", "not_processed") and entry.reason
    assert entry.result is None or entry.result.report is None or entry.result.report.value is None
    assert batch.api_requests == 3


def test_missing_native_row_keeps_comparable_fact_for_review_only() -> None:
    batch = collect(archive({MEMBER: instance(fact("700"))}), notice=False, unreadable=True)
    held = batch.survey.entries[0]
    assert held.status == "needs_review"
    assert held.result is not None and held.result.report is None and held.result.validity
    evidence = held.result.validity["xbrl"]
    assert isinstance(evidence, dict) and evidence["status"] == "needs_review"
    rows = evidence["facts"]
    assert isinstance(rows, list) and len(rows) == 1 and rows[0]["amount"] == "700"


def test_same_balance_but_different_xbrl_flow_blocks_publication() -> None:
    flow = fact("701", name="dart:CashAndCashEquivalentsAtEndOfPeriodCf")
    batch = collect(archive({MEMBER: instance(fact("700") + flow)}))
    held = batch.survey.entries[0]
    assert held.status == "needs_review" and held.reason == "xbrl_cash_fact_conflict"
    assert held.result is not None and held.result.report is None
    from dartness.cash.workflows.survey import cash_review_row

    message = cash_review_row("가람", held.status, held.reason)[2]
    assert "XBRL" in message and "다릅니다" in message


@pytest.mark.parametrize(
    "extra",
    [
        fact("701", unit="unknown"),
        fact("701").replace('decimals="0"', 'xsi:nil="true"'),
        fact("701").replace('decimals="0"', 'xsi:nil="invalid"'),
    ],
)
def test_an_unusable_duplicate_cannot_leave_one_apparently_unique_balance(extra: str) -> None:
    result = collect(archive({MEMBER: instance(fact("700") + extra)}))
    held = result.survey.entries[0]
    assert held.status == "needs_review"
    assert held.result and held.result.report is None
