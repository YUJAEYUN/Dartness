"""Bounded official DART viewer transport, independent of financial features."""

import urllib.error
import urllib.request
from typing import NoReturn

from dartness.disclosures.viewer import MAX_VIEWER_PAGE_BYTES, decode_viewer_page, viewer_parameters


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(
        self, req: object, fp: object, code: int, msg: str, headers: object, newurl: str
    ) -> NoReturn:
        raise ValueError("viewer_redirect_rejected")


def fetch_dart_viewer(url: str) -> bytes:
    viewer_parameters(url)
    request = urllib.request.Request(url, headers={"User-Agent": "Dartness evidence check"})
    try:
        with urllib.request.build_opener(_NoRedirect()).open(request, timeout=30) as response:
            payload: object = response.read(MAX_VIEWER_PAGE_BYTES + 1)
    except urllib.error.HTTPError as error:
        raise ValueError(
            "viewer_rate_limit" if error.code == 429 else "viewer_transport_error"
        ) from None
    except (urllib.error.URLError, TimeoutError, OSError):
        raise ValueError("viewer_transport_error") from None
    if not isinstance(payload, bytes):
        raise ValueError("invalid_viewer_response")
    decode_viewer_page(payload)
    return payload
