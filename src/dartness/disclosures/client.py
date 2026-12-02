"""Bounded official OpenDART transport and archive validation; no pilot execution."""

import io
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
    except urllib.error.HTTPError:
        raise CollectionError("http_error") from None
    except (urllib.error.URLError, TimeoutError, OSError):
        raise CollectionError("network_error") from None
    if not isinstance(payload, bytes):
        raise CollectionError("invalid_response")
    if len(payload) > _MAX_DOWNLOAD:
        raise CollectionError("download_too_large")
    if key.encode() in payload:
        raise CollectionError("credential_in_response")
    return payload


def _xml(payload: bytes) -> ElementTree.Element:
    if b"<!DOCTYPE" in payload.upper() or b"<!ENTITY" in payload.upper():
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
