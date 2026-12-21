"""Read existing collection outputs without trusting summaries or fetching new data."""

import hashlib
import json
from collections.abc import Callable
from dataclasses import asdict
from datetime import date, datetime
from functools import partial
from pathlib import Path

from dartness.disclosures.history import (
    MAX_HISTORY_BYTES,
    FilingHistory,
    HistoryResponse,
    _replay_pages,
    validate_history_budget,
)
from dartness.disclosures.listing import ListRequest, ListResult
from dartness.disclosures.market_discovery import MARKET_WINDOW_MODE
from dartness.disclosures.responses import read_archive
from dartness.disclosures.types import Disclosure

_COLLECTION_JSON_BYTES = 1024 * 1024
type ReadCollectionPayload = Callable[[str, int], bytes]


def collection_object(value: object) -> dict[str, object]:
    if not isinstance(value, dict) or any(not isinstance(k, str) for k in value):
        raise ValueError("collection_object_required")
    return dict(value)


def collection_array(value: object) -> list[object]:
    if not isinstance(value, list):
        raise ValueError("collection_array_required")
    return list(value)


def collection_text(value: object, *, empty: bool = False) -> str:
    if not isinstance(value, str) or (not empty and not value):
        raise ValueError("collection_text_required")
    return value


def collection_integer(value: object) -> int:
    if type(value) is not int or value < 0:
        raise ValueError("collection_nonnegative_integer_required")
    return value


def read_collection_file(root: Path, name: str, limit: int) -> bytes:
    target = (root / name).resolve()
    if not target.is_relative_to(root.resolve()):
        raise ValueError("collection_path_outside_root")
    with target.open("rb") as stream:
        payload = stream.read(limit + 1)
    if len(payload) > limit:
        raise ValueError("collection_file_too_large")
    return payload


def read_collection_json(path: Path) -> dict[str, object]:
    return collection_object(
        json.loads(read_collection_file(path.parent, path.name, _COLLECTION_JSON_BYTES))
    )


def _read_history(
    manifest: dict[str, object], read_payload: ReadCollectionPayload
) -> FilingHistory:
    if manifest.get("mode") != "filing_history" or manifest.get("complete") is not True:
        raise ValueError("complete_filing_history_required")
    r = collection_object(manifest.get("request"))
    full_period = r.get("full_period", False)
    if type(full_period) is not bool:
        raise ValueError("full_period_must_be_boolean")
    request = ListRequest(
        date.fromisoformat(collection_text(r.get("start"))),
        date.fromisoformat(collection_text(r.get("end"))),
        collection_text(r.get("corp_code")),
        collection_text(r.get("corp_cls", ""), empty=True),
        collection_text(r.get("disclosure_type", ""), empty=True),
        full_period=full_period,
    )
    max_requests = validate_history_budget(manifest.get("max_requests", 10))
    responses = _read_responses(
        read_payload,
        manifest.get("responses"),
        max_requests=max_requests,
        bounded=request.full_period or max_requests is None or max_requests > 10,
    )
    return FilingHistory(
        request,
        responses,
        datetime.fromisoformat(collection_text(manifest.get("started_at"))),
        datetime.fromisoformat(collection_text(manifest.get("collected_at"))),
        max_requests=max_requests,
    )


def _read_responses(
    read_payload: ReadCollectionPayload, raw: object, *, max_requests: int | None, bounded: bool
) -> tuple[HistoryResponse, ...]:
    records = collection_array(raw)
    if max_requests is not None and len(records) > max_requests:
        raise ValueError("history_responses_exceed_budget")
    responses = []
    total_bytes = 0
    for value in records:
        record = collection_object(value)
        params = collection_object(record.get("parameters"))
        payload = read_payload(collection_text(record.get("file")), 32 * 1024 * 1024)
        total_bytes += len(payload)
        if bounded and total_bytes > MAX_HISTORY_BYTES:
            raise ValueError("history_responses_too_large")
        responses.append(
            HistoryResponse(
                tuple((key, collection_text(v)) for key, v in params.items()),
                payload,
                collection_text(record.get("response_sha256")),
            )
        )
    return tuple(responses)


