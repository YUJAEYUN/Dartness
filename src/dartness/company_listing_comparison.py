"""Compare two official listing modes for one to three specified public companies."""

import hashlib
import json
import os
import re
import sys
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import cast

from dartness.disclosures.client import fetch_bytes
from dartness.disclosures.collection import collect_history, parse_history_request
from dartness.disclosures.history import MAX_HISTORY_BYTES
from dartness.disclosures.listing import ListRequest
from dartness.disclosures.receipts import ensure_no_credential
from dartness.disclosures.responses import CollectionError, ProviderStopped
from dartness.disclosures.types import Fetch
from dartness.query_contract import SEOUL

_MAX_API_REQUESTS = 100
_PROVIDER_STOPS = {
    "authentication",
    "http_error",
    "ip_restricted",
    "maintenance",
    "network_error",
    "rate_limit",
}


def _json(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


def _requests(codes: str, start: str, end: str) -> tuple[ListRequest, ...]:
    corp_codes = [code.strip() for code in codes.split(",")]
    if (
        not 1 <= len(corp_codes) <= 3
        or len(set(corp_codes)) != len(corp_codes)
        or any(not re.fullmatch(r"[0-9]{8}", code) for code in corp_codes)
    ):
        raise CollectionError("one_to_three_distinct_corporate_codes_required")
    requests = tuple(parse_history_request(code, start, end) for code in corp_codes)
    if requests[0].end > datetime.now(SEOUL).date() or requests[0].end - requests[
        0
    ].start > timedelta(days=366):
        raise CollectionError("comparison_requires_a_past_or_current_period_within_366_days")
    return requests


def _collect(
    fetch: Fetch,
    request: ListRequest,
    mode: str,
    calls: list[dict[str, object]],
    output_files: dict[str, bytes],
) -> tuple[list[dict[str, object]], dict[str, object]]:
    first_call = len(calls)
    remaining = _MAX_API_REQUESTS - first_call
    if remaining < 1:
        raise CollectionError("listing_request_budget")
    prefix = f"{request.corp_code}/{mode}"
    collected_bytes = 0

    def capture(endpoint: str, parameters: dict[str, str]) -> bytes:
        nonlocal collected_bytes
        record: dict[str, object] = {
            "mode": mode,
            "endpoint": endpoint,
            "parameters": dict(parameters),
        }
        calls.append(record)
        try:
            payload = fetch(endpoint, parameters)
        except CollectionError as error:
            record["failure"] = str(error)
            raise
        record.update(bytes=len(payload), sha256=hashlib.sha256(payload).hexdigest())
        collected_bytes += len(payload)
        if collected_bytes > MAX_HISTORY_BYTES:
            record["failure"] = "history_responses_too_large"
            raise CollectionError("history_responses_too_large")
        # Keep captured provider responses even when the list cannot be completed.
        filename = f"{prefix}/history/response-{len(calls) - first_call:02}.json"
        output_files[filename] = payload
        record["file"] = filename
        return payload

    manifest, raw = collect_history(capture, request, max_requests=remaining)
    manifest["comparison_mode"] = mode
    output_files.update({f"{prefix}/{name}": data for name, data in raw.items()})
    manifest_path = f"{prefix}/manifest.json"
    output_files[manifest_path] = (_json(manifest) + "\n").encode()
    rows = cast(list[dict[str, object]], manifest["items"])
    return rows, {
        "request_count": manifest["request_count"],
        "row_count": len(rows),
        "rows_sha256": hashlib.sha256(_json(rows).encode()).hexdigest(),
        "manifest": manifest_path,
    }


def compare_company_listings(
    fetch: Fetch, requests: tuple[ListRequest, ...]
) -> tuple[dict[str, object], dict[str, bytes]]:
    started = datetime.now(UTC)
    calls: list[dict[str, object]] = []
    comparisons: list[dict[str, object]] = []
    files: dict[str, bytes] = {}
    status = "comparison_matched"
    stop_reason = None
    for request in requests:
        comparison: dict[str, object] = {"corp_code": request.corp_code}
        comparisons.append(comparison)
        mode = "full_period"
        try:
            full, comparison[mode] = _collect(
                fetch, replace(request, full_period=True), mode, calls, files
            )
            mode = "monthly"
            monthly, comparison[mode] = _collect(fetch, request, mode, calls, files)
        except CollectionError as error:
            stop_reason = str(error)
            status = (
                "stopped"
                if isinstance(error, ProviderStopped) or stop_reason in _PROVIDER_STOPS
                else "failed"
            )
            comparison.update(status=status, incomplete_mode=mode, reason=stop_reason)
            break
        if full == monthly:
            comparison["status"] = "matched"
            continue
        status = "comparison_mismatched"
        full_by_receipt = {str(row["receipt"]): row for row in full}
        monthly_by_receipt = {str(row["receipt"]): row for row in monthly}
        comparison.update(
            status="mismatched",
            missing_from_full_period=sorted(monthly_by_receipt.keys() - full_by_receipt.keys()),
            missing_from_monthly=sorted(full_by_receipt.keys() - monthly_by_receipt.keys()),
            changed_receipts=sorted(
                receipt
                for receipt in full_by_receipt.keys() & monthly_by_receipt.keys()
                if full_by_receipt[receipt] != monthly_by_receipt[receipt]
            ),
        )
    return {
        "mode": "company_history_compare",
        "status": status,
        "complete": stop_reason is None,
        "stop_reason": stop_reason,
        "started_at": started.isoformat(),
        "finished_at": datetime.now(UTC).isoformat(),
        "history_start": requests[0].start.isoformat(),
        "history_end": requests[0].end.isoformat(),
        "corp_codes": [request.corp_code for request in requests],
        "request_count": len(calls),
        "max_api_requests": _MAX_API_REQUESTS,
        "comparisons": comparisons,
        "requests": calls,
    }, files


def main() -> int:
    key = os.environ.get("DART_API_KEY", "").strip()
    if not re.fullmatch(r"[A-Za-z0-9]{40}", key):
        print("Company listing comparison failed: missing_or_invalid_key")
        return 1
    target = Path(os.environ.get("OUTPUT_DIR", "work/collect"))
    try:
        requests = _requests(
            os.environ.get("HISTORY_CORP_CODE", ""),
            os.environ.get("HISTORY_START", ""),
            os.environ.get("HISTORY_END", ""),
        )
        if target.exists() and (not target.is_dir() or any(target.iterdir())):
            raise CollectionError("unused_output_directory_required")
        report, files = compare_company_listings(
            lambda endpoint, parameters: fetch_bytes(endpoint, parameters, key), requests
        )
        rendered = _json(report) + "\n"
        ensure_no_credential(rendered, files, key)
        for relative, data in files.items():
            path = target / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        target.mkdir(parents=True, exist_ok=True)
        pending = target / "report.json.part"
        pending.write_text(rendered, encoding="utf-8")
        pending.replace(target / "report.json")
    except CollectionError as error:
        print(f"Company listing comparison failed: {error}")
        return 1
    except OSError:
        print("Company listing comparison failed: output_unavailable")
        return 1
    print(f"Company listing comparison {report['status']}, requests={report['request_count']}")
    if report["status"] == "comparison_matched":
        return 0
    return 2 if report["status"] == "stopped" else 1


if __name__ == "__main__":
    sys.exit(main())
