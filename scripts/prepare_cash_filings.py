"""Build per-receipt execution metadata from an explicitly pinned local request log."""

import argparse
import hashlib
import json
import re
from pathlib import Path

from dartness.cash.contract import FINANCIAL_API_ENDPOINT
from dartness.cash.stored_json import decode_cash_object
from dartness.cash.workflows.financial_routing import filing_settings, parse_filings
from dartness.disclosures.bundle import (
    collection_array,
    collection_integer,
    collection_object,
    collection_text,
    read_collection_file,
)


def _filing(root: Path, record: dict[str, object]) -> dict[str, object] | None:
    params = collection_object(record["parameters"])
    if set(params) != {"corp_code", "bsns_year", "reprt_code", "fs_div"}:
        raise ValueError("invalid_financial_request")
    if params.pop("fs_div") != "OFS":
        return None
    name = collection_text(record.get("file"))
    if not re.fullmatch(r"raw/api-[0-9]+-fnlttSinglAcntAll\.json", name):
        raise ValueError("invalid_financial_filename")
    payload = read_collection_file(root, name, 4 * 1024 * 1024)
    if (
        len(payload) != collection_integer(record.get("bytes"))
        or hashlib.sha256(payload).hexdigest() != record.get("sha256")
    ):
        raise ValueError("financial_response_changed")
    data = decode_cash_object(payload)
    if data.get("status") == "013":
        return None
    rows = collection_array(data.get("list"))
    if data.get("status") != "000" or not 1 <= len(rows) <= 10000:
        raise ValueError("no_financial_identity")
    params["rcept_no"] = collection_object(rows[0]).get("rcept_no")
    for raw in rows:
        row = collection_object(raw)
        if row.get("fs_div", "OFS") != "OFS" or any(row.get(k) != v for k, v in params.items()):
            raise ValueError("financial_response_identity_mismatch")
    return params


def prepare_filings(path: Path, expected_sha256: str) -> dict[str, object]:
    """Select identity only. A pin verifies integrity, not origin or current validity."""
    manifest = read_collection_file(path.parent, path.name, 4 * 1024 * 1024)
    if hashlib.sha256(manifest).hexdigest() != expected_sha256:
        raise ValueError("financial_context_changed")
    bindings = []
    for raw in collection_array(decode_cash_object(manifest).get("requests")):
        item = collection_object(raw)
        if item.get("endpoint") != FINANCIAL_API_ENDPOINT or "failure" in item:
            continue
        filing = _filing(path.parent, item)
        if filing is not None:
            bindings.append(filing)
    return filing_settings(parse_filings(bindings))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("--sha256", required=True)
    args = parser.parse_args()
    try:
        settings = prepare_filings(args.manifest, args.sha256)
    except (KeyError, OSError, ValueError):
        parser.error("verified financial request log and responses required")
    print(json.dumps(settings, separators=(",", ":")))


if __name__ == "__main__":
    main()
