"""Synthetic user requests; policy expectations come from docs/specs/query-intake.md."""

import json
from datetime import datetime
from decimal import Decimal

import pytest

from dartness.query_intake import answer_question, evaluate_intake, load_intake

NOW = datetime.fromisoformat("2026-12-03T15:30:00+00:00")


def draft(**values: object) -> str:
    return json.dumps(
        {
            "contract_version": "query-intake-v1",
            "request": "현금및현금성자산 500억원 이상 최신 자료로 찾아줘",
            "extracted": {
                "query_type": {"value": "cash", "quote": "현금및현금성자산"},
                "operator": {"value": "gte", "quote": "이상"},
                "minimum_krw": {"value": "50000000000", "quote": "500억원"},
                **{k: {"value": v, "quote": "자료"} for k, v in values.items()},
            },
            "answers": {},
            "unresolved": [],
        },
        ensure_ascii=False,
    )


def test_only_missing_conditions_are_asked_and_defaults_are_visible() -> None:
    state = load_intake(draft())
    first = evaluate_intake(state, NOW)
    assert first.status == "needs_input"
    assert first.question is not None and first.question.field == "mode"
    assert [c.value for c in first.question.choices] == ["latest", "as_of"]
    state = answer_question(state, NOW, first.question.sha256, "mode", "latest")
    second = evaluate_intake(state, NOW)
    assert second.question is not None and second.question.field == "max_age_months"
    assert [c.value for c in second.question.choices] == [0, 3, 6, 12]
    state = answer_question(state, NOW, second.question.sha256, "max_age_months", 6)
    final = evaluate_intake(state, NOW)
    assert final.status == "conditions_complete" and final.conditions is not None
    assert final.conditions.run.execution_date.isoformat() == "2026-12-04"
    assert final.conditions.run.earliest_date.isoformat() == "2026-06-04"
    assert final.conditions.minimum_krw == Decimal("50000000000")
    assert final.conditions.scope == "standalone"
    summary = final.to_dict()["summary"]
    assert isinstance(summary, dict)
    assert summary["universe"] == {"value": "listed_current", "origin": "approved_default"}
    assert summary["scope"] == {"value": "standalone", "origin": "approved_default"}
    assert summary["mode"] == {"value": "latest", "origin": "user_selection"}
    assert summary["minimum_krw"] == {"value": "50000000000", "origin": "request_extraction"}
    assert final.to_dict()["collection_executed"] is False


def test_complete_explicit_request_preserves_scope_date_and_review() -> None:
    result = evaluate_intake(
        load_intake(
            draft(
                mode="as_of",
                as_of="2026-08-31",
                max_age_months=6,
                scope="consolidated",
                include_review=True,
            )
        ),
        NOW,
    )
    assert result.status == "conditions_complete" and result.conditions is not None
    assert result.question is None
    assert result.conditions.run.earliest_date.isoformat() == "2026-02-28"
    assert result.conditions.run.request.include_review is True
    assert result.conditions.scope == "consolidated"


def test_explicit_user_correction_is_visible_and_stale_answer_rejected() -> None:
    state = load_intake(draft())
    first = evaluate_intake(state, NOW).question
    assert first is not None
    updated = answer_question(state, NOW, first.sha256, first.field, "as_of")
    with pytest.raises(ValueError, match="stale_or_wrong_question"):
        answer_question(updated, NOW, first.sha256, first.field, "latest")
    with pytest.raises(ValueError, match="stale_or_wrong_question"):
        answer_question(
            state,
            datetime.fromisoformat("2026-12-05T00:00:00+09:00"),
            first.sha256,
            first.field,
            "latest",
        )
    data = state.to_dict()
    data["answers"] = {"minimum_krw": "70000000000"}
    result = evaluate_intake(load_intake(json.dumps(data)), NOW)
    summary = result.to_dict()["summary"]
    assert isinstance(summary, dict)
    assert summary["minimum_krw"] == {"value": "70000000000", "origin": "user_selection"}


@pytest.mark.parametrize(
    "values,reason",
    [
        ({"max_age_months": True}, "max_age_months"),
        ({"max_age_months": "6"}, "max_age_months"),
        ({"max_age_months": -1}, "max_age_months"),
        ({"minimum_krw": 500}, "minimum_krw"),
        ({"minimum_krw": "NaN"}, "minimum_krw"),
        ({"minimum_krw": "-1"}, "minimum_krw"),
        ({"as_of": "2026-02-30"}, "as_of"),
        ({"mode": "latest", "as_of": "2026-09-30"}, "latest"),
        ({"as_of": "2027-01-01"}, "future"),
        ({"include_review": "false"}, "include_review"),
        ({"operator": True}, "operator_text_required"),
        ({"universe": 3}, "universe_text_required"),
        ({"max_age_months": 999999}, "representable"),
    ],
)
def test_invalid_explicit_values_never_become_defaults(
    values: dict[str, object], reason: str
) -> None:
    with pytest.raises(ValueError, match=reason):
        evaluate_intake(load_intake(draft(mode="latest") if not values else draft(**values)), NOW)


