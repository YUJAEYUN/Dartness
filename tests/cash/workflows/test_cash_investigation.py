"""Additional evidence can explain holds. It cannot replace an original document value."""

import json
from dataclasses import replace
from datetime import date
from decimal import Decimal
from io import BytesIO
from zipfile import ZipFile

import pytest

from dartness.cash.extraction.candidates import StoredCashReport
from dartness.cash.verification.statement_review import StatementReviewTask
from dartness.cash.workflows.investigation import investigate_held_cash
from dartness.cash.workflows.latest import query_latest_cash
from dartness.disclosures.responses import DartQuotaExceeded
from dartness.review.interpretation import AgentRun
from tests.cash.verification.test_cash_statement_comparison import paired_report
from tests.cash.workflows.test_cash_filing_selection import latest
from tests.cash.workflows.test_latest_cash import CORP, body, history_for, request, synthetic
from tests.cash.workflows.test_latest_cash_cell_review import sample
from tests.disclosures.test_dart_collect import archive
from tests.disclosures.test_xbrl_facts import fact, instance
from tests.review.test_statement_review import answer

CLOSING = "dart:CashAndCashEquivalentsAtEndOfPeriodCf"
OPENING = "dart:CashAndCashEquivalentsAtBeginningOfPeriodCf"
EXCHANGE = "ifrs-full:EffectOfExchangeRateChangesOnCashAndCashEquivalents"
PRIOR = "20260515000001"
MARCH, SEPT = date(2026, 3, 31), date(2026, 9, 30)


def xbrl(end: date = SEPT, *, missing: bool = False, closing: str = "292306395") -> bytes:
    # Synthetic data mirrors the two separate-company Celestra cash-flow equations.
    march = end == MARCH
    amounts = fact("292306395" if march else "232751377")
    amounts += fact("90286724", name=OPENING) + fact(closing, name=CLOSING)
    amounts += fact(
        "5248841" if march else "-1294775106",
        name="ifrs-full:CashFlowsFromUsedInOperatingActivities",
        context="ytd",
    )
    amounts += fact(
        "300000000", name="ifrs-full:CashFlowsFromUsedInInvestingActivities", context="ytd"
    )
    amounts += fact(
        "-103294611", name="ifrs-full:CashFlowsFromUsedInFinancingActivities", context="ytd"
    )
    if not missing:
        amounts += fact("65441", name=EXCHANGE, context="ytd")
    xml = instance(amounts, corp_code=CORP, period_end=end).decode()
    segment = xml[
        xml.index("<xbrli:context") : xml.index("</xbrli:context>") + len("</xbrli:context>")
    ]
    duration = segment.replace('"own"', '"ytd"').replace(
        f"<xbrli:instant>{end}</xbrli:instant>",
        f"<xbrli:startDate>2026-01-01</xbrli:startDate><xbrli:endDate>{end}</xbrli:endDate>",
    )
    return archive({f"entity{CORP}_{end}.xbrl": xml.replace(segment, segment + duration).encode()})


def earlier() -> StoredCashReport:
    src = synthetic(True)
    row = replace(
        src.disclosure,
        receipt=PRIOR,
        report_name="분기보고서 (2026.03)",
        filed_on=date(2026, 5, 15),
    )
    with ZipFile(BytesIO(src.archive)) as z:
        raw = z.read(src.disclosure.receipt + ".xml").decode()
    for before, after in (
        ("20260930", "20260331"),
        ("09월30일", "03월31일"),
        ("2026.09.30", "2026.03.31"),
        ("3분기", "1분기"),
    ):
        raw = raw.replace(before, after)
    return StoredCashReport(row, archive({PRIOR + ".xml": raw.encode()}))


def test_held_filing_looks_up_only_the_pinned_receipt_and_keeps_the_hold() -> None:
    src = sample()
    result = latest(src, body(src))
    before = result.to_dict()
    calls = []

    def fetch(endpoint: str, params: dict[str, str]) -> bytes:
        calls.append((endpoint, params))
        return xbrl()

    evidence = investigate_held_cash(result, fetch)
    assert calls == [("fnlttXbrl.xml", {"rcept_no": src.disclosure.receipt, "reprt_code": "11014"})]
    assert evidence["status"] == "needs_review"
    assert evidence["reason"] == result.reason
    assert evidence["receipt"] == src.disclosure.receipt
    assert evidence["current"]["balance"] == "232751377"
    assert evidence["current"]["closing"] == "292306395"
    assert result.to_dict() == before and result.report is None


def test_previous_figures_reach_an_independent_reader_without_current_answers() -> None:
    src, old = paired_report(), earlier()
    result = query_latest_cash(
        request(None),
        CORP,
        "standalone",
        Decimal(50000000000),
        history_for((src.disclosure, old.disclosure)),
        (src,),
        (body(src),),
        latest_period_only=True,
    )
    before = result.to_dict()
    prompts = []

    def read(task: StatementReviewTask) -> AgentRun:
        prompts.append(json.loads(task.prompt()))
        return answer(task)

    def fetch(endpoint: str, params: dict[str, str]) -> bytes:
        if params["rcept_no"] == PRIOR:
            assert params["reprt_code"] == "11013"
            return xbrl(MARCH)
        return xbrl()

    evidence = investigate_held_cash(result, fetch, previous=old, reader=read)
    assert evidence["comparison"] == {
        "unexplained": "1300023947",
        "repeats_closing": True,
        "repeats_activities": False,
    }
    (prompt,) = prompts
    assert prompt["prior_period"]["receipt"] == PRIOR
    assert prompt["prior_period"]["operating"] == "5248841"
    assert "1300023947" not in str(prompt) and "50000000000" not in str(prompt)
    assert evidence["review"] is not None
    assert evidence["review"]["status"] == "same_cells"
    assert result.status == "needs_review" and result.to_dict() == before


def test_missing_exchange_effect_is_never_zero() -> None:
    src = paired_report()
    report = latest(src, body(src))
    audit = investigate_held_cash(report, lambda *_: xbrl(missing=True))
    assert audit["comparison"] is None
    assert audit["current"]["flow"] is None
    assert audit["status"] == "needs_review"


def test_changed_source_unlisted_prior_and_accepted_reports_cannot_spend_requests() -> None:
    src = sample()
    held = latest(src, body(src))
    different = synthetic(True)

    def forbidden(*_: object) -> bytes:
        pytest.fail("unverified or unrelated filing")

    for case in [
        latest(src),
        latest(different, body(different)),
        replace(held, inputs=(different,)),
    ]:
        with pytest.raises(ValueError):
            investigate_held_cash(case, forbidden)
    with pytest.raises(ValueError):
        investigate_held_cash(held, forbidden, previous=earlier())


def test_provider_stop_propagates_and_conflicting_source_is_never_certified() -> None:
    src = paired_report()
    held = latest(src, body(src))

    def stop(*_: object) -> bytes:
        raise DartQuotaExceeded()

    with pytest.raises(DartQuotaExceeded):
        investigate_held_cash(held, stop)
    audit = investigate_held_cash(held, lambda *_: xbrl(closing="232751377"))
    assert audit["native_comparison"] == "mismatch" and audit["comparison"] is None
    assert held.status == "needs_review"
