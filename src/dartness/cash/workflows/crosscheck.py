"""Corroborate only the selected native filing. Never manufacture a cash row from XBRL."""

from __future__ import annotations

from dataclasses import asdict, dataclass, replace
from hashlib import sha256
from typing import TYPE_CHECKING
from xml.etree import ElementTree

from dartness.cash.contract import CashTableIssue, CashValue
from dartness.cash.extraction.own_flow import verify_own_flow
from dartness.cash.extraction.xbrl import CashFacts, read_cash_facts
from dartness.cash.workflows.filing_notices import periodic_notice
from dartness.cash.workflows.financial_routing import api_report_code
from dartness.disclosures.responses import CollectionError, read_archive

if TYPE_CHECKING:
    from dartness.cash.workflows.latest import LatestCashResult


@dataclass(frozen=True)
class XbrlSource:
    receipt: str
    report_code: str
    payload: bytes


def _requires_check(result: LatestCashResult) -> bool:
    report = result.report
    # Conflicts and ambiguous column assignments stay with the existing review path.
    if (result.reason or "").startswith("source_incomplete:"):
        return result.table_issue in (CashTableIssue.ACCOUNT, CashTableIssue.AMOUNT_UNIT)
    if (
        report is None
        or not isinstance(report.value, CashValue)
        or report.value.issuer_krw_translation
    ):
        return False
    if report.section and report.section.kind in ("own_statement", "cash_flow"):
        return True
    if result.validity and (
        "correction_binding" in result.validity or "attachment_receipts" in result.validity
    ):
        return True
    return any(
        periodic_notice(row.report_name)
        for row in result.history.replay(result.request.run.executed_at).items
    )


def expected_xbrl(result: LatestCashResult) -> tuple[str, str] | None:
    meta = result.selected_metadata
    if (
        not result.latest_period_only
        or result.request.run.request.mode != "latest"
        or result.request.key.basis == "consolidated"
        or not result.validity
        or meta is None
        or not _requires_check(result)
    ):
        return None
    return str(result.validity["receipt"]), api_report_code(meta)


def xbrl_absence(payload: bytes) -> str | None:
    if len(payload) > 8192 or b"\x00" in payload or b"<!" in payload:
        return None
    try:
        root = ElementTree.fromstring(payload.decode("utf-8-sig"))
    except (UnicodeError, ElementTree.ParseError, ValueError):
        return None
    names = [child.tag for child in root]
    if (
        root.tag != "result"
        or root.attrib
        or (root.text or "").strip()
        or names not in (["status"], ["status", "message"])
        or any(len(node) or node.attrib or (node.tail or "").strip() for node in root)
    ):
        return None
    status = root.findtext("status")
    return status if status in ("013", "014") else None


def _native_pair(result: LatestCashResult, value: CashValue, receipt: str) -> dict[str, object]:
    report = result.report
    meta = result.selected_metadata
    if report is None or meta is None:
        raise ValueError("native_cash_required")
    if report.statement_comparison and report.statement_comparison.status == "matched":
        return {"proof": "statement_comparison"}
    if not report.section or report.section.kind != "own_statement":
        raise ValueError("native_pair_unverified")
    stored = next(item for item in result.inputs if item.disclosure.receipt == receipt)
    document = read_archive(stored.archive)[receipt + ".xml"]
    flow = verify_own_flow(
        document,
        corp_code=result.request.key.corp_code,
        start=meta.period_start,
        end=meta.period_end,
        amount=value.amount_krw,
    )
    if flow["unit"] != value.raw_amount.unit:
        raise ValueError("native_pair_unit_conflict")
    return {"proof": "own_cash_flow", "closing": flow}


def _captured_facts(
    result: LatestCashResult, source: XbrlSource, evidence: dict[str, object]
) -> CashFacts | None:
    meta = result.selected_metadata
    if meta is None:
        raise ValueError("unbound_xbrl_source")
    if status := xbrl_absence(source.payload):
        evidence["provider_status"] = status
        return None
    facts = read_cash_facts(
        source.payload,
        receipt=source.receipt,
        corp_code=result.request.key.corp_code,
        basis="standalone",
        strict_closing=True,
        start=meta.period_start,
        end=meta.period_end,
    )
    rows = facts.closing_facts
    evidence["facts"] = [{**asdict(f), "amount": str(f.amount)} for f in rows]
    return facts


def _compare(result: LatestCashResult, source: XbrlSource, evidence: dict[str, object]) -> str:
    report = result.report
    meta = result.selected_metadata
    facts = _captured_facts(result, source, evidence)
    if report is None or meta is None or result.reason or not isinstance(report.value, CashValue):
        raise ValueError("native_cash_required")
    value = report.value
    if value.as_of != meta.period_end or value.issuer_krw_translation is not None:
        raise ValueError("native_period_or_currency_mismatch")
    evidence["native_amount_krw"] = str(value.amount_krw)
    if facts is None or (report.section and report.section.kind == "own_statement"):
        evidence.update(_native_pair(result, value, source.receipt))
    if facts is None:
        return "native_pair"
    rows = facts.closing_facts
    if len(rows) != len({f.concept for f in rows}):
        raise ValueError("duplicate_cash_facts")
    corresponding = (
        facts.has_closing_fact(value.cell_attributes)
        if value.source_statement == "cash_flow"
        else facts.balance is not None
    )
    if not corresponding:
        raise ValueError("no_corresponding_krw_fact")
    if any(f.currency != "KRW" or f.amount != value.amount_krw for f in rows):
        raise ValueError("cash_fact_conflict")
    return "matched"


def apply_xbrl(result: LatestCashResult, source: XbrlSource) -> LatestCashResult:
    meta = result.selected_metadata
    if (
        not result.validity
        or meta is None
        or source.receipt != result.validity["receipt"]
        or source.report_code != api_report_code(meta)
        or result.request.key.basis == "consolidated"
        or not result.latest_period_only
        or result.request.run.request.mode != "latest"
    ):
        raise ValueError("unbound_xbrl_source")
    audit: dict[str, object] = {
        "receipt": source.receipt,
        "report_code": source.report_code,
        "archive_sha256": sha256(source.payload).hexdigest(),
    }
    validity = {**result.validity, "xbrl": audit}
    try:
        audit["status"] = _compare(result, source, audit)
    except (ValueError, CollectionError) as error:
        audit.update(status="needs_review", reason=str(error))
        if result.reason or result.report is None:
            return replace(result, validity=validity)
        return replace(
            result,
            validity=validity,
            reason="xbrl_" + str(error),
            report=None,
            selected_candidate=None,
        )
    return replace(result, validity=validity)
