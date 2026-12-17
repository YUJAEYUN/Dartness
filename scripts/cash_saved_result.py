"""Check saved query conditions and reported amounts before combining or summarizing."""

import re
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import cast

from dartness.cash.contract import (
    FINANCIAL_API_ENDPOINT,
    CashBasis,
    CashScope,
    bases_for_scope,
    validate_cash_minimum,
)
from dartness.disclosures.bundle import collection_integer, collection_object
from dartness.finance.amounts import AmountInput, NormalizedAmount, normalize_krw_amount
from dartness.query.contract import QueryRun, SnapshotMode, SnapshotRequest


def required_text(value: object) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError("cash_assembly_expected_text")
    return value


def won_amount(value: object) -> Decimal:
    try:
        amount = Decimal(required_text(value))
    except InvalidOperation as error:
        raise ValueError("cash_assembly_invalid_amount") from error
    if not amount.is_finite() or abs(amount.adjusted()) > 24:
        raise ValueError("cash_assembly_invalid_amount")
    return amount


@dataclass(frozen=True)
class SavedCashConditions:
    query: QueryRun
    minimum: Decimal
    scope: CashScope

    def check_intake(self, intake: dict[str, object]) -> None:
        source = intake.get("source")
        if not isinstance(source, str):
            raise ValueError("cash_review_scalar_required")
        fields = collection_object(intake.get("conditions"))
        request = self.query.request
        expected: dict[str, object] = {
            "mode": request.mode,
            "max_age_months": request.max_age_months,
            "scope": self.scope,
            "universe": "listed_current",
        }
        if request.as_of:
            expected["as_of"] = request.as_of.isoformat()
        elif "as_of" in fields:
            raise ValueError("cash_review_intake_mismatch")
        for key, value in (
            ("include_review", request.include_review),
            ("operator", "gte"),
            ("query_type", "cash"),
        ):
            if key in fields:
                expected[key] = value
        if (
            source != "confirmed_runtime_intake"
            or won_amount(collection_object(fields.get("minimum_krw")).get("value")) != self.minimum
        ):
            raise ValueError("cash_review_intake_mismatch")
        for key, wanted in expected.items():
            field = collection_object(fields.get(key))
            saved = field.get("value")
            if type(saved) is not type(wanted) or saved != wanted:
                raise ValueError("cash_review_intake_mismatch")
        if "confirmed_dates" in intake and intake["confirmed_dates"] != {
            "execution_date": self.query.execution_date.isoformat(),
            "anchor_date": self.query.anchor_date.isoformat(),
            "earliest_date": self.query.earliest_date.isoformat(),
        }:
            raise ValueError("cash_review_confirmed_dates_mismatch")

    def check_assembly(self, assembly: dict[str, object]) -> None:
        if (
            won_amount(assembly.get("minimum_krw")) != self.minimum
            or assembly.get("scope") != self.scope
            or assembly.get("execution_date") != self.query.execution_date.isoformat()
            or collection_integer(assembly.get("max_age_months"))
            != self.query.request.max_age_months
        ):
            raise ValueError("cash_review_assembly_mismatch")

    def check_period(
        self, result: dict[str, object], report: dict[str, object], actual: date
    ) -> None:
        anchor = self.query.anchor_date
        earliest = self.query.earliest_date
        if (
            not earliest <= actual <= anchor
            or result.get("earliest_date") != earliest.isoformat()
            or result.get("requested_as_of") != anchor.isoformat()
            or report.get("requested_as_of") != anchor.isoformat()
            or report.get("request_mode") != self.query.request.mode
            or report.get("is_prior") is not (actual < anchor)
        ):
            raise ValueError("cash_review_period_mismatch")


def read_saved_conditions(survey: dict[str, object], intake: object) -> SavedCashConditions:
    mode = required_text(survey.get("mode"))
    scope = required_text(survey.get("scope"))
    include = survey.get("include_review_requested", False)
    if scope not in ("standalone", "consolidated") or type(include) is not bool:
        raise ValueError("cash_review_conditions_mismatch")
    observed = datetime.fromisoformat(required_text(survey.get("executed_at")))
    anchor = date.fromisoformat(required_text(survey.get("requested_as_of")))
    request = SnapshotRequest(
        "cash",
        cast(SnapshotMode, mode),
        collection_integer(survey.get("max_age_months")),
        anchor if mode == "as_of" else None,
        include,
    )
    query = QueryRun(request, observed)
    if query.anchor_date != anchor:
        raise ValueError("cash_review_anchor_mismatch")
    minimum = won_amount(survey.get("minimum_krw"))
    validate_cash_minimum(minimum)
    conditions = SavedCashConditions(query, minimum, cast(CashScope, scope))
    if intake is not None:
        conditions.check_intake(collection_object(intake))
    return conditions


