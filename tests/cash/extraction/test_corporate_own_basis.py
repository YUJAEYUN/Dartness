"""Approved own-company scope; existing source gold and synthetic negative mutations."""

import json
from dataclasses import replace
from decimal import Decimal
from pathlib import Path

import pytest
from openpyxl import load_workbook

from dartness.cash.contract import CashQuery, CashValue
from dartness.cash.workbook import write_cash_report_workbook
from dartness.cash.workflows.universe import collect_universe_cash
from dartness.cash_report import inspect_cash_report
from dartness.universe_cash_runner import parse_plan
from tests.cash.workflows.test_cash_report import ARCHIVE, NOW, QUERY, D, main_bytes, packed
from tests.cash.workflows.test_universe_cash import Sources
from tests.cash.workflows.test_universe_cash_runner import config


def test_real_report_own_scope_keeps_existing_gold_and_honest_label(tmp_path: Path) -> None:
    result = inspect_cash_report(D, QUERY, "standalone", Decimal("40000000000"), ARCHIVE, NOW)
    assert result.status == "document_match" and isinstance(result.value, CashValue)
    assert result.value.basis == "standalone"
    assert result.value.amount_krw == Decimal("43972786132")
    assert result.section is not None and "BS_S" in result.value.evidence.locator
    path = tmp_path / "own.xlsx"
    write_cash_report_workbook(result, path)
    sheet = load_workbook(path).worksheets[0]
    assert sheet.max_column == 3
    assert sheet["C3"].value == "2025.12.31 · 법인 자체"
    assert Decimal(str(sheet["B3"].value)) == Decimal("439.72786132")
    assert sheet["A3"].hyperlink is None
    assert "근거 위치 확인 필요" in sheet["B3"].comment.text
    assert result.to_dict()["source_url"] == D.source_url
    assert sheet["A3"].alignment.horizontal == "left"
    assert sheet["A3"].font.sz == 10


@pytest.mark.parametrize("mutation", ["consolidated", "unknown", "company", "unit", "date"])
def test_generic_own_request_does_not_bypass_source_checks(mutation: str) -> None:
    raw = main_bytes()
    query = QUERY
    if mutation == "consolidated":
        raw = raw.replace(b"{XBRL}BS_S", b"{XBRL}BS_C")
    elif mutation == "unknown":
        raw = raw.replace(b"{XBRL}BS_S", b"{XBRL}UNKNOWN")
    elif mutation == "company":
        raw = raw.replace(b'AREGCIK="00113128"', b'AREGCIK="00000001"', 1)
    elif mutation == "unit":
        raw = raw.replace("(단위 : 원)".encode(), "(단위 : 미확인)".encode())
        assert raw != main_bytes()
    else:
        query = replace(QUERY, as_of=QUERY.as_of.replace(year=2000))
    result = inspect_cash_report(D, query, "standalone", Decimal(0), packed(raw), NOW)
    assert result.status == "needs_review"
    assert not isinstance(result.value, CashValue)
    assert result.to_dict()["amount_krw"] is None


def test_generic_own_basis_cannot_answer_consolidated_request() -> None:
    result = inspect_cash_report(
        D,
        CashQuery(D.corp_code, QUERY.as_of, "consolidated"),
        "standalone",
        Decimal(0),
        ARCHIVE,
        NOW,
    )
    assert result.status == "needs_review" and not isinstance(result.value, CashValue)


def test_missing_subtype_collects_source_and_verifies_own_group() -> None:
    source = Sources()
    result = collect_universe_cash(
        replace(source.plan(), basis_by_corp=()), fetch=source.fetch, web=source.web
    )
    entry = result.survey.entries[0]
    assert entry.result is not None and entry.result.report is not None
    assert isinstance(entry.result.report.value, CashValue)
    assert entry.result.report.value.basis == "standalone"
    assert entry.result.report.value.amount_krw == Decimal(700)
    assert any(endpoint == "document.xml" for endpoint, _ in source.calls)
    assert result.survey.counts["not_processed"] == 2


def test_pilot_parser_allows_missing_subtype_only_for_own_scope() -> None:
    data = config()
    data["basis_by_corp"] = {}
    plan = parse_plan(json.dumps(data), "2026-03-18")
    assert plan.scope == "standalone" and plan.basis_by_corp == ()
    data["scope"] = "consolidated"
    with pytest.raises(ValueError, match="confirmed_public_pilot_targets"):
        parse_plan(json.dumps(data), "2026-03-18")
