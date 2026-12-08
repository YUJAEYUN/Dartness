"""Read existing collection outputs without trusting summaries or fetching new data."""

import hashlib
import json
from dataclasses import asdict
from datetime import date, datetime
from pathlib import Path

from dartness.disclosures.history import (
    MAX_HISTORY_BYTES,
    FilingHistory,
    HistoryResponse,
    validate_history_budget,
)
from dartness.disclosures.listing import ListRequest, ListResult
from dartness.disclosures.responses import read_archive
from dartness.disclosures.types import Disclosure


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
    return collection_object(json.loads(read_collection_file(path.parent, path.name, 1024 * 1024)))


def _read_history(path: Path) -> tuple[dict[str, object], FilingHistory]:
    manifest = read_collection_json(path)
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
    records = collection_array(manifest.get("responses"))
    if max_requests is not None and len(records) > max_requests:
        raise ValueError("history_responses_exceed_budget")
    responses = []
    total_bytes = 0
    for value in records:
        record = collection_object(value)
        params = collection_object(record.get("parameters"))
        payload = read_collection_file(
            path.parent, collection_text(record.get("file")), 32 * 1024 * 1024
        )
        total_bytes += len(payload)
        if (request.full_period or max_requests is None or max_requests > 10) and (
            total_bytes > MAX_HISTORY_BYTES
        ):
            raise ValueError("history_responses_too_large")
        responses.append(
            HistoryResponse(
                tuple((key, collection_text(v)) for key, v in params.items()),
                payload,
                collection_text(record.get("response_sha256")),
            )
        )
    history = FilingHistory(
        request,
        tuple(responses),
        datetime.fromisoformat(collection_text(manifest.get("started_at"))),
        datetime.fromisoformat(collection_text(manifest.get("collected_at"))),
        max_requests=max_requests,
    )
    return manifest, history


def _checked_items(manifest: dict[str, object], result: ListResult) -> tuple[Disclosure, ...]:
    actual = [{**asdict(row), "filed_on": row.filed_on.isoformat()} for row in result.items]
    if (
        manifest.get("items") != actual
        or collection_integer(manifest.get("request_count")) != result.requests
    ):
        raise ValueError("history_summary_mismatch")
    return result.items


def load_history(root: Path, executed_at: datetime) -> tuple[FilingHistory, tuple[Disclosure, ...]]:
    manifest, history = _read_history(root / "manifest.json")
    return history, _checked_items(manifest, history.replay(executed_at))


def load_saved_list(path: Path) -> tuple[Disclosure, ...]:
    manifest, history = _read_history(path)
    return _checked_items(manifest, history.replay_saved_list())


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
