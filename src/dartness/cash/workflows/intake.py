"""Bind confirmed runtime conditions to the existing bounded cash collector."""

import hashlib
import json
import re
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import date, datetime
from typing import cast

from dartness.cash.checkpoint import CashCheckpoint
from dartness.cash.contract import CashBasis, bases_for_scope
from dartness.cash.workflows.financial_routing import filing_settings, parse_filings
from dartness.cash.workflows.universe import (
    UniverseCashPlan,
    UniverseCashResult,
    collect_universe_cash,
)
from dartness.companies.universe import Clock
from dartness.disclosures.types import FetchSource, GuardedFetch, fetch_with_reservation
from dartness.query_contract import QueryRun
from dartness.query_intake import IntakeResult, evaluate_intake, load_intake

type FetchWeb = Callable[[str], bytes]


@dataclass(frozen=True)
class IntakeExecution:
    intake: IntakeResult
    plan: UniverseCashPlan
    intake_sha256: str
    checkpoint_enabled: bool = False
    resume_sha256: str | None = None

    def __post_init__(self) -> None:
        if type(self.checkpoint_enabled) is not bool or (
            self.resume_sha256 is not None
            and (
                not self.checkpoint_enabled
                or re.fullmatch(r"[0-9a-f]{64}", self.resume_sha256) is None
            )
        ):
            raise ValueError("checkpoint_options_invalid")
        if self.plan.shared_listing and self.checkpoint_enabled:
            raise ValueError("shared_listing_checkpoint_not_supported")
        conditions = self.intake.conditions
        if self.intake.status != "conditions_complete" or conditions is None:
            raise ValueError("confirmed_intake_required")
        rebuilt = evaluate_intake(self.intake.draft, conditions.run.executed_at)
        if rebuilt != self.intake:
            raise ValueError("intake_assessment_mismatch")
        if (
            self.plan.request != conditions.run.request
            or self.plan.scope != conditions.scope
            or self.plan.minimum_krw != conditions.minimum_krw
            or self.plan.target_codes
        ):
            raise ValueError("intake_conditions_cannot_be_overridden")
        if self.plan.history_start > conditions.run.earliest_date:
            raise ValueError("history_start_after_confirmed_earliest_date")
        expected = hashlib.sha256(
            json.dumps(
                self.intake.draft.to_dict(),
                ensure_ascii=False,
                sort_keys=True,
                separators=(",", ":"),
            ).encode()
        ).hexdigest()
        if self.intake_sha256 != expected:
            raise ValueError("intake_fingerprint_mismatch")

    def check_time(self, now: datetime) -> None:
        conditions = self.intake.conditions
        if conditions is None:
            raise ValueError("confirmed_intake_required")
        if QueryRun(self.plan.request, now).execution_date != conditions.run.execution_date:
            raise ValueError("intake_execution_day_changed")

    def audit(self) -> dict[str, object]:
        conditions = self.intake.conditions
        assert conditions is not None  # Validated when binding the execution plan.
        data = self.intake.to_dict()
        return {
            "source": "confirmed_runtime_intake",
            "intake_sha256": self.intake_sha256,
            "conditions": data["summary"],
            "confirmed_dates": data["dates"],
            "filing_search": {
                "from": self.plan.history_start.isoformat(),
                "through": conditions.run.execution_date.isoformat(),
            },
            "execution_limits": {
                "max_api_requests": self.plan.max_api_requests,
                "max_web_requests": self.plan.max_web_requests,
                "max_companies": self.plan.max_companies,
                "max_reports_per_company": self.plan.max_reports_per_company,
                "profile_workers": self.plan.profile_workers,
                **filing_settings(self.plan.financial_api_filings),
                "financial_api_business_year": self.plan.financial_api_business_year,
                "shared_listing": self.plan.shared_listing,
                "checkpoint_enabled": self.checkpoint_enabled,
            },
            "semantic_interpretation_verified": False,
            "scope": "bounded_current_universe_collection_not_full_market_verification",
        }


def _unique(pairs: list[tuple[str, object]]) -> dict[str, object]:
    data: dict[str, object] = {}
    for key, value in pairs:
        if key in data:
            raise ValueError("duplicate_execution_setting")
        data[key] = value
    return data


def split_intake_execution(raw: str) -> tuple[str | None, str]:
    """Reuse the existing workflow input; legacy settings retain their existing parser."""
    if len(raw.encode()) > 81920:
        raise ValueError("execution_envelope_too_large")
    try:
        data = json.loads(raw)
        if not isinstance(data, dict) or not ({"intake", "execution"} & set(data)):
            return None, raw
        data = json.loads(raw, object_pairs_hook=_unique)
    except (json.JSONDecodeError, RecursionError) as error:
        raise ValueError("invalid_execution_envelope") from error
    if set(data) != {"intake", "execution"} or any(
        not isinstance(data[key], dict) for key in ("intake", "execution")
    ):
        raise ValueError("intake_and_execution_objects_required")
    return (
        json.dumps(data["intake"], ensure_ascii=False),
        json.dumps(data["execution"], ensure_ascii=False),
    )


