"""Bounded official OpenDART transport and archive validation; no pilot execution."""

import io
import json
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from collections.abc import Callable
from typing import NoReturn
from xml.etree import ElementTree

_MAX_DOWNLOAD = 32 * 1024 * 1024

_MAX_UNCOMPRESSED = 128 * 1024 * 1024

type Fetch = Callable[[str, dict[str, str]], bytes]


class CollectionError(Exception):
    """A safe, fixed diagnostic code; never includes a URL or upstream message."""


class ProviderStopped(CollectionError):
    """No new network requests may start in this execution after a provider failure."""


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
            data = json.loads(text if text is not None else raw)
        except (ValueError, UnicodeError):
            raise CollectionError("invalid_response") from None
        status = data.get("status") if isinstance(data, dict) else None
    elif raw.startswith((b"<?xml", b"<result")) or (text and text.startswith("<")):
        status = _xml(text if text is not None else raw).findtext("status")
    else:
        return
    if status not in ("000", "013", "014"):
        _api_status(status)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(
        self, req: object, fp: object, code: int, msg: str, headers: object, newurl: str
    ) -> NoReturn:
        raise CollectionError("redirect_rejected")


def fetch_bytes(endpoint: str, params: dict[str, str], key: str) -> bytes:
    if endpoint not in {
        "corpCode.xml",
        "company.json",
        "list.json",
        "document.xml",
        "fnlttSinglAcntAll.json",
    }:
        raise CollectionError("unsupported_endpoint")
    query = urllib.parse.urlencode({**params, "crtfc_key": key})
    request = urllib.request.Request(f"https://opendart.fss.or.kr/api/{endpoint}?{query}")
    try:
        with urllib.request.build_opener(_NoRedirect()).open(request, timeout=30) as response:
            payload: object = response.read(_MAX_DOWNLOAD + 1)
    except urllib.error.HTTPError as error:
        raise CollectionError("rate_limit" if error.code == 429 else "http_error") from None
    except (urllib.error.URLError, TimeoutError, OSError):
        raise CollectionError("network_error") from None
    if not isinstance(payload, bytes):
        raise CollectionError("invalid_response")
    if len(payload) > _MAX_DOWNLOAD:
        raise CollectionError("download_too_large")
    if key.encode() in payload:
        raise CollectionError("credential_in_response")
    return payload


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
    groups = {
        "010": "authentication",
        "011": "authentication",
        "012": "ip_restricted",
        "013": "no_data",
        "014": "missing_file",
        "020": "rate_limit",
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
    except (zipfile.BadZipFile, RuntimeError, NotImplementedError):
        raise CollectionError("invalid_zip") from None
