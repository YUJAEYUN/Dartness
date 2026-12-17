"""Modified real-development input; synthetic executors, no actual model evaluation."""

from dataclasses import replace
from datetime import date
from decimal import Decimal

import pytest

from dartness.cash.contract import CashValue
from dartness.cash_report import inspect_cash_report
from dartness.disclosures.section import find_balance_section
from dartness.review.interpretation import AgentRole, AgentRun, InterpretationTask
from tests.cash.workflows.test_cash_report import ARCHIVE, NOW, QUERY, D, main_bytes, packed
from tests.review.test_interpretation import response

EXTRA = "<TABLE><TR><TD>irrelevant extra table</TD></TR></TABLE>"


def modified_archive() -> bytes:
    raw = main_bytes()
    section = find_balance_section(raw, D.corp_code, "individual")
    changed = section.text.replace("</TABLE-GROUP>", EXTRA + "</TABLE-GROUP>")
    assert changed != section.text
    return packed(raw.replace(section.text.encode(), changed.encode()))


def choose_original_tables(t: InterpretationTask, role: AgentRole) -> AgentRun:
    return AgentRun(role, response(t, end=t.source_text.index(EXTRA)), "synthetic")


def unexpected_call(t: InterpretationTask, role: AgentRole) -> AgentRun:
    raise AssertionError("valid code path or invalid source must not call a model")


def test_code_success_does_not_call_an_agent_or_change_default_json() -> None:
    result = inspect_cash_report(
        D, QUERY, "individual", Decimal(0), ARCHIVE, NOW, interpreter=unexpected_call
    )
    assert isinstance(result.value, CashValue)
    assert result.value.amount_krw == Decimal("43972786132")
    assert "interpretation_audit" not in result.to_dict()


def test_agreed_original_region_still_uses_existing_source_answer() -> None:
    archive = modified_archive()
    before = inspect_cash_report(D, QUERY, "individual", Decimal(0), archive, NOW)
    assert before.status == "needs_review"
    result = inspect_cash_report(
        D,
        QUERY,
        "individual",
        Decimal("50000000000"),
        archive,
        NOW,
        interpreter=choose_original_tables,
    )
    assert isinstance(result.value, CashValue)
    assert result.value.amount_krw == Decimal("43972786132")
    assert result.status == "document_non_match"
    assert result.interpretation_audit is not None
    assert result.interpretation_audit.status == "grounded_selection"
    assert result.to_dict()["latest_correction_verified"] is False


@pytest.mark.parametrize("bad_date", [False, True])
def test_agreement_cannot_bypass_missing_unit_or_requested_period(bad_date: bool) -> None:
    archive = modified_archive()
    if not bad_date:
        raw = main_bytes()
        section = find_balance_section(raw, D.corp_code, "individual")
        changed = section.text.replace("(단위 : 원)", "(단위 : 미확인)").replace(
            "</TABLE-GROUP>", EXTRA + "</TABLE-GROUP>"
        )
        archive = packed(raw.replace(section.text.encode(), changed.encode()))
    query = replace(QUERY, as_of=date(2022, 12, 31)) if bad_date else QUERY
    result = inspect_cash_report(
        D, query, "individual", Decimal(0), archive, NOW, interpreter=choose_original_tables
    )
    assert result.interpretation_audit is not None
    assert result.interpretation_audit.status == "grounded_selection"
    assert result.status == "needs_review"
    assert result.to_dict()["amount_krw"] is None


def test_two_agents_agreeing_on_bad_structure_does_not_certify_financial_data() -> None:
    result = inspect_cash_report(
        D,
        QUERY,
        "individual",
        Decimal(0),
        modified_archive(),
        NOW,
        interpreter=lambda t, role: AgentRun(role, response(t), "synthetic"),
    )
    assert result.interpretation_audit is not None
    assert result.interpretation_audit.selection is not None
    assert result.status == "needs_review" and result.to_dict()["amount_krw"] is None


def test_unsupported_source_is_not_delegated() -> None:
    result = inspect_cash_report(
        D, QUERY, "individual", Decimal(0), packed(b"invalid"), NOW, interpreter=unexpected_call
    )
    assert result.status == "needs_review" and result.interpretation_audit is None
