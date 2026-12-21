"""Find registered filers from complete, bounded OpenDART listing windows."""

import hashlib
import json
import re
from collections.abc import Callable
from datetime import UTC, date, datetime
from xml.etree import ElementTree
from zoneinfo import ZoneInfo

from dartness.disclosures.document import PERIODIC_KINDS
from dartness.disclosures.history import MAX_HISTORY_BYTES, validate_history_budget
from dartness.disclosures.listing import ListRequest, ListResult, collect_list, month_windows
from dartness.disclosures.responses import CollectionError, _xml, read_archive
from dartness.disclosures.types import Fetch

MARKET_WINDOW_MODE = "market_discovery_window"
type SaveSource = Callable[[str, bytes], None]


def parse_discovery_dates(start: str, end: str) -> tuple[date, date]:
    try:
        if not all(re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", day) for day in (start, end)):
            raise ValueError("invalid_date")
        first, last = date.fromisoformat(start), date.fromisoformat(end)
        if not first <= last <= datetime.now(ZoneInfo("Asia/Seoul")).date():
            raise ValueError("invalid_date_range")
    except ValueError:
        raise CollectionError("invalid_discovery_dates") from None
    return first, last


def read_registry_xml(payload: bytes) -> ElementTree.Element:
    files = read_archive(payload)
    if len(files) != 1 or any(not name.lower().endswith(".xml") for name in files):
        raise CollectionError("invalid_registry_archive")
    try:
        source = next(iter(files.values())).decode("utf-8-sig")
    except UnicodeError:
        raise CollectionError("invalid_registry_archive") from None
    root = _xml(source)
    if root.tag != "result":
        raise CollectionError("invalid_registry_archive")
    return root


def _registered_codes(payload: bytes) -> set[str]:
    codes: set[str] = set()
    for row in read_registry_xml(payload).findall("list"):
        code = row.findtext("corp_code", "").strip()
        if not re.fullmatch(r"[0-9]{8}", code) or code in codes:
            raise CollectionError("invalid_or_duplicate_registry_code")
        codes.add(code)
    if not codes:
        raise CollectionError("empty_registry")
    return codes


def _collect_window(
    fetch: Fetch,
    request: ListRequest,
    remaining: int | None,
    folder: str,
    save: SaveSource,
) -> tuple[ListResult, str]:
    if remaining == 0:
        raise CollectionError("listing_request_budget")
    responses: list[dict[str, object]] = []
    captured_bytes = 0
    started_at = datetime.now(UTC)

    def capture(params: dict[str, str], payload: bytes) -> None:
        nonlocal captured_bytes
        captured_bytes += len(payload)
        if captured_bytes > MAX_HISTORY_BYTES:
            raise CollectionError("market_window_too_large")
        name = f"page-{len(responses) + 1:04}.json"
        save(f"{folder}/{name}", payload)
        responses.append(
            {
                "file": name,
                "parameters": params,
                "response_sha256": hashlib.sha256(payload).hexdigest(),
            }
        )

    result = collect_list(request, max_requests=remaining, fetch=fetch, save_page=capture)
    manifest = {
        "mode": MARKET_WINDOW_MODE,
        "complete": True,
        "started_at": started_at.isoformat(),
        "collected_at": datetime.now(UTC).isoformat(),
        "start": request.start.isoformat(),
        "end": request.end.isoformat(),
        "request_count": result.requests,
        "filing_count": len(result.items),
        "responses": responses,
    }
    path = f"{folder}/manifest.json"
    save(path, (json.dumps(manifest, ensure_ascii=False, indent=2) + "\n").encode())
    return result, path


def collect_market_window(
    fetch: Fetch,
    start: date,
    end: date,
    *,
    max_requests: int | None,
    save: SaveSource,
) -> dict[str, object]:
    """Read one list interval for a separately pinned roster, without classifying issuers."""
    validate_history_budget(max_requests)
    if len(month_windows(start, end)) != 1:
        raise CollectionError("single_market_month_required")
    started = datetime.now(UTC)
    result, path = _collect_window(
        fetch, ListRequest(start, end), max_requests, f"windows/{start:%Y-%m}", save
    )
    return {
        "mode": "market_window_only",
        "complete": True,
        "start": start.isoformat(),
        "end": end.isoformat(),
        "started_at": started.isoformat(),
        "collected_at": datetime.now(UTC).isoformat(),
        "request_count": result.requests,
        "counts": {"filing_count": len(result.items)},
        "list_manifest": path,
    }


def discover_market_filings(
    fetch: Fetch,
    start: date,
    end: date,
    *,
    max_requests: int | None,
    save: SaveSource,
) -> dict[str, object]:
    """Persist one verified month at a time, publishing a complete index after all windows."""
    validate_history_budget(max_requests)
    windows = month_windows(start, end)
    if max_requests is not None and max_requests < 1 + len(windows):
        raise CollectionError("listing_request_budget")
    started_at = datetime.now(UTC)
    registry = fetch("corpCode.xml", {})
    registry_observed_at = datetime.now(UTC)
    registered = _registered_codes(registry)
    save("registry.zip", registry)
    calls = 1
    receipts: set[str] = set()
    filers: set[str] = set()
    candidate_codes: set[str] = set()
    candidates: list[dict[str, str]] = []
    completed_windows = []

    for first, last in windows:
        remaining = None if max_requests is None else max_requests - calls
        result, path = _collect_window(
            fetch, ListRequest(first, last), remaining, f"windows/{first:%Y-%m}", save
        )
        calls += result.requests
        completed_windows.append(
            {
                "start": first.isoformat(),
                "end": last.isoformat(),
                "list_manifest": path,
                "filing_count": len(result.items),
                "request_count": result.requests,
            }
        )
        for row in result.items:
            if row.receipt in receipts:
                raise CollectionError("cross_window_duplicate_receipt")
            receipts.add(row.receipt)
            filers.add(row.corp_code)
            if row.corp_code in registered and any(
                kind in row.report_name for kind in PERIODIC_KINDS.values()
            ):
                candidate_codes.add(row.corp_code)
                candidates.append(
                    {
                        "corp_code": row.corp_code,
                        "corp_name": row.corp_name,
                        "title": row.report_name,
                        "filed_on": row.filed_on.isoformat(),
                        "receipt": row.receipt,
                        "source_url": row.source_url,
                        "list_manifest": path,
                    }
                )

    unmatched = filers - registered
    registered_filers = len(filers) - len(unmatched)
    return {
        "mode": "market_discovery",
        "complete": True,
        "start": start.isoformat(),
        "end": end.isoformat(),
        "started_at": started_at.isoformat(),
        "collected_at": datetime.now(UTC).isoformat(),
        "request_count": calls,
        "registry": {
            "file": "registry.zip",
            "sha256": hashlib.sha256(registry).hexdigest(),
            "observed_at": registry_observed_at.isoformat(),
        },
        "counts": {
            "filing_count": len(receipts),
            "registered_company_count": len(registered),
            "registered_filing_company_count": registered_filers,
            "registered_no_filing_count": len(registered) - registered_filers,
            "unmatched_company_count": len(unmatched),
            "candidate_company_count": len(candidate_codes),
            "candidate_filing_count": len(candidates),
        },
        "unmatched_company_codes": sorted(unmatched),
        "candidate_filings": candidates,
        "windows": completed_windows,
    }
