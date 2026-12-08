"""Replay captured all-type responses; a manifest's complete flag is not proof."""

import hashlib
from dataclasses import dataclass
from datetime import datetime
from zoneinfo import ZoneInfo

from dartness.disclosures.listing import ListRequest, ListResult, collect_list

MAX_HISTORY_BYTES = 32 * 1024 * 1024


def validate_history_budget(value: object) -> int | None:
    if value is None:
        return None
    if type(value) is not int or value < 1:
        raise ValueError("history_budget_must_be_positive_integer_or_null")
    return value


@dataclass(frozen=True)
class HistoryResponse:
    parameters: tuple[tuple[str, str], ...]
    payload: bytes
    sha256: str


def _replay_pages(
    request: ListRequest, responses: tuple[HistoryResponse, ...], max_requests: int | None
) -> ListResult:
    remaining = iter(responses)

    def fetch(endpoint: str, parameters: dict[str, str]) -> bytes:
        response = next(remaining, None)
        if response is None:
            raise ValueError("history_response_missing")
        if (
            endpoint != "list.json"
            or len(dict(response.parameters)) != len(response.parameters)
            or dict(response.parameters) != parameters
            or hashlib.sha256(response.payload).hexdigest() != response.sha256
        ):
            raise ValueError("history_response_mismatch")
        return response.payload

    result = collect_list(request, max_requests=max_requests, fetch=fetch)
    if next(remaining, None) is not None:
        raise ValueError("unexpected_history_response")
    return result


@dataclass(frozen=True)
class FilingHistory:
    request: ListRequest
    responses: tuple[HistoryResponse, ...]
    started_at: datetime
    collected_at: datetime
    max_requests: int | None = 10

    def __post_init__(self) -> None:
        validate_history_budget(self.max_requests)

    def replay(self, executed_at: datetime) -> ListResult:
        return self._replay(executed_at, require_execution_day=True)

    def replay_saved_list(self) -> ListResult:
        """Check stored observations for explicit receipt selection, regardless of age."""
        return self._replay(self.collected_at, require_execution_day=False)

    def _replay(self, executed_at: datetime, *, require_execution_day: bool) -> ListResult:
        if self.max_requests is not None and len(self.responses) > self.max_requests:
            raise ValueError("history_responses_exceed_budget")
        if (
            self.request.full_period or self.max_requests is None or self.max_requests > 10
        ) and sum(len(r.payload) for r in self.responses) > MAX_HISTORY_BYTES:
            raise ValueError("history_responses_too_large")

        times = (self.started_at, self.collected_at, executed_at)
        if any(not isinstance(t, datetime) or t.utcoffset() is None for t in times):
            raise ValueError("aware_history_times_required")
        if not self.started_at <= self.collected_at <= executed_at:
            raise ValueError("history_observation_time_mismatch")
        day = executed_at.astimezone(ZoneInfo("Asia/Seoul")).date()
        if require_execution_day and (
            self.request.end != day
            or self.collected_at.astimezone(ZoneInfo("Asia/Seoul")).date() != day
        ):
            raise ValueError("history_execution_day_required")
        if not self.request.corp_code or self.request.corp_cls or self.request.disclosure_type:
            raise ValueError("all_type_company_history_required")
        return _replay_pages(self.request, self.responses, self.max_requests)

    def to_dict(self) -> dict[str, object]:
        return {
            **({"max_requests": self.max_requests} if self.max_requests != 10 else {}),
            "start": self.request.start.isoformat(),
            "end": self.request.end.isoformat(),
            "corp_code": self.request.corp_code,
            **({"full_period": True} if self.request.full_period else {}),
            "started_at": self.started_at.isoformat(),
            "collected_at": self.collected_at.isoformat(),
            "response_sha256": [response.sha256 for response in self.responses],
        }
