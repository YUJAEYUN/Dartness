"""Bounded response/archive validation; no HTTP requests or financial feature imports."""

import io
import json
import zipfile
import zlib
from xml.etree import ElementTree

from dartness.disclosures.types import Fetch as Fetch

_MAX_UNCOMPRESSED = 128 * 1024 * 1024


class CollectionError(Exception):
    """A safe, fixed diagnostic code; never includes a URL or upstream message."""


class ProviderStopped(CollectionError):
    """No new network requests may start in this execution after a provider failure."""


class DartQuotaExceeded(CollectionError):
    """OpenDART explicitly returned status 020 for the credential in use."""

    def __init__(self) -> None:
        super().__init__("rate_limit")


def _provider_fields(pairs: list[tuple[str, object]]) -> dict[str, object]:
    fields = dict(pairs)
    if fields.get("status") == "020" and sum(name == "status" for name, _ in pairs) != 1:
        raise CollectionError("invalid_response")
    return fields


def check_provider_error(endpoint: str, payload: bytes) -> None:
    """Inspect official error envelopes; JSON's BOM support must match downstream parsers."""
    raw = payload.lstrip()
    text: str | None = None
    for marker, encoding in (
        (b"\xff\xfe\x00\x00", "utf-32"),
        (b"\x00\x00\xfe\xff", "utf-32"),
        (b"\xff\xfe", "utf-16"),
        (b"\xfe\xff", "utf-16"),
        (b"\xef\xbb\xbf", "utf-8-sig"),
    ):
        if raw.startswith(marker):
            try:
                text = raw.decode(encoding).lstrip()
            except UnicodeError:
                raise CollectionError("invalid_response") from None
            break
    if endpoint.endswith(".json") or raw.startswith(b"{") or (text and text.startswith("{")):
        try:
            data = json.loads(text if text is not None else raw, object_pairs_hook=_provider_fields)
        except (ValueError, UnicodeError):
            raise CollectionError("invalid_response") from None
        status = data.get("status") if isinstance(data, dict) else None
    elif raw.startswith((b"<?xml", b"<result")) or (text and text.startswith("<")):
        envelope = _xml(text if text is not None else raw)
        status = envelope.findtext("status")
        if status == "020" and (envelope.tag != "result" or len(envelope.findall("status")) != 1):
            raise CollectionError("invalid_response")
    else:
        return
    if status not in ("000", "013", "014"):
        _api_status(status)


def _xml(payload: bytes | str) -> ElementTree.Element:
    upper = payload.upper()
    unsafe = (
        b"<!DOCTYPE" in upper or b"<!ENTITY" in upper
        if isinstance(upper, bytes)
        else "<!DOCTYPE" in upper or "<!ENTITY" in upper
    )
    if unsafe:
        raise CollectionError("unsafe_xml")
    try:
        return ElementTree.fromstring(payload)
    except ElementTree.ParseError:
        raise CollectionError("invalid_xml") from None


def _api_status(status: object) -> None:
    if not isinstance(status, str):
        raise CollectionError("invalid_response")
    if status == "000":
        return
    if status == "020":
        raise DartQuotaExceeded()
    groups = {
        "010": "authentication",
        "011": "authentication",
        "012": "ip_restricted",
        "013": "no_data",
        "014": "missing_file",
        "800": "maintenance",
        "901": "authentication",
    }
    raise CollectionError(groups.get(status or "", "api_error"))


def read_archive(payload: bytes) -> dict[str, bytes]:
    if not zipfile.is_zipfile(io.BytesIO(payload)):
        _api_status(_xml(payload).findtext("status"))
        raise CollectionError("expected_zip")
    try:
        with zipfile.ZipFile(io.BytesIO(payload)) as archive:
            entries = archive.infolist()
            if len(entries) > 100 or sum(x.file_size for x in entries) > _MAX_UNCOMPRESSED:
                raise CollectionError("archive_too_large")
            if len({x.filename for x in entries}) != len(entries):
                raise CollectionError("duplicate_archive_entries")
            return {x.filename: archive.read(x) for x in entries if not x.is_dir()}
    except (zipfile.BadZipFile, RuntimeError, NotImplementedError, EOFError, zlib.error):
        raise CollectionError("invalid_zip") from None