@pytest.mark.parametrize(
    "key,value,reason",
    [
        ("query_type", "try-assets", "query_type_not_implemented"),
        ("query_type", "us-bonds", "query_type_not_implemented"),
        ("query_type", "share-compensation", "query_type_not_implemented"),
        ("query_type", "stock-collateral-loan", "query_type_not_implemented"),
        ("operator", "gt", "comparison_not_implemented"),
        ("universe", "specified", "universe_not_implemented"),
    ],
)
def test_unsupported_request_blocks_instead_of_becoming_cash_default(
    key: str,
    value: str,
    reason: str,
) -> None:
    result = evaluate_intake(load_intake(draft(**{key: value})), NOW)
    assert result.status == "blocked" and result.reason == reason
    assert result.conditions is None and result.question is None
    if key == "query_type":
        summary = result.to_dict()["summary"]
        assert isinstance(summary, dict) and "scope" not in summary


def test_unresolved_condition_and_forged_quote_are_not_ignored() -> None:
    raw = json.loads(draft())
    raw["unresolved"] = ["미국채권도 보유한 기업"]
    result = evaluate_intake(load_intake(json.dumps(raw)), NOW)
    assert result.status == "blocked" and result.reason == "unresolved_conditions"
    raw["extracted"]["mode"] = {"value": "latest", "quote": "없는 문구"}
    with pytest.raises(ValueError, match="quote"):
        load_intake(json.dumps(raw))


@pytest.mark.parametrize(
    "raw",
    [
        '{"request":"a","request":"b"}',
        "[]",
        '{"contract_version":"query-intake-v1","request":"a","extracted":{},'
        '"answers":{},"unresolved":[],"extra":true}',
        "[" * 2000 + "]" * 2000,
        " " * 65537,
    ],
)
def test_malformed_json_is_rejected(raw: str) -> None:
    with pytest.raises(ValueError):
        load_intake(raw)


def test_missing_amount_and_type_are_questions_not_500_billion_defaults() -> None:
    raw = json.loads(draft())
    raw["extracted"] = {}
    state = load_intake(json.dumps(raw))
    result = evaluate_intake(state, NOW)
    assert result.question is not None and result.question.field == "query_type"
    result = evaluate_intake(
        answer_question(
            state,
            NOW,
            result.question.sha256,
            "query_type",
            "cash",
        ),
        NOW,
    )
    assert result.question is not None and result.question.field == "operator"
    result = evaluate_intake(
        answer_question(
            result.draft,
            NOW,
            result.question.sha256,
            "operator",
            "gte",
        ),
        NOW,
    )
    assert result.question is not None and result.question.field == "minimum_krw"
    assert not result.question.choices and result.question.input_kind == "decimal_krw"


def test_runtime_cannot_silently_miscalculate_the_user_amount() -> None:
    raw = json.loads(draft(mode="latest", max_age_months=6))
    raw["extracted"]["minimum_krw"]["value"] = "500000000"
    with pytest.raises(ValueError, match="quote_amount_mismatch"):
        evaluate_intake(load_intake(json.dumps(raw)), NOW)
    raw["extracted"]["minimum_krw"] = {"value": "50000000000", "quote": "현금"}
    with pytest.raises(ValueError, match="explicit_supported_unit"):
        evaluate_intake(load_intake(json.dumps(raw)), NOW)


def test_direct_dataclass_duplicate_fields_do_not_hide_conditions() -> None:
    from dataclasses import replace

    state = load_intake(draft())
    with pytest.raises(ValueError, match="duplicate_intake_fields"):
        evaluate_intake(replace(state, extracted=state.extracted + state.extracted), NOW)


@pytest.mark.parametrize(
    "literal,expected",
    [
        ("500억 원", "50000000000"),
        ("50,000,000,000원", "50000000000"),
        ("50000000천원", "50000000000"),
        ("50000백만원", "50000000000"),
        ("0.001억원", "100000"),
    ],
)
def test_exact_user_amount_normalization(literal: str, expected: str) -> None:
    raw = json.loads(draft(mode="latest", max_age_months=6))
    raw["request"] += " " + literal
    raw["extracted"]["minimum_krw"] = {"value": expected, "quote": literal}
    result = evaluate_intake(load_intake(json.dumps(raw)), NOW)
    assert result.conditions is not None and result.conditions.minimum_krw == Decimal(expected)