def _saved_amount(row: dict[str, object], expected: Decimal) -> AmountInput:
    raw = AmountInput(required_text(row.get("raw_amount")), required_text(row.get("unit")))
    quote = normalize_krw_amount(raw)
    if (
        not isinstance(quote, NormalizedAmount)
        or quote.amount_krw != expected
        or ("amount_krw" in row and won_amount(row["amount_krw"]) != expected)
    ):
        raise ValueError("cash_review_amount_mismatch")
    return raw


@dataclass(frozen=True)
class SavedCashClaim:
    """Internally consistent fields. Assembly must still replay the archived filing."""

    receipt: str
    basis: CashBasis
    statement: str
    locator: str
    as_of: date
    amount: Decimal
    raw_amount: AmountInput
    source: str
    document: AmountInput | None


def _check_statement_comparison(report: dict[str, object]) -> None:
    """Check the saved amounts before projecting a row without its archive."""
    if "statement_comparison" not in report:
        return
    comparison = collection_object(report["statement_comparison"])
    if comparison.get("status") == "not_compared":
        if set(comparison) != {"status", "reason"}:
            raise ValueError("cash_review_amount_mismatch")
        required_text(comparison["reason"])
        return
    if comparison.get("status") != "matched" or won_amount(comparison.get("difference_krw")) != 0:
        raise ValueError("cash_review_amount_mismatch")
    native = collection_object(report.get("document_amount", report))
    balance = collection_object(comparison.get("balance_sheet"))
    flow = collection_object(comparison.get("cash_flow"))
    if (
        not re.fullmatch(r"[a-f0-9]{64}", str(report.get("document_sha256")))
        or balance.get("raw_amount") != native.get("raw_amount")
        or required_text(balance.get("locator")) != native.get("locator")
        or required_text(flow.get("locator")) == balance.get("locator")
    ):
        raise ValueError("cash_review_amount_mismatch")
    amount = won_amount(report.get("amount_krw"))
    for cell in (balance, flow):
        if (
            won_amount(cell.get("amount_krw")) != amount
            or cell.get("unit") != native.get("unit")
            or cell.get("as_of") != report.get("actual_as_of")
            or cell.get("document_sha256") != report.get("document_sha256")
        ):
            raise ValueError("cash_review_amount_mismatch")
        _saved_amount(cell, amount)


def _check_no_conflict(
    entry: dict[str, object], result: dict[str, object], report: dict[str, object]
) -> None:
    table = collection_object(report.get("table_link", {}))
    api = collection_object(result.get("financial_api", {}))
    if (
        entry.get("reason") is not None
        or entry.get("review_reason") is not None
        or result.get("reason") is not None
        or report.get("viewer_conflict") is not None
        or table.get("failure") in ("document_viewer_amount_mismatch", "api_viewer_amount_mismatch")
        or api.get("path") == "needs_review"
        or api.get("difference_krw") is not None
        or api.get("review_reason") is not None
        or api.get("conflicting_amounts_krw") is not None
        or api.get("document_amount_check") == "mismatch"
    ):
        raise ValueError("cash_review_amount_mismatch")
    _check_statement_comparison(report)


def read_saved_claim(
    result: dict[str, object],
    report: dict[str, object],
    entry: dict[str, object],
    conditions: SavedCashConditions,
) -> SavedCashClaim:
    _check_no_conflict(entry, result, report)
    status = entry.get("status")
    code = required_text(entry.get("corp_code"))
    receipt = required_text(report.get("receipt"))
    basis = required_text(report.get("basis"))
    statement = required_text(report.get("source_statement", "balance_sheet"))
    actual = date.fromisoformat(required_text(report.get("actual_as_of")))
    amount = won_amount(report.get("amount_krw"))
    source = f"https://dart.fss.or.kr/dsaf001/main.do?rcpNo={receipt}"
    locator = required_text(report.get("locator"))
    document = report.get("document_amount")
    if (
        re.fullmatch(r"[0-9]{14}", receipt) is None
        or result.get("selected_receipt") != receipt
        or report.get("source_url") != source
        or report.get("corp_code") != code
        or result.get("status") != status
        or report.get("status") != status
        or report.get("failure") is not None
        or statement not in ("balance_sheet", "cash_flow")
        or (document is not None and not locator.startswith(f"{FINANCIAL_API_ENDPOINT}/"))
    ):
        raise ValueError("cash_review_result_row_mismatch")
    conditions.check_period(result, report, actual)
    if (
        basis not in bases_for_scope(conditions.scope)
        or result.get("basis") != basis
        or report.get("currency") != "KRW"
        or report.get("requested_currency", "KRW") != "KRW"
        or won_amount(result.get("minimum_krw")) != conditions.minimum
        or won_amount(report.get("minimum_krw")) != conditions.minimum
        or (amount >= conditions.minimum) != (status == "document_match")
    ):
        raise ValueError("cash_review_eligibility_mismatch")
    return SavedCashClaim(
        receipt,
        cast(CashBasis, basis),
        statement,
        locator,
        actual,
        amount,
        _saved_amount(report, amount),
        source,
        _saved_amount(collection_object(document), amount) if document is not None else None,
    )
