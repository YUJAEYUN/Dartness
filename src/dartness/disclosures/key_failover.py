"""Keep remaining OpenDART credentials scoped to one execution."""

import re
from collections.abc import Callable, Mapping
from threading import Lock

from dartness.disclosures.responses import CollectionError, DartQuotaExceeded, check_provider_error

type KeyedFetch = Callable[[str, dict[str, str], str], bytes]
DART_KEY_NAMES = ("DART_API_KEY", "DART_API_KEY_2", "DART_API_KEY_3")


def _check_quota(endpoint: str, payload: bytes) -> None:
    try:
        check_provider_error(endpoint, payload)
    except DartQuotaExceeded:
        raise
    except CollectionError:
        # Callers retain their existing response validation and diagnostics.
        return


class DartKeyPool:
    def __init__(self, keys: tuple[str, ...]) -> None:
        self.keys = keys
        self._index = 0
        self._lock = Lock()

    @classmethod
    def from_environment(cls, environment: Mapping[str, str]) -> "DartKeyPool":
        primary, *optional = (environment.get(name, "").strip() for name in DART_KEY_NAMES)
        keys = tuple(dict.fromkeys((primary, *(key for key in optional if key))))
        if any(not re.fullmatch(r"[A-Za-z0-9]{40}", key) for key in keys):
            raise CollectionError("missing_or_invalid_key")
        return cls(keys)

    def request(
        self,
        endpoint: str,
        params: dict[str, str],
        send: KeyedFetch,
        reserve: Callable[[], None],
    ) -> bytes:
        while True:
            with self._lock:
                index = self._index
                if index >= len(self.keys):
                    raise DartQuotaExceeded()
                reserve()
            try:
                payload = send(endpoint, params, self.keys[index])
                _check_quota(endpoint, payload)
            except DartQuotaExceeded:
                with self._lock:
                    # An overlapping failure on an older key must not retire its successor.
                    if self._index == index:
                        self._index += 1
            else:
                return payload
