"""Validate runtime-extracted conditions; this module does not interpret natural language."""

import hashlib
import json
import re
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Literal, cast

from dartness.cash.contract import CashScope
from dartness.finance.amounts import AmountInput, NormalizedAmount, normalize_krw_amount
from dartness.query.contract import QueryRun, SnapshotMode, SnapshotRequest

type Scalar = str | int | bool
_FIELDS = frozenset(
    {
        "query_type",
        "operator",
        "minimum_krw",
        "mode",
        "as_of",
        "max_age_months",
        "scope",
        "universe",
        "include_review",
    }
)
_DEFAULTS: dict[str, Scalar] = {
    "scope": "standalone",
    "universe": "listed_current",
    "include_review": False,
}
_TYPES = ("cash", "try-assets", "us-bonds", "share-compensation", "stock-collateral-loan")
_CASH_TERM = r"현금\s*및\s*현금성\s*자산|현금"
_CASH_MENTION = re.compile(
    rf"(?<![가-힣])(?:{_CASH_TERM})(?=$|[^가-힣A-Za-z]|"
    r"(?:이|가|의|을|를|은|는|과|와|으로|도|만)(?=$|[^가-힣A-Za-z]))"
)
_CASH_CONTRADICTION = re.compile(
    rf"(?<![가-힣])(?:(?:{_CASH_TERM})\s*(?:[이가은는을를]\s*)?"
    r"(?:아닌|아니라|제외|빼고|말고|외의|외에)|현금\s*및\s*예치금)"
)


@dataclass(frozen=True)
class ExtractedField:
    name: str
    value: Scalar
    quote: str


@dataclass(frozen=True)
class IntakeDraft:
    request: str
    extracted: tuple[ExtractedField, ...]
    answers: tuple[tuple[str, Scalar], ...]
    unresolved: tuple[str, ...]

    def to_dict(self) -> dict[str, object]:
        return {
            "contract_version": "query-intake-v1",
            "request": self.request,
            "extracted": {f.name: {"value": f.value, "quote": f.quote} for f in self.extracted},
            "answers": dict(self.answers),
            "unresolved": list(self.unresolved),
        }