def _checked_items(manifest: dict[str, object], result: ListResult) -> tuple[Disclosure, ...]:
    actual = [{**asdict(row), "filed_on": row.filed_on.isoformat()} for row in result.items]
    if (
        manifest.get("items") != actual
        or collection_integer(manifest.get("request_count")) != result.requests
    ):
        raise ValueError("history_summary_mismatch")
    return result.items


def _checked_history(
    manifest: dict[str, object], read_payload: ReadCollectionPayload, executed_at: datetime
) -> tuple[FilingHistory, tuple[Disclosure, ...]]:
    history = _read_history(manifest, read_payload)
    return history, _checked_items(manifest, history.replay(executed_at))


def load_history(root: Path, executed_at: datetime) -> tuple[FilingHistory, tuple[Disclosure, ...]]:
    manifest = read_collection_json(root / "manifest.json")
    return _checked_history(manifest, partial(read_collection_file, root), executed_at)


def load_captured_history(
    manifest: dict[str, object], payloads: dict[str, bytes], executed_at: datetime
) -> tuple[FilingHistory, tuple[Disclosure, ...]]:
    """Verify the freshly captured bundle without writing it to disk."""
    if len(json.dumps(manifest, ensure_ascii=False).encode()) > _COLLECTION_JSON_BYTES:
        raise ValueError("collection_file_too_large")

    def read_payload(name: str, limit: int) -> bytes:
        payload = payloads.get(name)
        if payload is None:
            raise FileNotFoundError(name)
        if len(payload) > limit:
            raise ValueError("collection_file_too_large")
        return payload

    return _checked_history(manifest, read_payload, executed_at)


def _load_market_window(path: Path, manifest: dict[str, object]) -> ListResult:
    start = date.fromisoformat(collection_text(manifest.get("start")))
    end = date.fromisoformat(collection_text(manifest.get("end")))
    if manifest.get("complete") is not True or (start.year, start.month) != (end.year, end.month):
        raise ValueError("complete_market_month_required")
    request_count = collection_integer(manifest.get("request_count"))
    responses = _read_responses(
        partial(read_collection_file, path.parent),
        manifest.get("responses"),
        max_requests=request_count,
        bounded=True,
    )
    result = _replay_pages(ListRequest(start, end), responses, request_count)
    if result.requests != request_count or len(result.items) != collection_integer(
        manifest.get("filing_count")
    ):
        raise ValueError("history_summary_mismatch")
    return result


def verified_list(path: Path, manifest: dict[str, object]) -> ListResult:
    """Bind the actual request and the verified items to one manifest read."""
    if manifest.get("mode") == MARKET_WINDOW_MODE:
        return _load_market_window(path, manifest)
    history = _read_history(manifest, partial(read_collection_file, path.parent))
    result = history.replay_saved_list()
    _checked_items(manifest, result)
    return result


def load_saved_list(path: Path) -> tuple[Disclosure, ...]:
    return verified_list(path, read_collection_json(path)).items


def read_verified_archive(
    root: Path, filename: str, record: dict[str, object], digest: str
) -> bytes:
    archive = read_collection_file(root, filename, 32 * 1024 * 1024)
    if hashlib.sha256(archive).hexdigest() != digest:
        raise ValueError("archive_hash_mismatch")
    members = read_archive(archive)
    declared: dict[str, dict[str, object]] = {}
    for value in collection_array(record.get("documents")):
        item = collection_object(value)
        name = collection_text(item.get("name"))
        if name in declared:
            raise ValueError("duplicate_member_declaration")
        declared[name] = item
    if set(declared) != set(members):
        raise ValueError("archive_member_set_mismatch")
    for name, payload in members.items():
        item = declared[name]
        if (
            collection_integer(item.get("bytes")) != len(payload)
            or item.get("sha256") != hashlib.sha256(payload).hexdigest()
        ):
            raise ValueError("archive_member_declaration_mismatch")
    return archive


def read_web_file(path: Path) -> bytes:
    return read_collection_file(path.parent, path.name, 2 * 1024 * 1024)
