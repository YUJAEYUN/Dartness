"""Synthetic runtime-to-collector-to-workbook checks; no live key or DART calls."""

import hashlib
import json
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from pathlib import Path

import pytest
from openpyxl import load_workbook

from dartness import universe_cash_runner as runner
from dartness.cash.workflows.intake import (
    IntakeExecution,
    execute_intake_cash,
    prepare_intake_execution,
)
from dartness.cash.workflows.survey import query_cash_survey, write_cash_survey_workbook
from dartness.query.contract import SEOUL, QueryRun, SnapshotRequest
from tests.cash.workflows.test_universe_cash import Sources


def intake(*, minimum: str = "600", **answers: object) -> str:
    return json.dumps(
        {
            "contract_version": "query-intake-v1",
            "request": f"현금 {minimum}원 이상 찾아줘",
            "extracted": {
                "query_type": {"value": "cash", "quote": "현금"},
                "operator": {"value": "gte", "quote": "이상"},
                "minimum_krw": {"value": minimum, "quote": minimum + "원"},
            },
            "answers": {"mode": "latest", "max_age_months": 12, **answers},
            "unresolved": [],
        },
        ensure_ascii=False,
    )


def settings(**changes: object) -> str:
    return json.dumps(
        {
            "max_api_requests": 20,
            "max_web_requests": 10,
            "max_companies": 1,
            "max_reports_per_company": 8,
            "basis_by_corp": {},
            **changes,
        }
    )


def covering_history_start(day: date) -> str:
    run = QueryRun(SnapshotRequest("cash", "latest", 12), datetime.combine(day, time(), SEOUL))
    return run.earliest_date.isoformat()


def covered_fetch(source: Sources) -> Callable[[str, dict[str, str]], bytes]:
    filed_on = source.today.replace(day=1).strftime("%Y%m%d")

    def fetch(endpoint: str, params: dict[str, str]) -> bytes:
        if endpoint == "list.json" and params["end_de"] < filed_on:
            source.calls.append((endpoint, dict(params)))
            return b'{"status":"013"}'
        return source.fetch(endpoint, params)

    return fetch


def prepared(
    source: Sources,
    raw: str | None = None,
    control: str | None = None,
) -> IntakeExecution:
    return prepare_intake_execution(
        raw if raw is not None else intake(),
        control if control is not None else settings(),
        covering_history_start(source.today),
        datetime.now(UTC),
    )


def test_conditions_reach_existing_collector_and_preserve_all_members() -> None:
    source = Sources()
    bound = prepared(source)
    result = execute_intake_cash(
        bound, fetch=covered_fetch(source), web=source.web, clock=lambda: datetime.now(UTC)
    )
    assert result.survey.minimum_krw == Decimal(600)
    assert bound.intake.conditions is not None
    assert result.survey.run.request == bound.intake.conditions.run.request
    assert result.api_requests == 18 and result.web_requests == 1
    assert result.survey.counts == {
        "document_match": 1,
        "document_non_match": 0,
        "needs_review": 0,
        "not_processed": 2,
    }
    assert len(result.survey.entries) == 3
    assert result.survey.all_targets_processed is False
    value = result.survey.entries[0].result
    assert value is not None and value.report is not None
    assert value.report.to_dict()["amount_krw"] == "700"


@pytest.mark.parametrize(
    "field,value",
    [
        ("minimum_krw", "0"),
        ("mode", "latest"),
        ("max_age_months", 100),
        ("scope", "consolidated"),
        ("include_review", False),
        ("target_codes", ["00000001"]),
        ("max_api_requests", True),
        ("max_web_requests", -1),
        ("max_companies", 11),
        ("profile_workers", 8),
        ("shared_listing", "true"),
        ("basis_by_corp", {"00000001": "consolidated"}),
    ],
)
def test_operational_settings_cannot_override_or_expand_conditions(
    field: str, value: object
) -> None:
    with pytest.raises(ValueError):
        prepared(Sources(), control=settings(**{field: value}))


def test_unfinished_or_unsupported_request_cannot_create_a_live_plan() -> None:
    raw = json.loads(intake())
    raw["answers"] = {}
    with pytest.raises(ValueError, match="incomplete_or_blocked"):
        prepared(Sources(), raw=json.dumps(raw))
    raw = json.loads(intake())
    raw["unresolved"] = ["미국채권도 보유한 기업"]
    with pytest.raises(ValueError, match="incomplete_or_blocked"):
        prepared(Sources(), raw=json.dumps(raw))


