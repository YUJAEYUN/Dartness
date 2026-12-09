"""Bounded source collection for explicitly supplied receipts; no filing selection."""

import hashlib
import json
import re
from collections.abc import Mapping
from datetime import UTC, datetime
from html import unescape

from dartness.disclosures.responses import CollectionError, read_archive
from dartness.disclosures.types import Fetch


def parse_receipts(raw: str) -> list[str]:
    receipts = [value.strip() for value in raw.split(",")]
    if not 1 <= len(receipts) <= 2 or len(set(receipts)) != len(receipts):
        raise CollectionError("invalid_receipt_count")
    if any(not re.fullmatch(r"[0-9]{14}", value) for value in receipts):
        raise CollectionError("invalid_receipt")
    return receipts


def collect_receipts(
    fetch: Fetch, receipts: list[str], *, include_main_document: bool = False
) -> tuple[dict[str, object], dict[str, bytes]]:
    # Revalidate before making even the first request.
    wanted = parse_receipts(",".join(receipts))
    files: dict[str, bytes] = {}
    reports: list[dict[str, object]] = []
    for receipt in wanted:
        archive = fetch("document.xml", {"rcept_no": receipt})
        documents = read_archive(archive)
        main_name = receipt + ".xml"
        if main_name not in documents:
            raise CollectionError("requested_main_document_missing")
        files[f"{receipt}/document.zip"] = archive
        if include_main_document:
            files[f"{receipt}/{main_name}"] = documents[main_name]
        reports.append(
            {
                "receipt": receipt,
                "status": "collected",
                "dart_url": f"https://dart.fss.or.kr/dsaf001/main.do?rcpNo={receipt}",
                "archive_sha256": hashlib.sha256(archive).hexdigest(),
                "main_document": main_name,
                "main_document_sha256": hashlib.sha256(documents[main_name]).hexdigest(),
                "documents": [
                    {"name": name, "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}
                    for name, data in sorted(documents.items())
                ],
            }
        )
    return {
        "purpose": "exact receipt source collection; no extraction, relation or version selection",
        "mode": "exact_receipts",
        "complete": True,
        "collected_at": datetime.now(UTC).isoformat(),
        "request_count": len(wanted),
        "requested_receipts": wanted,
        "reports": reports,
    }, files


def _decode_xml_for_credential_scan(data: bytes) -> str:
    for markers, encoding in (
        ((b"\xff\xfe\x00\x00", b"\x00\x00\xfe\xff"), "utf-32"),
        ((b"\xff\xfe", b"\xfe\xff"), "utf-16"),
        ((b"<\x00\x00\x00",), "utf-32-le"),
        ((b"\x00\x00\x00<",), "utf-32-be"),
        ((b"<\x00",), "utf-16-le"),
        ((b"\x00<",), "utf-16-be"),
    ):
        if data.startswith(markers):
            return unescape(data.decode(encoding, errors="replace"))
    return unescape(data.decode("utf-8", errors="replace"))


def ensure_no_credential(
    rendered: str, files: Mapping[str, bytes], key: str | tuple[str, ...]
) -> None:
    """Check ZIP members too: compressed output must not hide a key from the wire scan."""
    keys = (key,) if isinstance(key, str) else key
    if any(value in rendered for value in keys):
        raise CollectionError("credential_in_output")
    encoded = tuple(value.encode() for value in keys)
    for name, data in files.items():
        if any(value in data for value in encoded):
            raise CollectionError("credential_in_output")
        if name.endswith(".zip"):
            members = read_archive(data)
            if any(value in member for member in members.values() for value in encoded):
                raise CollectionError("credential_in_output")
            for member_name, member in members.items():
                if member_name.lower().endswith(".xml") and (b"&#" in member or b"\x00" in member):
                    text = _decode_xml_for_credential_scan(member)
                    if any(value in text for value in keys):
                        raise CollectionError("credential_in_output")
        if name.endswith(".json") and (b"\\u" in data or b"\x00" in data):
            try:
                text = json.dumps(json.loads(data, object_pairs_hook=list), ensure_ascii=False)
            except ValueError:
                raise CollectionError("invalid_response") from None
            if any(value in text for value in keys):
                raise CollectionError("credential_in_output")
