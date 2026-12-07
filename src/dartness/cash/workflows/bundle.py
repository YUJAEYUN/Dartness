"""Materialize cash-specific inputs from verified stored collection files."""

import hashlib
import re
from datetime import datetime
from pathlib import Path

from dartness.cash.extraction.candidates import StoredCashReport
from dartness.cash.workflows.latest import BodyObservation, CorrectionPair
from dartness.correction_binding import CorrectionWebInputs
from dartness.disclosures.bundle import (
    collection_array,
    collection_integer,
    collection_object,
    collection_text,
    read_collection_file,
    read_collection_json,
    read_verified_archive,
    read_web_file,
)
from dartness.disclosures.responses import read_archive
from dartness.disclosures.types import Disclosure


def load_reports(
    roots: tuple[Path, ...], rows: tuple[Disclosure, ...]
) -> tuple[StoredCashReport, ...]:
    expected = {
        r.receipt: r
        for r in rows
        if any(k in r.report_name for k in ("사업보고서", "반기보고서", "분기보고서"))
    }
    loaded: dict[str, StoredCashReport] = {}
    for root in roots:
        manifest = read_collection_json(root / "manifest.json")
        exact = manifest.get("mode") == "exact_receipts"
        if exact:
            if manifest.get("complete") is not True:
                raise ValueError("complete_receipt_collection_required")
            records = collection_array(manifest.get("reports"))
        elif manifest.get("mode") in (None, "annual"):
            records = collection_array(manifest.get("companies"))
        else:
            raise ValueError("unsupported_source_collection_mode")
        if exact and not 1 <= len(records) <= 2:
            raise ValueError("invalid_collection_receipt_count")
        receipts = []
        for value in records:
            record = collection_object(value)
            if record.get("status") != "collected":
                raise ValueError("source_collection_incomplete")
            receipt = collection_text(record.get("receipt" if exact else "rcept_no"))
            if not re.fullmatch(r"[0-9]{14}", receipt) or receipt not in expected:
                raise ValueError("unexpected_report_receipt")
            if receipt in loaded:
                raise ValueError("duplicate_report_archive")
            row = expected[receipt]
            if record.get("dart_url") != row.source_url:
                raise ValueError("archive_source_url_mismatch")
            if exact:
                filename = receipt + "/document.zip"
                digest = collection_text(record.get("archive_sha256"))
            else:
                if (
                    record.get("corp_code") != row.corp_code
                    or record.get("stock_code") != row.stock_code
                ):
                    raise ValueError("annual_collection_company_mismatch")
                filename = row.stock_code + "/document.zip"
                digest = collection_text(record.get("zip_sha256"))
            archive = read_verified_archive(root, filename, record, digest)
            members = read_archive(archive)
            main = receipt + ".xml"
            if main not in members:
                raise ValueError("main_document_missing")
            if exact and (
                record.get("main_document") != main
                or record.get("main_document_sha256") != hashlib.sha256(members[main]).hexdigest()
            ):
                raise ValueError("main_document_declaration_mismatch")
            loaded[receipt] = StoredCashReport(row, archive)
            receipts.append(receipt)
        if exact and (
            manifest.get("requested_receipts") != receipts
            or collection_integer(manifest.get("request_count")) != len(receipts)
        ):
            raise ValueError("receipt_summary_mismatch")
    if set(loaded) != set(expected):
        raise ValueError("periodic_archives_incomplete")
    return tuple(loaded[r.receipt] for r in rows if r.receipt in loaded)


def load_body(receipt: str, path: Path, observed_at: datetime) -> BodyObservation:
    if not re.fullmatch(r"[0-9]{14}", receipt):
        raise ValueError("body_receipt_required")
    return BodyObservation(receipt, read_web_file(path), observed_at)


def load_correction_pair(path: Path) -> CorrectionPair:
    record = read_collection_json(path)
    original, correction = (
        collection_text(record.get("original_receipt")),
        collection_text(record.get("correction_receipt")),
    )
    if any(not re.fullmatch(r"[0-9]{14}", r) for r in (original, correction)):
        raise ValueError("correction_receipts_required")
    files = tuple(
        read_collection_file(path.parent, collection_text(record.get(field)), 2 * 1024 * 1024)
        for field in ("original_main", "correction_main", "errata_html")
    )
    web = CorrectionWebInputs(
        files[0],
        files[1],
        files[2],
        collection_text(record.get("errata_url")),
        datetime.fromisoformat(collection_text(record.get("observed_at"))),
    )
    return CorrectionPair(original, correction, web)
