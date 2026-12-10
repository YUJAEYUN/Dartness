"""Capture bounded all-type filing-history responses using the existing complete-list collector."""

import hashlib
from collections.abc import Callable
from dataclasses import asdict
from datetime import UTC, date, datetime

from dartness.disclosures.history import MAX_HISTORY_BYTES, validate_history_budget
from dartness.disclosures.listing import ListRequest, collect_list
from dartness.disclosures.responses import CollectionError
from dartness.disclosures.types import Fetch


def _now() -> datetime:
    return datetime.now(UTC)


def parse_history_request(corp_code: str, start: str, end: str) -> ListRequest:
    try:
        return ListRequest(
            date.fromisoformat(start.strip()),
            date.fromisoformat(end.strip()),
            corp_code=corp_code.strip(),
        )
    except ValueError as error:
        raise CollectionError("invalid_history_request") from error


def collect_history(
    fetch: Fetch,
    request: ListRequest,
    *,
    max_requests: int | None = 10,
    clock: Callable[[], datetime] = _now,
) -> tuple[dict[str, object], dict[str, bytes]]:
    if not request.corp_code or request.corp_cls or request.disclosure_type:
        raise CollectionError("one_company_all_type_history_required")
    validate_history_budget(max_requests)
    started = clock()
    files: dict[str, bytes] = {}
    responses: list[dict[str, object]] = []

    total_bytes = 0

    def capture(endpoint: str, params: dict[str, str]) -> bytes:
        nonlocal total_bytes
        if endpoint != "list.json":
            raise CollectionError("history_listing_endpoint_required")
        payload = fetch(endpoint, params)
        total_bytes += len(payload)
        if (request.full_period or max_requests is None or max_requests > 10) and (
            total_bytes > MAX_HISTORY_BYTES
        ):
            raise CollectionError("history_responses_too_large")
        filename = f"history/response-{len(responses) + 1:02}.json"
        files[filename] = payload
        responses.append(
            {
                "file": filename,
                "parameters": dict(params),
                "response_sha256": hashlib.sha256(payload).hexdigest(),
            }
        )
        return payload

    result = collect_list(request, max_requests=max_requests, fetch=capture)
    return {
        **({"max_requests": max_requests} if max_requests != 10 else {}),
        "purpose": "all-type one-company filing history; no correction or financial selection",
        "mode": "filing_history",
        "complete": True,
        "started_at": started.isoformat(),
        "collected_at": clock().isoformat(),
        "request_count": result.requests,
        "request": {
            "corp_code": request.corp_code,
            "start": request.start.isoformat(),
            "end": request.end.isoformat(),
            "corp_cls": "",
            "disclosure_type": "",
            **({"full_period": True} if request.full_period else {}),
        },
        "items": [{**asdict(item), "filed_on": item.filed_on.isoformat()} for item in result.items],
        "responses": responses,
    }, files