def prepare_intake_execution(
    raw: str, settings: str, history_start: str, executed_at: datetime
) -> IntakeExecution:
    intake = evaluate_intake(load_intake(raw), executed_at)
    if intake.conditions is None:
        raise ValueError("intake_conditions_incomplete_or_blocked")
    if len(settings.encode()) > 16384:
        raise ValueError("execution_settings_too_large")
    try:
        data = json.loads(settings, object_pairs_hook=_unique)
    except (json.JSONDecodeError, RecursionError) as error:
        raise ValueError("invalid_execution_settings_json") from error
    required = {
        "max_api_requests",
        "max_web_requests",
        "max_companies",
        "max_reports_per_company",
        "basis_by_corp",
    }
    optional = {
        "profile_workers",
        "financial_api_business_year",
        "financial_api_filings",
        "checkpoint",
        "shared_listing",
    }
    if not isinstance(data, dict) or not required <= set(data) or set(data) - required - optional:
        raise ValueError("only_explicit_operational_settings_allowed")
    for key in required - {"basis_by_corp"}:
        if (
            not (key in ("max_api_requests", "max_web_requests") and data[key] is None)
            and type(data[key]) is not int
        ):
            raise ValueError("integer_execution_limits_required")
    bases = data["basis_by_corp"]
    if not isinstance(bases, dict) or any(
        not isinstance(code, str)
        or re.fullmatch(r"[0-9]{8}", code) is None
        or basis not in ("standalone", "separate", "individual", "consolidated")
        for code, basis in bases.items()
    ):
        raise ValueError("confirmed_execution_bases_required")
    if re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", history_start) is None:
        raise ValueError("explicit_history_start_required")
    start = date.fromisoformat(history_start)
    if start > intake.conditions.run.execution_date:
        raise ValueError("history_start_after_execution")
    conditions = intake.conditions
    allowed = bases_for_scope(conditions.scope)
    if any(basis not in allowed for basis in bases.values()):
        raise ValueError("execution_basis_scope_mismatch")
    plan = UniverseCashPlan(
        conditions.run.request,
        conditions.scope,
        conditions.minimum_krw,
        start,
        data["max_api_requests"],
        data["max_web_requests"],
        data["max_companies"],
        data["max_reports_per_company"],
        tuple((code, cast(CashBasis, basis)) for code, basis in bases.items()),
        profile_workers=data.get("profile_workers", 1),
        financial_api_filings=parse_filings(data.get("financial_api_filings", [])),
        financial_api_business_year=data.get("financial_api_business_year"),
        shared_listing=data.get("shared_listing", False),
    )
    enabled = "checkpoint" in data
    pin = None
    if enabled:
        option = data["checkpoint"]
        if not isinstance(option, dict) or set(option) - {"resume_sha256"}:
            raise ValueError("checkpoint_options_invalid")
        pin = option.get("resume_sha256")
        if "resume_sha256" in option and (
            not isinstance(pin, str) or re.fullmatch(r"[0-9a-f]{64}", pin) is None
        ):
            raise ValueError("checkpoint_resume_digest_required")
    fingerprint = hashlib.sha256(
        json.dumps(
            intake.draft.to_dict(),
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        ).encode()
    ).hexdigest()
    return IntakeExecution(intake, plan, fingerprint, enabled, pin)


def execute_intake_cash(
    bound: IntakeExecution,
    *,
    fetch: FetchSource,
    web: FetchWeb,
    clock: Clock,
    checkpoint: CashCheckpoint | None = None,
) -> UniverseCashResult:
    bound = replace(bound)
    if bound.checkpoint_enabled != (checkpoint is not None):
        raise ValueError("requested_checkpoint_must_be_attached")
    conditions = bound.intake.conditions
    if conditions is None:
        raise ValueError("confirmed_intake_required")

    def checked_clock() -> datetime:
        now = clock()
        bound.check_time(now)
        return now

    def api(endpoint: str, params: dict[str, str], reserve: Callable[[], None]) -> bytes:
        def checked_reserve() -> None:
            checked_clock()
            reserve()

        payload = fetch_with_reservation(fetch, endpoint, params, checked_reserve)
        checked_clock()
        return payload

    def page(url: str) -> bytes:
        checked_clock()
        payload = web(url)
        checked_clock()
        return payload

    checked_clock()
    result = collect_universe_cash(
        bound.plan,
        fetch=GuardedFetch(api),
        web=page,
        clock=checked_clock,
        checkpoint=checkpoint,
    )
    checked_clock()
    return result