def test_date_change_is_rejected_before_the_first_external_request() -> None:
    source = Sources()
    bound = prepared(source)
    with pytest.raises(ValueError, match="intake_execution_day_changed"):
        execute_intake_cash(
            bound,
            fetch=covered_fetch(source),
            web=source.web,
            clock=lambda: datetime.now(UTC) + timedelta(days=1),
        )
    assert source.calls == [] and source.web_calls == []


def test_future_history_start_is_rejected_before_any_requests() -> None:
    source = Sources()
    with pytest.raises(ValueError, match="history_start_after_execution"):
        prepare_intake_execution(
            intake(), settings(), (source.today + timedelta(days=1)).isoformat(), datetime.now(UTC)
        )
    assert source.calls == []


def test_mid_request_day_change_cannot_return_a_smaller_success() -> None:
    source = Sources()
    bound = prepared(source)
    changed = False

    def api(endpoint: str, params: dict[str, str]) -> bytes:
        nonlocal changed
        payload = source.fetch(endpoint, params)
        changed = True
        return payload

    with pytest.raises(ValueError, match="intake_execution_day_changed"):
        execute_intake_cash(
            bound,
            fetch=api,
            web=source.web,
            clock=lambda: datetime.now(UTC) + timedelta(days=int(changed)),
        )
    assert len(source.calls) == 1


def test_typed_plan_cannot_silently_narrow_the_target_list() -> None:
    bound = prepared(Sources())
    with pytest.raises(ValueError, match="cannot_be_overridden"):
        replace(bound, plan=replace(bound.plan, target_codes=("00000001",)))
    with pytest.raises(ValueError, match="cannot_be_overridden"):
        replace(bound, plan=replace(bound.plan, minimum_krw=Decimal(1)))


def test_shared_listing_and_earlier_checkpoint_format_cannot_be_enabled_together() -> None:
    source = Sources()
    with pytest.raises(ValueError, match="shared_listing_checkpoint_not_supported"):
        prepared(source, control=settings(shared_listing=True, checkpoint={}))
    assert source.calls == [] and source.web_calls == []


@pytest.mark.parametrize(
    "minimum,review,expected,shared_listing",
    [("600", True, 1, False), ("800", False, 0, False), ("600", True, 1, True)],
)
def test_runtime_input_to_json_and_workbook_in_existing_runner(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    minimum: str,
    review: bool,
    expected: int,
    shared_listing: bool,
) -> None:
    source = Sources()
    target = tmp_path / "run"
    monkeypatch.setenv("DART_API_KEY", "A" * 40)
    monkeypatch.setenv(
        "UNIVERSE_CASH_CONFIG",
        json.dumps(
            {
                "intake": json.loads(intake(minimum=minimum, include_review=review)),
                "execution": json.loads(
                    settings(**({"shared_listing": True} if shared_listing else {}))
                ),
            }
        ),
    )
    monkeypatch.setenv("HISTORY_START", covering_history_start(source.today))
    monkeypatch.setenv("OUTPUT_DIR", str(target))
    monkeypatch.setattr(
        runner, "fetch_bytes", lambda endpoint, params, key: covered_fetch(source)(endpoint, params)
    )
    monkeypatch.setattr(runner, "fetch_dart_viewer", source.web)
    assert runner.main() == 0
    report = json.loads((target / "report.json").read_text())
    assert report["survey"]["minimum_krw"] == minimum
    assert report["survey"]["counts"]["document_match"] == expected
    assert report["survey"]["counts"]["not_processed"] == 2
    assert report["survey"]["include_review_requested"] is review
    assert report["intake"]["conditions"]["include_review"]["origin"] == "user_selection"
    assert report["intake"]["conditions"]["minimum_krw"]["value"] == minimum
    assert "request" not in report["intake"] and len(report["intake"]["intake_sha256"]) == 64
    list_requests = [params for endpoint, params in source.calls if endpoint == "list.json"]
    assert len(list_requests) == 13
    assert list_requests[0]["bgn_de"] == covering_history_start(source.today).replace("-", "")
    if shared_listing:
        assert all("corp_code" not in params for params in list_requests)
        assert report["shared_listing"]["request_count"] == len(list_requests)
        pages = sorted((target / "raw").glob("*list.json"))
        for params, page, entry in zip(
            list_requests, pages, report["shared_listing"]["responses"], strict=True
        ):
            assert entry["parameters"] == params
            assert entry["response_sha256"] == hashlib.sha256(page.read_bytes()).hexdigest()
    else:
        assert all(params["corp_code"] == "00000001" for params in list_requests)
        assert "shared_listing" not in report
    book = load_workbook(target / "matches.xlsx")
    assert len(book.sheetnames) == (2 if review else 1)
    sheet = book.worksheets[0]
    if expected:
        assert sheet["B3"].value == 0.000007
        assert sheet["B3"].font.sz == 10
        assert sheet["B3"].alignment.horizontal == "left"
        comment = sheet["B3"].comment
        assert comment is not None and "700원" in comment.text
    else:
        assert all(row[1] != 0.000007 for row in sheet.iter_rows(min_row=3, values_only=True))
    before = len(source.calls)
    assert runner.main() == 1 and len(source.calls) == before


