"""Validate and index immutable raw all-type OpenDART market response pages."""

import hashlib
import json
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import datetime
from types import MappingProxyType
from zoneinfo import ZoneInfo

from dartness.disclosures.history import (
    MAX_HISTORY_BYTES,
    HistoryResponse,
    _replay_pages,
    validate_history_budget,
)
from dartness.disclosures.listing import ListRequest, ListResult, collect_list
from dartness.disclosures.responses import CollectionError
from dartness.disclosures.types import Disclosure, Fetch

_SEOUL = ZoneInfo("Asia/Seoul")


def _require_unfiltered(request: ListRequest) -> None:
    if not isinstance(request, ListRequest) or (
        request.corp_code or request.corp_cls or request.disclosure_type
    ):
        raise ValueError("all_type_market_history_required")


def _check_time(
    request: ListRequest, observed_at: datetime, previous: datetime | None = None
) -> datetime:
    if not isinstance(observed_at, datetime) or observed_at.utcoffset() is None:
        raise ValueError("aware_history_times_required")
    if previous is not None and observed_at < previous:
        raise ValueError("history_observation_time_mismatch")
    if observed_at.astimezone(_SEOUL).date() != request.end:
        raise ValueError("history_execution_day_required")
    return observed_at


def _immutable_response(response: HistoryResponse) -> bool:
    return (
        isinstance(response, HistoryResponse)
        and type(response.payload) is bytes
        and type(response.sha256) is str
        and type(response.parameters) is tuple
        and all(
            type(pair) is tuple and len(pair) == 2 and all(type(part) is str for part in pair)
            for pair in response.parameters
        )
    )


@dataclass(frozen=True)
class MarketFilingHistory:
    request: ListRequest
    responses: tuple[HistoryResponse, ...]
    started_at: datetime
    collected_at: datetime
    max_requests: int | None
    sha256: str = field(init=False)
    _rows_by_company: Mapping[str, tuple[Disclosure, ...]] = field(
        init=False, repr=False, compare=False
    )

    def __post_init__(self) -> None:
        _require_unfiltered(self.request)
        validate_history_budget(self.max_requests)
        _check_time(self.request, self.started_at)
        _check_time(self.request, self.collected_at, self.started_at)
        if type(self.responses) is not tuple or not all(map(_immutable_response, self.responses)):
            raise ValueError("immutable_market_history_responses_required")
        if self.max_requests is not None and len(self.responses) > self.max_requests:
            raise ValueError("history_responses_exceed_budget")
        if sum(len(response.payload) for response in self.responses) > MAX_HISTORY_BYTES:
            raise ValueError("history_responses_too_large")

        checked = _replay_pages(self.request, self.responses, self.max_requests)
        by_company: dict[str, list[Disclosure]] = {}
        for row in checked.items:
            by_company.setdefault(row.corp_code, []).append(row)
        object.__setattr__(
            self, "_rows_by_company", MappingProxyType({k: tuple(v) for k, v in by_company.items()})
        )
        manifest = json.dumps(self._manifest(), sort_keys=True, separators=(",", ":")).encode()
        object.__setattr__(self, "sha256", hashlib.sha256(manifest).hexdigest())

    @property
    def requests(self) -> int:
        return len(self.responses)

    def for_company(self, corp_code: str) -> "MarketCompanyHistory":
        return MarketCompanyHistory(self, corp_code)

    def _manifest(self) -> dict[str, object]:
        return {
            "source": "shared_market_history",
            "request": {
                "start": self.request.start.isoformat(),
                "end": self.request.end.isoformat(),
                "corp_code": self.request.corp_code,
                "corp_cls": self.request.corp_cls,
                "disclosure_type": self.request.disclosure_type,
            },
            "max_requests": self.max_requests,
            "started_at": self.started_at.isoformat(),
            "collected_at": self.collected_at.isoformat(),
            "request_count": self.requests,
            "responses": [
                {
                    "parameters": dict(response.parameters),
                    "response_sha256": response.sha256,
                    "bytes": len(response.payload),
                }
                for response in self.responses
            ],
        }

    def to_dict(self) -> dict[str, object]:
        return {**self._manifest(), "sha256": self.sha256}


@dataclass(frozen=True)
class MarketCompanyHistory:
    market: MarketFilingHistory
    corp_code: str
    request: ListRequest = field(init=False)

    def __post_init__(self) -> None:
        if not isinstance(self.market, MarketFilingHistory) or not self.corp_code:
            raise ValueError("verified_market_history_and_company_required")
        request = self.market.request
        object.__setattr__(self, "request", ListRequest(request.start, request.end, self.corp_code))

    @property
    def collected_at(self) -> datetime:
        return self.market.collected_at

    def replay(self, executed_at: datetime) -> ListResult:
        _check_time(self.request, executed_at, self.collected_at)
        return ListResult(self.request, 0, self.market._rows_by_company.get(self.corp_code, ()))

    def to_dict(self) -> dict[str, object]:
        return {
            "source": "shared_market_history",
            "market_history_sha256": self.market.sha256,
            "start": self.request.start.isoformat(),
            "end": self.request.end.isoformat(),
            "corp_code": self.corp_code,
            "started_at": self.market.started_at.isoformat(),
            "collected_at": self.collected_at.isoformat(),
        }


def collect_market_history(
    fetch: Fetch,
    request: ListRequest,
    *,
    max_requests: int | None,
    clock: Callable[[], datetime],
) -> MarketFilingHistory:
    """Capture complete market pages under the caller's transport and request budget."""
    _require_unfiltered(request)
    validate_history_budget(max_requests)
    started_at = _check_time(request, clock())
    observed_at = started_at
    responses: list[HistoryResponse] = []
    total_bytes = 0

    def capture(endpoint: str, params: dict[str, str]) -> bytes:
        nonlocal observed_at, total_bytes
        observed_at = _check_time(request, clock(), observed_at)
        parameters = tuple(params.items())
        payload = fetch(endpoint, params)
        observed_at = _check_time(request, clock(), observed_at)
        if type(payload) is not bytes:
            raise CollectionError("immutable_market_history_responses_required")
        total_bytes += len(payload)
        if total_bytes > MAX_HISTORY_BYTES:
            raise CollectionError("history_responses_too_large")
        responses.append(HistoryResponse(parameters, payload, hashlib.sha256(payload).hexdigest()))
        return payload

    collect_list(request, max_requests=max_requests, fetch=capture)
    collected_at = _check_time(request, clock(), observed_at)
    return MarketFilingHistory(request, tuple(responses), started_at, collected_at, max_requests)
