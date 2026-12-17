"""Use synthetic DART messages to verify key failover and the public request budget."""

import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier, Lock

import pytest

from dartness import filing_tools
from dartness.disclosures.key_failover import DartKeyPool
from dartness.disclosures.receipts import ensure_no_credential
from dartness.disclosures.responses import CollectionError, check_provider_error
from tests.disclosures.test_dart_collect import KEY, archive
from tests.disclosures.test_market_discovery import FIRST_PAGE, REGISTRY, SECOND_PAGE

SECOND_KEY = "B" * 40
THIRD_KEY = "C" * 40
CONFIGURED_KEYS = {
    "DART_API_KEY": KEY,
    "DART_API_KEY_2": SECOND_KEY,
    "DART_API_KEY_3": THIRD_KEY,
}
QUOTA = b'{"status":"020","message":"Synthetic quota limit"}'
EMPTY = b'{"status":"013"}'


@pytest.mark.parametrize(
    ("environment", "expected"),
    [
        ({"DART_API_KEY": KEY}, (KEY,)),
        ({**CONFIGURED_KEYS, "DART_API_KEY_2": ""}, (KEY, THIRD_KEY)),
        ({**CONFIGURED_KEYS, "DART_API_KEY_2": f" {KEY} "}, (KEY, THIRD_KEY)),
    ],
)
def test_optional_keys_are_ordered_and_distinct(
    environment: dict[str, str], expected: tuple[str, ...]
) -> None:
    assert DartKeyPool.from_environment(environment).keys == expected


@pytest.mark.parametrize(
    "environment",
    [
        {**CONFIGURED_KEYS, "DART_API_KEY": ""},
        {**CONFIGURED_KEYS, "DART_API_KEY_2": "invalid credential"},
    ],
)
def test_invalid_required_or_configured_key_is_rejected(environment: dict[str, str]) -> None:
    with pytest.raises(CollectionError):
        DartKeyPool.from_environment(environment)


@pytest.mark.parametrize(
    ("endpoint", "quota"),
    [
        ("list.json", b"\xef\xbb\xbf" + QUOTA),
        ("document.xml", "<result><status>020</status></result>".encode("utf-16")),
    ],
)
def test_dart_quota_retries_the_same_request_then_keeps_the_next_key(
    endpoint: str, quota: bytes
) -> None:
    pool = DartKeyPool.from_environment(CONFIGURED_KEYS)
    calls: list[tuple[str, dict[str, str], str]] = []
    reservations = 0

    def reserve() -> None:
        nonlocal reservations
        reservations += 1

    def send(name: str, params: dict[str, str], key: str) -> bytes:
        calls.append((name, params.copy(), key))
        return quota if key == KEY else EMPTY

    spec = {"page_no": "1"} if endpoint == "list.json" else {"rcept_no": "20260331000001"}
    assert pool.request(endpoint, spec, send, reserve) == EMPTY
    assert pool.request("list.json", {"page_no": "2"}, send, reserve) == EMPTY
    assert calls == [
        (endpoint, spec, KEY),
        (endpoint, spec, SECOND_KEY),
        ("list.json", {"page_no": "2"}, SECOND_KEY),
    ]
    assert reservations == len(calls)


@pytest.mark.parametrize(
    ("response", "reason"),
    [
        (b'{"status":"010"}', "authentication"),
        (b'{"status":"012"}', "ip_restricted"),
        (b'{"status":"800"}', "maintenance"),
        (CollectionError("network_error"), "network_error"),
        (CollectionError("rate_limit"), "rate_limit"),
        (EMPTY, None),
        (b'{"status":"014"}', None),
    ],
)
def test_other_responses_leave_the_backup_unused(
    response: bytes | CollectionError, reason: str | None
) -> None:
    pool = DartKeyPool.from_environment(CONFIGURED_KEYS)
    keys_used: list[str] = []

    def send(endpoint: str, params: dict[str, str], key: str) -> bytes:
        keys_used.append(key)
        if isinstance(response, CollectionError):
            raise response
        return response

    def request() -> bytes:
        payload = pool.request("list.json", {}, send, lambda: None)
        check_provider_error("list.json", payload)
        return payload

    if reason:
        with pytest.raises(CollectionError, match=f"^{reason}$"):
            request()
    else:
        assert request() == response
    assert keys_used == [KEY]


@pytest.mark.parametrize(
    ("endpoint", "response"),
    [
        ("list.json", b'{"status":"010","status":"020"}'),
        ("document.xml", b"<result><status>020</status><status>010</status></result>"),
        ("document.xml", b'<?xml version="1.0"?><DOCUMENT><status>020</status></DOCUMENT>'),
    ],
)
def test_ambiguous_quota_message_cannot_switch_keys(endpoint: str, response: bytes) -> None:
    pool = DartKeyPool.from_environment(CONFIGURED_KEYS)
    used: list[str] = []

    def send(endpoint: str, params: dict[str, str], key: str) -> bytes:
        used.append(key)
        return response

    assert pool.request(endpoint, {}, send, lambda: None) == response
    assert used == [KEY]
    with pytest.raises(CollectionError, match="invalid_response"):
        check_provider_error(endpoint, response)