def _unique(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate_json_key")
        result[key] = value
    return result


def _scalar(value: object) -> Scalar:
    if type(value) not in (str, int, bool):
        raise ValueError("scalar_field_required")
    return cast(Scalar, value)


def load_intake(raw: str) -> IntakeDraft:
    if len(raw.encode("utf-8")) > 65536:
        raise ValueError("intake_too_large")
    try:
        data = json.loads(raw, object_pairs_hook=_unique)
    except (json.JSONDecodeError, RecursionError) as error:
        raise ValueError("invalid_intake_json") from error
    if (
        not isinstance(data, dict)
        or set(data)
        != {
            "contract_version",
            "request",
            "extracted",
            "answers",
            "unresolved",
        }
        or data["contract_version"] != "query-intake-v1"
    ):
        raise ValueError("intake_contract_fields_required")
    request, extracted, answers, unresolved = (
        data["request"],
        data["extracted"],
        data["answers"],
        data["unresolved"],
    )
    if not isinstance(request, str) or not request.strip():
        raise ValueError("original_request_required")
    if (
        not isinstance(extracted, dict)
        or not isinstance(answers, dict)
        or set(extracted) - _FIELDS
        or set(answers) - _FIELDS
    ):
        raise ValueError("known_intake_fields_required")
    fields: list[ExtractedField] = []
    for name, item in extracted.items():
        if not isinstance(item, dict) or set(item) != {"value", "quote"}:
            raise ValueError("value_and_quote_required")
        quote = item["quote"]
        if not isinstance(quote, str) or not quote.strip() or quote not in request:
            raise ValueError("exact_request_quote_required")
        fields.append(ExtractedField(name, _scalar(item["value"]), quote))
    if not isinstance(unresolved, list) or any(
        not isinstance(item, str) or not item.strip() for item in unresolved
    ):
        raise ValueError("unresolved_text_list_required")
    return IntakeDraft(
        request,
        tuple(fields),
        tuple((name, _scalar(value)) for name, value in answers.items()),
        tuple(unresolved),
    )


@dataclass(frozen=True)
class Choice:
    value: str | int
    label: str


@dataclass(frozen=True)
class IntakeQuestion:
    field: str
    title: str
    description: str
    choices: tuple[Choice, ...]
    input_kind: str | None
    sha256: str

    def to_dict(self) -> dict[str, object]:
        return {
            "field": self.field,
            "title": self.title,
            "description": self.description,
            "choices": [{"value": c.value, "label": c.label} for c in self.choices],
            "input_kind": self.input_kind,
            "sha256": self.sha256,
            "preselected": None,
        }


@dataclass(frozen=True)
class ConfirmedCashConditions:
    run: QueryRun
    scope: CashScope
    minimum_krw: Decimal


@dataclass(frozen=True)
class IntakeResult:
    draft: IntakeDraft
    status: Literal["needs_input", "blocked", "conditions_complete"]
    summary: tuple[tuple[str, Scalar, str], ...]
    question: IntakeQuestion | None = None
    conditions: ConfirmedCashConditions | None = None
    reason: str | None = None

    def to_dict(self) -> dict[str, object]:
        return {
            "status": self.status,
            "reason": self.reason,
            "draft": self.draft.to_dict(),
            "summary": {k: {"value": v, "origin": origin} for k, v, origin in self.summary},
            "question": self.question.to_dict() if self.question else None,
            "currency": "KRW" if self.conditions else None,
            "collection_executed": False,
            "semantic_interpretation_verified": False,
            "execution_ready": False,
            "dates": {
                "execution_date": self.conditions.run.execution_date.isoformat(),
                "anchor_date": self.conditions.run.anchor_date.isoformat(),
                "earliest_date": self.conditions.run.earliest_date.isoformat(),
            }
            if self.conditions
            else None,
        }


_QUESTIONS: dict[str, tuple[str, str, tuple[Choice, ...], str | None]] = {
    "query_type": (
        "무엇을 조회할까요?",
        "현금 외 유형은 아직 실행할 수 없습니다.",
        (
            Choice("cash", "현금및현금성자산"),
            Choice("try-assets", "TRY 자산"),
            Choice("us-bonds", "미국채권"),
            Choice("share-compensation", "주식보상"),
            Choice("stock-collateral-loan", "주식담보대출"),
        ),
        None,
    ),
    "operator": (
        "금액을 어떤 조건으로 찾을까요?",
        "현재 연결은 ‘이상’ 조건을 지원합니다.",
        (Choice("gte", "이상"),),
        None,
    ),
    "minimum_krw": (
        "최소 금액을 얼마로 할까요?",
        "원 단위로 입력합니다. 예: 500억 원 = 50000000000원.",
        (),
        "decimal_krw",
    ),
    "mode": (
        "어느 시점의 금액을 볼까요?",
        "법인별 최신 자료는 실제 기준일이 서로 다를 수 있습니다.",
        (Choice("latest", "법인별 최신 자료"), Choice("as_of", "같은 기준일로 조회")),
        None,
    ),
    "as_of": (
        "기준일을 지정해 주세요.",
        "재무 금액의 기준일을 YYYY-MM-DD로 입력합니다.",
        (),
        "date",
    ),
    "max_age_months": (
        "기준 날짜보다 얼마나 이전 자료까지 허용할까요?",
        "달력 개월 기준입니다. 최신 모드의 정확히 일치는 실행일 당일 자료만 허용합니다.",
        (Choice(0, "정확히 일치"), Choice(3, "3개월"), Choice(6, "6개월"), Choice(12, "12개월")),
        "nonnegative_integer_months",
    ),
}


def _validate_values(values: dict[str, Scalar], executed_at: datetime) -> None:
    current = QueryRun(SnapshotRequest("cash", "latest", 0), executed_at)
    for name in ("operator", "universe"):
        if name in values and not isinstance(values[name], str):
            raise ValueError(f"{name}_text_required")
    if "query_type" in values and values["query_type"] not in _TYPES:
        raise ValueError("unknown_query_type")
    if "mode" in values and values["mode"] not in ("latest", "as_of"):
        raise ValueError("invalid_mode")
    if "scope" in values and values["scope"] not in ("standalone", "consolidated"):
        raise ValueError("invalid_scope")
    if "include_review" in values and type(values["include_review"]) is not bool:
        raise ValueError("include_review_must_be_boolean")
    if "minimum_krw" in values:
        amount = values["minimum_krw"]
        if not isinstance(amount, str) or not re.fullmatch(r"[0-9]+(?:\.[0-9]+)?", amount):
            raise ValueError("minimum_krw_exact_nonnegative_decimal_string_required")
    months = values.get("max_age_months")
    if months is not None and (type(months) is not int or months < 0):
        raise ValueError("max_age_months_nonnegative_integer_required")
    as_of = None
    if "as_of" in values:
        raw_date = values["as_of"]
        if not isinstance(raw_date, str) or not re.fullmatch(
            r"[0-9]{4}-[0-9]{2}-[0-9]{2}", raw_date
        ):
            raise ValueError("as_of_iso_date_required")
        try:
            as_of = date.fromisoformat(raw_date)
        except ValueError as error:
            raise ValueError("invalid_as_of_date") from error
        if as_of > current.execution_date:
            raise ValueError("as_of_date_in_future")
    if values.get("mode") == "latest" and as_of is not None:
        raise ValueError("latest_cannot_include_as_of")
    if months is not None:
        QueryRun(
            SnapshotRequest("cash", "as_of" if as_of else "latest", months, as_of),
            executed_at,
        )


def _cash_intent_needs_clarification(draft: IntakeDraft) -> bool:
    # Explicit contradictions are a narrow guard. The host still owns semantic review.
    if _CASH_CONTRADICTION.search(draft.request):
        return True
    if "query_type" in dict(draft.answers):
        return False
    quote = next(
        (field.quote.strip() for field in draft.extracted if field.name == "query_type"), ""
    )
    return not any(match.group() == quote for match in _CASH_MENTION.finditer(draft.request))


def evaluate_intake(draft: IntakeDraft, executed_at: datetime) -> IntakeResult:
    if len({item.name for item in draft.extracted}) != len(draft.extracted) or len(
        dict(draft.answers)
    ) != len(draft.answers):
        raise ValueError("duplicate_intake_fields")
    # Revalidate even directly constructed dataclasses; no trusted object shortcut.
    draft = load_intake(json.dumps(draft.to_dict(), ensure_ascii=False))
    values = {item.name: item.value for item in draft.extracted}
    values.update(dict(draft.answers))
    _validate_values(values, executed_at)
    for item in draft.extracted:
        if item.name == "minimum_krw" and item.name not in dict(draft.answers):
            literal = re.fullmatch(
                r"([0-9][0-9,.]*)\s*(원|천\s*원?|백만\s*원?|억\s*원?)", item.quote.strip()
            )
            if literal is None:
                raise ValueError("minimum_krw_quote_requires_explicit_supported_unit")
            unit = literal[2].replace(" ", "")
            if not unit.endswith("원"):
                unit += "원"
            normalized = normalize_krw_amount(AmountInput(literal[1], unit))
            if not isinstance(normalized, NormalizedAmount) or normalized.amount_krw != Decimal(
                cast(str, item.value)
            ):
                raise ValueError("minimum_krw_quote_amount_mismatch")
    summary = {k: (v, "request_extraction") for k, v in values.items()}
    summary.update({k: (v, "user_selection") for k, v in draft.answers})
    for key, value in _DEFAULTS.items():
        if key != "scope" or values.get("query_type") == "cash":
            summary.setdefault(key, (value, "approved_default"))
    entries = tuple((k, v, origin) for k, (v, origin) in sorted(summary.items()))
    blocked = None
    if draft.unresolved:
        blocked = "unresolved_conditions"
    elif "query_type" in values and values["query_type"] != "cash":
        blocked = "query_type_not_implemented"
    elif values.get("query_type") == "cash" and _cash_intent_needs_clarification(draft):
        blocked = "cash_query_intent_needs_clarification"
    elif "operator" in values and values["operator"] != "gte":
        blocked = "comparison_not_implemented"
    elif "universe" in values and values["universe"] != "listed_current":
        blocked = "universe_not_implemented"
    if blocked:
        return IntakeResult(draft, "blocked", entries, reason=blocked)
    order = ["query_type", "operator", "minimum_krw", "mode"]
    if values.get("mode") == "as_of":
        order.append("as_of")
    order.append("max_age_months")
    for field in order:
        if field not in values:
            context = {
                "draft": draft.to_dict(),
                "field": field,
                "execution_date": QueryRun(
                    SnapshotRequest("cash", "latest", 0), executed_at
                ).execution_date.isoformat(),
            }
            digest = hashlib.sha256(
                json.dumps(
                    context, sort_keys=True, ensure_ascii=False, separators=(",", ":")
                ).encode()
            ).hexdigest()
            title, description, choices, input_kind = _QUESTIONS[field]
            return IntakeResult(
                draft,
                "needs_input",
                entries,
                IntakeQuestion(
                    field,
                    title,
                    description,
                    choices,
                    input_kind,
                    digest,
                ),
            )
    run = QueryRun(
        SnapshotRequest(
            "cash",
            cast(SnapshotMode, values["mode"]),
            cast(int, values["max_age_months"]),
            date.fromisoformat(cast(str, values["as_of"])) if "as_of" in values else None,
            cast(bool, summary["include_review"][0]),
        ),
        executed_at,
    )
    conditions = ConfirmedCashConditions(
        run, cast(CashScope, summary["scope"][0]), Decimal(cast(str, values["minimum_krw"]))
    )
    return IntakeResult(draft, "conditions_complete", entries, conditions=conditions)


def answer_question(
    draft: IntakeDraft, executed_at: datetime, question_sha256: str, field: str, value: Scalar
) -> IntakeDraft:
    question = evaluate_intake(draft, executed_at).question
    if question is None or question.sha256 != question_sha256 or question.field != field:
        raise ValueError("stale_or_wrong_question")
    answers = dict(draft.answers)
    answers[field] = _scalar(value)
    updated = IntakeDraft(draft.request, draft.extracted, tuple(answers.items()), draft.unresolved)
    evaluate_intake(updated, executed_at)
    return updated
