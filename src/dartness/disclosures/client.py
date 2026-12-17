"""Bounded official OpenDART transport and archive validation; no pilot execution."""

import urllib.error
import urllib.parse
import urllib.request
from typing import NoReturn

from dartness.disclosures.responses import CollectionError as CollectionError
from dartness.disclosures.responses import ProviderStopped as ProviderStopped
from dartness.disclosures.responses import _api_status as _api_status
from dartness.disclosures.responses import _xml as _xml
from dartness.disclosures.responses import check_provider_error as check_provider_error
from dartness.disclosures.responses import read_archive as read_archive
from dartness.disclosures.types import Fetch as Fetch

_MAX_DOWNLOAD = 32 * 1024 * 1024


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
        "fnlttXbrl.xml",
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