def test_invalid_intake_and_mixed_legacy_settings_spend_zero_requests(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    source = Sources()
    monkeypatch.setenv("DART_API_KEY", "A" * 40)
    monkeypatch.setenv("OUTPUT_DIR", str(tmp_path / "unused"))
    monkeypatch.setenv(
        "UNIVERSE_CASH_CONFIG",
        json.dumps(
            {
                "intake": json.loads(intake()),
                "execution": json.loads(settings(mode="latest")),
            }
        ),
    )
    monkeypatch.setenv("HISTORY_START", covering_history_start(source.today))
    monkeypatch.setattr(
        runner, "fetch_bytes", lambda endpoint, params, key: covered_fetch(source)(endpoint, params)
    )
    assert runner.main() == 1
    assert source.calls == [] and not (tmp_path / "unused").exists()


def test_budget_failure_preserves_needs_review_and_unprocessed_members() -> None:
    source = Sources()
    bound = prepared(source, control=settings(max_api_requests=17))
    result = execute_intake_cash(
        bound, fetch=covered_fetch(source), web=source.web, clock=lambda: datetime.now(UTC)
    )
    assert result.api_requests == 17 and len(source.calls) == 17
    assert result.survey.counts["needs_review"] == 1
    assert result.survey.counts["not_processed"] == 2
    assert result.survey.counts["document_non_match"] == 0


def test_explicit_api_uses_existing_same_budget_and_exact_amount() -> None:
    from tests.cash.workflows.test_survey_financial_api import ApiSources

    source = ApiSources()
    bound = prepared(
        source, control=settings(financial_api_business_year=str(source.today.year - 1))
    )
    result = execute_intake_cash(
        bound, fetch=covered_fetch(source), web=source.web, clock=lambda: datetime.now(UTC)
    )
    assert result.api_requests == 19
    assert len([e for e, _ in source.calls if e == "fnlttSinglAcntAll.json"]) == 1
    entry = result.survey.entries[0]
    assert entry.result is not None and entry.result.financial_api is not None
    assert entry.status == "document_match"
    assert entry.result.report is not None
    assert entry.result.report.to_dict()["amount_krw"] == "700"


def test_as_of_date_and_exact_window_reach_existing_selection() -> None:
    source = Sources()
    selected = f"{source.today.year - 1}-12-31"
    bound = prepared(source, raw=intake(mode="as_of", as_of=selected, max_age_months=0))
    result = execute_intake_cash(
        bound, fetch=covered_fetch(source), web=source.web, clock=lambda: datetime.now(UTC)
    )
    assert result.survey.run.anchor_date.isoformat() == selected
    assert result.survey.run.earliest_date.isoformat() == selected
    assert result.survey.entries[0].status == "document_match"


def test_consolidated_request_does_not_fall_back_to_own_company() -> None:
    source = Sources()
    bound = prepared(source, raw=intake(scope="consolidated"))
    result = execute_intake_cash(
        bound, fetch=covered_fetch(source), web=source.web, clock=lambda: datetime.now(UTC)
    )
    assert result.survey.scope == "consolidated"
    assert result.api_requests == 4 and result.web_requests == 0
    assert result.survey.counts["needs_review"] == 1
    assert result.survey.counts["document_match"] == 0


@pytest.mark.parametrize(
    "raw",
    [
        '{"max_api_requests":20,"max_api_requests":21}',
        "[" * 2000 + "]" * 2000,
        " " * 16385,
        "[]",
    ],
)
def test_unsafe_operational_json_is_rejected(raw: str) -> None:
    with pytest.raises(ValueError):
        prepared(Sources(), control=raw)


def test_envelope_keeps_legacy_parser_and_rejects_ambiguous_wrappers() -> None:
    from dartness.cash.workflows.intake import split_intake_execution

    original = settings()
    assert split_intake_execution(original) == (None, original)
    wrapped = json.dumps({"intake": json.loads(intake()), "execution": json.loads(settings())})
    raw, control = split_intake_execution(wrapped)
    assert raw is not None and json.loads(raw) == json.loads(intake())
    assert json.loads(control) == json.loads(settings())
    for bad in (
        '{"intake":{}}',
        '{"intake":{},"execution":{},"extra":1}',
        '{"intake":{},"execution":{},"execution":{}}',
        " " * 81921,
    ):
        with pytest.raises(ValueError):
            split_intake_execution(bad)


def test_day_change_after_final_survey_calculation_is_not_success(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import dartness.cash.workflows.universe as module

    source = Sources()
    bound = prepared(source)
    changed = False

    def advance() -> None:
        nonlocal changed
        changed = True

    monkeypatch.setattr(module, "query_cash_survey", after_call(query_cash_survey, advance))
    with pytest.raises(ValueError, match="intake_execution_day_changed"):
        execute_intake_cash(
            bound,
            fetch=covered_fetch(source),
            web=source.web,
            clock=lambda: datetime.now(UTC) + timedelta(days=int(changed)),
        )


def test_day_change_during_excel_output_does_not_record_completed_run(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    source = Sources()
    target = tmp_path / "output"
    monkeypatch.setenv("DART_API_KEY", "A" * 40)
    monkeypatch.setenv(
        "UNIVERSE_CASH_CONFIG",
        json.dumps(
            {
                "intake": json.loads(intake()),
                "execution": json.loads(settings()),
            }
        ),
    )
    monkeypatch.setenv("HISTORY_START", covering_history_start(source.today))
    monkeypatch.setenv("OUTPUT_DIR", str(target))
    monkeypatch.setattr(
        runner, "fetch_bytes", lambda endpoint, params, key: covered_fetch(source)(endpoint, params)
    )
    monkeypatch.setattr(runner, "fetch_dart_viewer", source.web)
    changed = False

    def advance() -> None:
        nonlocal changed
        changed = True

    monkeypatch.setattr(
        runner, "write_cash_survey_workbook", after_call(write_cash_survey_workbook, advance)
    )
    monkeypatch.setattr(runner, "_now", lambda: datetime.now(UTC) + timedelta(days=int(changed)))
    assert runner.main() == 1
    progress = json.loads((target / "progress.json").read_text())
    assert progress["status"] == "failed"


def after_call[**P, T](function: Callable[P, T], callback: Callable[[], None]) -> Callable[P, T]:
    def wrapped(*args: P.args, **kwargs: P.kwargs) -> T:
        result = function(*args, **kwargs)
        callback()
        return result

    return wrapped


def test_excel_storage_error_records_failed_instead_of_completed(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    source = Sources()
    target = tmp_path / "output"
    monkeypatch.setenv("DART_API_KEY", "A" * 40)
    monkeypatch.setenv(
        "UNIVERSE_CASH_CONFIG",
        json.dumps(
            {
                "intake": json.loads(intake()),
                "execution": json.loads(settings()),
            }
        ),
    )
    monkeypatch.setenv("HISTORY_START", covering_history_start(source.today))
    monkeypatch.setenv("OUTPUT_DIR", str(target))
    monkeypatch.setattr(
        runner, "fetch_bytes", lambda endpoint, params, key: covered_fetch(source)(endpoint, params)
    )
    monkeypatch.setattr(runner, "fetch_dart_viewer", source.web)

    def failed(result: object, path: Path) -> None:
        raise OSError("synthetic_storage_failure")

    monkeypatch.setattr(runner, "write_cash_survey_workbook", failed)
    assert runner.main() == 1
    assert json.loads((target / "progress.json").read_text())["status"] == "failed"
    assert not (target / "matches.xlsx").exists()