@pytest.mark.parametrize(
    "member",
    [
        f"<DOCUMENT><!--{SECOND_KEY}--></DOCUMENT>".encode("utf-16"),
        ("<DOCUMENT>" + "&#66;" * 40 + "</DOCUMENT>").encode(),
    ],
)
def test_archive_guard_catches_an_encoded_backup_key(member: bytes) -> None:
    pool = DartKeyPool.from_environment(CONFIGURED_KEYS)
    assert SECOND_KEY.encode() not in member
    with pytest.raises(CollectionError, match="credential_in_output"):
        ensure_no_credential("", {"document.zip": archive({"report.xml": member})}, pool.keys)


def test_concurrent_quota_responses_for_the_same_key_advance_only_once() -> None:
    pool = DartKeyPool.from_environment(CONFIGURED_KEYS)
    both_on_first_key = Barrier(2, timeout=5)
    lock = Lock()
    attempts: dict[str, list[str]] = {"1": [], "2": []}

    def send(endpoint: str, params: dict[str, str], key: str) -> bytes:
        with lock:
            attempts[params["page_no"]].append(key)
        if key == KEY:
            both_on_first_key.wait()
            return QUOTA
        return EMPTY

    def request(page: str) -> bytes:
        return pool.request("list.json", {"page_no": page}, send, lambda: None)

    with ThreadPoolExecutor(max_workers=2) as executor:
        futures = [executor.submit(request, page) for page in attempts]
        assert [future.result(timeout=6) for future in futures] == [EMPTY, EMPTY]
    assert attempts == {"1": [KEY, SECOND_KEY], "2": [KEY, SECOND_KEY]}


def test_exhausted_keys_stop_future_attempts_and_reservations() -> None:
    pool = DartKeyPool.from_environment(CONFIGURED_KEYS)
    attempted_keys: list[str] = []
    reservations = 0

    def send(endpoint: str, params: dict[str, str], key: str) -> bytes:
        attempted_keys.append(key)
        return QUOTA

    def reserve() -> None:
        nonlocal reservations
        reservations += 1

    for page in ("1", "2"):
        with pytest.raises(CollectionError, match="^rate_limit$"):
            pool.request("list.json", {"page_no": page}, send, reserve)
    assert attempted_keys == [KEY, SECOND_KEY, THIRD_KEY]
    assert reservations == len(attempted_keys)


@pytest.mark.parametrize(
    ("limit", "blocked_reason"),
    [("3", "listing_request_budget"), ("4", None), ("4", "credential_in_output")],
)
def test_discovery_counts_failed_attempts_but_saves_only_verified_pages(
    limit: str,
    blocked_reason: str | None,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    for name, key in CONFIGURED_KEYS.items():
        monkeypatch.setenv(name, key)
    calls: list[tuple[str, dict[str, str], str]] = []
    quota = json.dumps({"status": "020", "message": f"synthetic {SECOND_KEY}"}).encode()
    escaped_retired_key = "".join(f"\\u{ord(character):04x}" for character in KEY).encode()
    second_page = (
        SECOND_PAGE.replace("반기보고서".encode(), escaped_retired_key)
        if blocked_reason == "credential_in_output"
        else SECOND_PAGE
    )

    def send(endpoint: str, params: dict[str, str], key: str) -> bytes:
        calls.append((endpoint, params.copy(), key))
        if endpoint == "corpCode.xml":
            return REGISTRY
        if params["page_no"] == "1":
            return FIRST_PAGE
        return quota if key == KEY else second_page

    monkeypatch.setattr(filing_tools, "fetch_bytes", send)
    out = tmp_path / "discovery"
    code = filing_tools.main(
        [
            "discover",
            "--start",
            "2026-03-30",
            "--end",
            "2026-03-31",
            "--max-requests",
            limit,
            "--output",
            str(out),
        ]
    )
    captured = capsys.readouterr()
    result = json.loads(captured.out)
    assert not captured.err and SECOND_KEY not in captured.out
    assert result["attempts"] == len(calls) == int(limit)
    assert [key for _, _, key in calls[:3]] == [KEY, KEY, KEY]
    assert all(SECOND_KEY.encode() not in path.read_bytes() for path in out.rglob("*.json"))
    if limit == "4":
        assert calls[-1] == (calls[-2][0], calls[-2][1], SECOND_KEY)
    window = out / "windows" / "2026-03"
    if blocked_reason:
        assert code == 1 and result["reason"] == blocked_reason
        assert not (out / "manifest.json").exists()
        assert [path.read_bytes() for path in window.glob("*.json")] == [FIRST_PAGE]
    else:
        assert code == 0 and result["status"] == "ok"
        manifest = json.loads((out / "manifest.json").read_bytes())
        window_manifest = json.loads((window / "manifest.json").read_bytes())
        assert manifest["request_count"] == 3
        assert manifest["api_attempt_count"] == 4
        assert window_manifest["request_count"] == 2
        assert [
            (window / entry["file"]).read_bytes() for entry in window_manifest["responses"]
        ] == [FIRST_PAGE, SECOND_PAGE]
