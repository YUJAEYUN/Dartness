"""Connect one explicit listing choice to its collected source."""

import hashlib
import json
import re
from dataclasses import asdict
from datetime import date
from pathlib import Path

from dartness.disclosures.bundle import (
    collection_array,
    collection_object,
    collection_text,
    load_saved_list,
    read_collection_json,
    read_verified_archive,
)
from dartness.disclosures.responses import CollectionError
from dartness.disclosures.types import Disclosure


def _selection_digest(selection: dict[str, object]) -> str:
    return hashlib.sha256(json.dumps(selection, sort_keys=True).encode()).hexdigest()


def select_filing(list_manifest: Path, receipt: str) -> dict[str, object]:
    try:
        items = load_saved_list(list_manifest)
    except (ValueError, OSError, CollectionError, RuntimeError):
        raise CollectionError("invalid_listing_bundle") from None
    for item in items:
        if item.receipt == receipt:
            selection = {**asdict(item), "filed_on": item.filed_on.isoformat()}
            return {
                "selected_filing": selection,
                "selected_filing_sha256": _selection_digest(selection),
            }
    raise CollectionError("selected_receipt_not_in_list")


def _disclosure(selection: dict[str, object]) -> Disclosure:
    receipt = collection_text(selection.get("receipt"))
    corp_code = collection_text(selection.get("corp_code"))
    filed_on = collection_text(selection.get("filed_on"))
    if (
        not re.fullmatch(r"[0-9]{14}", receipt)
        or not re.fullmatch(r"[0-9]{8}", corp_code)
        or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", filed_on)
    ):
        raise ValueError("invalid_selected_filing")
    return Disclosure(
        receipt,
        corp_code,
        collection_text(selection.get("corp_name")),
        collection_text(selection.get("corp_cls")),
        collection_text(selection.get("stock_code"), empty=True),
        collection_text(selection.get("report_name")),
        date.fromisoformat(filed_on),
        collection_text(selection.get("filer_name"), empty=True),
        collection_text(selection.get("remarks"), empty=True),
    )


def read_selected_archive(path: Path) -> tuple[Disclosure, bytes]:
    manifest = read_collection_json(path)
    if manifest.get("mode") != "exact_receipts" or manifest.get("complete") is not True:
        raise ValueError("complete_selected_document_required")
    selection = collection_object(manifest.get("selected_filing"))
    if manifest.get("selected_filing_sha256") != _selection_digest(selection):
        raise ValueError("selected_filing_metadata_mismatch")
    filing = _disclosure(selection)
    records = collection_array(manifest.get("reports"))
    if manifest.get("requested_receipts") != [filing.receipt] or len(records) != 1:
        raise ValueError("selected_receipt_mismatch")
    record = collection_object(records[0])
    main_name = filing.receipt + ".xml"
    if (
        record.get("receipt") != filing.receipt
        or record.get("main_document") != main_name
        or record.get("dart_url") != filing.source_url
        or record.get("status") != "collected"
    ):
        raise ValueError("selected_document_mismatch")
    members = [collection_object(item) for item in collection_array(record.get("documents"))]
    if not any(
        member.get("name") == main_name
        and member.get("sha256") == record.get("main_document_sha256")
        for member in members
    ):
        raise ValueError("selected_main_document_mismatch")
    archive = read_verified_archive(
        path.parent,
        f"{filing.receipt}/document.zip",
        record,
        collection_text(record.get("archive_sha256")),
    )
    return filing, archive
