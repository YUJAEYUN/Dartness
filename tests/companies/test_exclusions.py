"""Synthetic current company.json checks for codes missing from a pinned roster."""

import json
from datetime import UTC, date, datetime, timedelta
from hashlib import sha256
from pathlib import Path

import pytest

from dartness.companies.exclusions import collect_exclusions, load_exclusions
from dartness.disclosures.responses import CollectionError, DartQuotaExceeded

START = datetime(2026, 12, 20, 15, 1, tzinfo=UTC)
DAY = date(2026, 12, 21)  # One day ahead of UTC in Seoul.
CODES = ("00000001", "00000002", "00000003", "00000004")


def _profile(code: str, market: str) -> bytes:
    return json.dumps(
        {"status": "000", "corp_code": code, "corp_cls": market, "ceo_nm": "raw only"}
    ).encode()


def _collect(folder: Path) -> str:
    calls = []

    def fetch(endpoint: str, parameters: dict[str, str]) -> bytes:
        calls.append((endpoint, parameters))
        code = parameters["corp_code"]
        return _profile(code, "EYKN"[CODES.index(code)])

    times = (START + timedelta(seconds=i) for i in range(1, 9))
    result = collect_exclusions(folder, CODES, START, fetch=fetch, clock=times.__next__)
    assert calls == [("company.json", {"corp_code": code}) for code in CODES]
    assert result.verified_exclusions == CODES[:1]
    assert result.recheck_codes == CODES[1:]
    assert result.observed_from == START + timedelta(seconds=1)
    assert result.observed_until == START + timedelta(seconds=8)
    return result.manifest_sha256


def test_only_explicit_other_companies_are_excluded_after_offline_replay(tmp_path: Path) -> None:
    folder = tmp_path / "profiles"
    pin = _collect(folder)
    manifest = (folder / "exclusions.json").read_bytes()
    assert pin == sha256(manifest).hexdigest()
    assert b"raw only" not in manifest
    assert (folder / "00000001.json").read_bytes() == _profile(CODES[0], "E")
    replay = load_exclusions(folder, CODES, DAY, manifest_sha256=pin)
    assert replay.verified_exclusions == CODES[:1]
    assert replay.recheck_codes == CODES[1:]
    assert replay.manifest_sha256 == pin
    assert "raw only" not in repr(replay)


@pytest.mark.parametrize("codes", [(), CODES + CODES[:1], ("0000001",), ("１２３４５６７８",)])
def test_invalid_requests_never_fetch(tmp_path: Path, codes: tuple[str, ...]) -> None:
    with pytest.raises(ValueError):
        collect_exclusions(
            tmp_path / "bad", codes, START, fetch=lambda *_: pytest.fail(), clock=lambda: START
        )


@pytest.mark.parametrize(
    "bad",
    [
        b'{"status":"000","corp_cls":"E"}',
        _profile(CODES[1], "E"),
        _profile(CODES[0], "X"),
        _profile(CODES[0], " E"),
        b'{"status":"000","corp_code":"00000001","corp_cls":"Y","corp_cls":"E"}',
        b'{"status":"013","corp_code":"00000001","corp_cls":"E"}',
        b"invalid",
    ],
)
def test_uncertain_profile_aborts_without_partial_evidence(tmp_path: Path, bad: bytes) -> None:
    folder = tmp_path / "bad"
    calls = []

    def fetch(endpoint: str, params: dict[str, str]) -> bytes:
        calls.append(params["corp_code"])
        return bad

    with pytest.raises(CollectionError):
        collect_exclusions(folder, CODES, START, fetch=fetch, clock=lambda: START)
    assert calls == [CODES[0]]
    assert not folder.exists()


def test_provider_stop_and_rollover_never_publish_a_partial_bundle(tmp_path: Path) -> None:
    folder = tmp_path / "bad"
    with pytest.raises(DartQuotaExceeded):
        collect_exclusions(
            folder, CODES, START, fetch=lambda *_: b'{"status":"020"}', clock=lambda: START
        )
    assert not folder.exists()
    calls = []

    def fetch(endpoint: str, params: dict[str, str]) -> bytes:
        calls.append(params["corp_code"])
        return _profile(params["corp_code"], "E")

    for changed in (START + timedelta(days=1), START - timedelta(seconds=1)):
        times = iter((START, START, changed))
        calls.clear()
        with pytest.raises(CollectionError):
            collect_exclusions(folder, CODES, START, fetch=fetch, clock=times.__next__)
        assert calls == [CODES[0]]
        assert not folder.exists()


@pytest.mark.parametrize("fault", ["pin", "scope", "day", "body", "outside", "extra"])
def test_bundle_is_bound_to_its_inputs_and_raw_profiles(tmp_path: Path, fault: str) -> None:
    folder = tmp_path / "profiles"
    pin = _collect(folder)
    body = folder / "00000001.json"
    if fault == "body":
        body.write_bytes(body.read_bytes() + b" ")
    elif fault == "outside":
        body.rename(tmp_path / "external")
        body.symlink_to(tmp_path / "external")
    elif fault == "extra":
        (folder / "00000005.json").write_bytes(_profile("00000005", "E"))
    pin = "0" * 64 if fault == "pin" else pin
    codes = CODES[:1] if fault == "scope" else CODES
    day = START.date() if fault == "day" else DAY
    with pytest.raises(ValueError):
        load_exclusions(folder, codes, day, manifest_sha256=pin)


@pytest.mark.parametrize("fault", ["endpoint", "parameter", "clock", "code", "response"])
def test_replay_revalidates_even_a_consistently_rehashed_bundle(tmp_path: Path, fault: str) -> None:
    folder = tmp_path / "profiles"
    _collect(folder)
    path = folder / "exclusions.json"
    record = json.loads(path.read_bytes())
    first = record["requests"][0]
    if fault == "endpoint":
        first["endpoint"] = "list.json"
    elif fault == "parameter":
        first["parameters"]["corp_code"] = CODES[1]
    elif fault == "clock":
        first["observed_at"] = START.isoformat()  # predates this request
    else:
        payload = _profile(CODES[1], "E") if fault == "code" else _profile(CODES[0], "Y")
        (folder / "00000001.json").write_bytes(payload)
        first["sha256"] = sha256(payload).hexdigest()
    manifest = json.dumps(record).encode()
    path.write_bytes(manifest)
    pin = sha256(manifest).hexdigest()
    if fault == "response":
        replay = load_exclusions(folder, CODES, DAY, manifest_sha256=pin)
        assert replay.verified_exclusions == ()
        assert replay.recheck_codes == CODES
    else:
        with pytest.raises(ValueError):
            load_exclusions(folder, CODES, DAY, manifest_sha256=pin)
