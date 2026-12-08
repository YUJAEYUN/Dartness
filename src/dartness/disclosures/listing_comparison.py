"""Compare a fixed public OpenDART listing window using an injected transport."""

import hashlib
import json
from dataclasses import asdict
from datetime import date

from dartness.disclosures.listing import ListRequest, ListResult, collect_list
from dartness.disclosures.responses import CollectionError
from dartness.disclosures.types import Disclosure, Fetch

SEARCH_DATE = date(2026, 11, 27)
_NO_RESULTS_CORP = "00118804"
_CORRECTION_CORP = "00126380"
_CORRECTION_MARKERS = {
    "20261127000031": ("임원ㆍ주요주주특정증권등소유상황보고서", "정"),
    "20261127001233": ("[기재정정]임원ㆍ주요주주특정증권등소유상황보고서", ""),
}


def _json_sha256(value: object) -> str:
    canonical = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode()).hexdigest()


def _capture(
    request: ListRequest, remaining: int, fetch: Fetch
) -> tuple[ListResult, list[dict[str, str]]]:
    if remaining < 1:
        raise CollectionError("live_request_budget")
    hashes: list[dict[str, str]] = []

    def record(endpoint: str, params: dict[str, str]) -> bytes:
        request_sha256 = _json_sha256({"endpoint": endpoint, "parameters": params})
        payload = fetch(endpoint, params)
        hashes.append(
            {
                "request_sha256": request_sha256,
                "response_sha256": hashlib.sha256(payload).hexdigest(),
            }
        )
        return payload

    return collect_list(request, max_requests=remaining, fetch=record), hashes


def _summarize(rows: tuple[Disclosure, ...]) -> dict[str, object]:
    return {
        "rows": len(rows),
        "rows_sha256": _json_sha256(
            [asdict(row) | {"filed_on": row.filed_on.isoformat()} for row in rows]
        ),
        "correction_marker_rows": sum(
            "정정" in row.report_name or "정" in row.remarks for row in rows
        ),
    }


def compare_public_listings(max_requests: int, *, fetch: Fetch) -> dict[str, object]:
    market, market_hashes = _capture(ListRequest(SEARCH_DATE, SEARCH_DATE), max_requests, fetch)
    direct_requests = 0
    comparisons = []
    differences = []
    matched_count = 0
    saw_empty = False
    saw_correction = False
    for corp_code in (_NO_RESULTS_CORP, _CORRECTION_CORP):
        direct, direct_hashes = _capture(
            ListRequest(SEARCH_DATE, SEARCH_DATE, corp_code),
            max_requests - market.requests - direct_requests,
            fetch,
        )
        direct_requests += direct.requests
        projected = tuple(row for row in market.items if row.corp_code == corp_code)
        projected_by_receipt = {row.receipt: row for row in projected}
        direct_by_receipt = {row.receipt: row for row in direct.items}
        equal = projected == direct.items
        direct_summary = _summarize(direct.items)
        if equal:
            matched_count += 1
            if corp_code == _NO_RESULTS_CORP:
                saw_empty = not direct.items
            else:
                observed_markers = {
                    row.receipt: (row.report_name, row.remarks)
                    for row in direct.items
                    if row.receipt in _CORRECTION_MARKERS
                }
                saw_correction = observed_markers == _CORRECTION_MARKERS
        comparisons.append(
            {
                "corp_code": corp_code,
                "match": equal,
                "market_projection": _summarize(projected),
                "direct_listing": direct_summary,
                "direct_pages": direct_hashes,
            }
        )
        if not equal:
            differences.append(
                {
                    "corp_code": corp_code,
                    "missing_from_market": sorted(direct_by_receipt.keys() - projected_by_receipt),
                    "missing_from_direct": sorted(projected_by_receipt.keys() - direct_by_receipt),
                    "changed_receipts": sorted(
                        receipt
                        for receipt in projected_by_receipt.keys() & direct_by_receipt
                        if projected_by_receipt[receipt] != direct_by_receipt[receipt]
                    ),
                }
            )
    status = "comparison_matched"
    if matched_count != len(comparisons):
        status = "comparison_mismatched"
    elif not (saw_empty and saw_correction):
        status = "comparison_incomplete"
    return {
        "status": status,
        "market_pagination_complete": True,
        "market_rows": len(market.items),
        "market_requests": market.requests,
        "direct_requests": direct_requests,
        "comparison_count": len(comparisons),
        "matched_comparison_count": matched_count,
        "no_result_case_observed": saw_empty,
        "correction_marker_case_observed": saw_correction,
        "comparison_evidence": {
            "search_date": SEARCH_DATE.isoformat(),
            "market_pages": market_hashes,
            "companies": comparisons,
        },
        "differences": differences,
    }
