"""Check current OpenDART classification for an explicitly supplied set of missing codes."""

import hashlib
import json
import re
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from tempfile import TemporaryDirectory

from dartness.companies.universe import Clock, _execution_day, _now, _observe, _profile_fields
from dartness.disclosures.bundle import (
    collection_array,
    collection_object,
    collection_text,
    read_collection_file,
)
from dartness.disclosures.responses import CollectionError, _api_status
from dartness.disclosures.types import Fetch

_MANIFEST = "exclusions.json"
_ENDPOINT = "company.json"
_MAX_BYTES = 32 * 1024 * 1024


@dataclass(frozen=True)
class ExclusionEvidence:
    verified_exclusions: tuple[str, ...]
    recheck_codes: tuple[str, ...]
    observed_from: datetime
    observed_until: datetime
    manifest_sha256: str


def _codes(codes: tuple[str, ...]) -> tuple[str, ...]:
    if (
        not codes
        or any(not isinstance(code, str) or not re.fullmatch(r"[0-9]{8}", code) for code in codes)
        or len(set(codes)) != len(codes)
    ):
        raise ValueError("unique_missing_company_codes_required")
    return tuple(sorted(codes))


def _invalid_number(_: str) -> None:
    raise CollectionError("invalid_company_json")


def _object(payload: bytes) -> dict[str, object]:
    try:
        data: object = json.loads(
            payload, object_pairs_hook=_profile_fields, parse_constant=_invalid_number
        )
        return collection_object(data)
    except (ValueError, RecursionError):
        raise CollectionError("invalid_company_json") from None


def _confirmed_other(code: str, payload: bytes) -> bool:
    if len(payload) > _MAX_BYTES:
        raise CollectionError("company_response_too_large")
    profile = _object(payload)
    _api_status(profile.get("status"))
    if profile.get("corp_code") != code or profile.get("corp_cls") not in ("E", "Y", "K", "N"):
        raise CollectionError("unverified_company_profile")
    return profile["corp_cls"] == "E"


def _record(code: str, payload: bytes, started: datetime, observed: datetime) -> dict[str, object]:
    return {
        "endpoint": _ENDPOINT,
        "parameters": {"corp_code": code},
        "started_at": started.isoformat(),
        "observed_at": observed.isoformat(),
        "file": f"{code}.json",
        "sha256": hashlib.sha256(payload).hexdigest(),
    }


def _capture(
    folder: Path, codes: tuple[str, ...], executed_at: datetime, fetch: Fetch, clock: Clock
) -> str:
    day = _execution_day(executed_at)
    records = []
    previous = executed_at
    for code in codes:
        started = _observe(executed_at, clock, previous)
        payload = fetch(_ENDPOINT, {"corp_code": code})
        previous = _observe(executed_at, clock, started)
        _confirmed_other(code, payload)
        (folder / f"{code}.json").write_bytes(payload)
        records.append(_record(code, payload, started, previous))
    manifest = {
        "schema": "company-exclusions-v1",
        "execution_date": day.isoformat(),
        "requests": records,
    }
    body = json.dumps(manifest, indent=2).encode()
    (folder / _MANIFEST).write_bytes(body)
    return hashlib.sha256(body).hexdigest()


def collect_exclusions(
    folder: Path,
    codes: tuple[str, ...],
    executed_at: datetime,
    *,
    fetch: Fetch,
    clock: Clock = _now,
) -> ExclusionEvidence:
    """Issue one company.json request per approved code. Publish only a replayable capture."""
    ordered = _codes(codes)
    day = _execution_day(executed_at)
    if folder.exists() or folder.is_symlink():
        raise ValueError("new_exclusion_folder_required")
    folder.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=folder.parent) as temp:
        stage = Path(temp) / "profiles"
        stage.mkdir(mode=0o700)
        pin = _capture(stage, ordered, executed_at, fetch, clock)
        result = load_exclusions(stage, ordered, day, manifest_sha256=pin)
        stage.rename(folder)
    return result


def _records(folder: Path, codes: tuple[str, ...], day: date, pin: str) -> list[object]:
    expected = {_MANIFEST, *(f"{code}.json" for code in codes)}
    files = tuple(folder.iterdir())
    if (
        folder.is_symlink()
        or {file.name for file in files} != expected
        or any(file.is_symlink() or not file.is_file() for file in files)
    ):
        raise ValueError("exclusion_files_mismatch")
    manifest = read_collection_file(folder, _MANIFEST, _MAX_BYTES)
    if hashlib.sha256(manifest).hexdigest() != pin:
        raise ValueError("exclusion_pin_mismatch")
    data = _object(manifest)
    if (
        set(data) != {"schema", "execution_date", "requests"}
        or data["schema"] != "company-exclusions-v1"
        or data["execution_date"] != day.isoformat()
    ):
        raise ValueError("invalid_exclusion_manifest")
    return collection_array(data["requests"])


def _replay(folder: Path, codes: tuple[str, ...], day: date, pin: str) -> ExclusionEvidence:
    records = _records(folder, codes, day, pin)
    exclusions: list[str] = []
    pending: list[str] = []
    first = previous = None
    for code, raw in zip(codes, records, strict=True):
        record = collection_object(raw)
        started = datetime.fromisoformat(collection_text(record.get("started_at")))
        observed = datetime.fromisoformat(collection_text(record.get("observed_at")))
        payload = read_collection_file(folder, f"{code}.json", _MAX_BYTES)
        if (
            _execution_day(started) != day
            or _execution_day(observed) != day
            or started > observed
            or (previous is not None and previous > started)
            or record != _record(code, payload, started, observed)
        ):
            raise ValueError("unverified_exclusion_record")
        first = first or started
        previous = observed
        if _confirmed_other(code, payload):
            exclusions.append(code)
        else:
            pending.append(code)
    if first is None or previous is None:
        raise ValueError("missing_exclusion_records")
    return ExclusionEvidence(tuple(exclusions), tuple(pending), first, previous, pin)


def load_exclusions(
    folder: Path, codes: tuple[str, ...], day: date, *, manifest_sha256: str
) -> ExclusionEvidence:
    """Recheck the pinned requests and raw responses against the caller's exact missing set."""
    try:
        return _replay(folder, _codes(codes), day, manifest_sha256)
    except (CollectionError, OSError):
        raise ValueError("invalid_exclusion_evidence") from None
