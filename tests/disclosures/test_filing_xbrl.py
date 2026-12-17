"""Offline filing_tools acceptance cases using synthetic DART XBRL archives."""

import json
from hashlib import sha256
from pathlib import Path

import pytest

from dartness import filing_tools
from tests.disclosures.test_dart_collect import archive
from tests.disclosures.test_xbrl_facts import (
    CASH,
    CORP_CODE,
    ENDING,
    MEMBER,
    PERIOD_END,
    fact,
    instance,
)


@pytest.fixture(autouse=True)
def _offline(monkeypatch: pytest.MonkeyPatch) -> None:
    def forbidden(endpoint: str, params: dict[str, str], key: str) -> bytes:
        pytest.fail("Unexpected network request")

    for key in ("DART_API_KEY", "DART_API_KEY_2", "DART_API_KEY_3"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setattr(filing_tools, "fetch_bytes", forbidden)


def _query(path: Path, raw: bytes, *, basis: str = "standalone", concept: str = CASH) -> list[str]:
    payload = archive({MEMBER: raw})
    path.write_bytes(payload)
    return [
        "xbrl",
        "--archive",
        str(path),
        "--archive-sha256",
        sha256(payload).hexdigest(),
        "--corp-code",
        CORP_CODE,
        "--period-end",
        PERIOD_END.isoformat(),
        "--basis",
        basis,
        "--concept",
        concept,
    ]


def _reject(capsys: pytest.CaptureFixture[str], args: list[str]) -> None:
    assert filing_tools.main(args) == 1
    output = capsys.readouterr()
    assert not output.err
    result = json.loads(output.out)
    assert set(result) == {"status", "tool", "reason", "attempts"}
    assert result["status"] == "error" and result["attempts"] == 0 and result["reason"]
    for value in ("private", CORP_CODE, MEMBER, CASH, args[4]):
        assert value not in output.out


def test_catalog_describes_xbrl_as_a_local_tool(capsys: pytest.CaptureFixture[str]) -> None:
    assert filing_tools.main(["catalog"]) == 0
    result = json.loads(capsys.readouterr().out)
    (tool,) = [item for item in result["tools"] if item["name"] == "xbrl"]
    assert tool["access"] == "offline" and tool["limitations"]
    assert "facts" in tool["outputs"]
    for name in (
        "archive",
        "archive-sha256",
        "corp-code",
        "period-start",
        "period-end",
        "basis",
        "concept",
    ):
        assert f"--{name} " in " ".join(tool["inputs"])


def test_xbrl_preserves_evidence_without_a_receipt_or_decision(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    raw = instance(
        fact("9007199254740993", decimals="-3")
        + fact("7", context="group")
        + fact("-1.20", name="dart:CashAndCashEquivalentsAtEndOfPeriodCf", unit="usd", decimals="2")
    )
    path = tmp_path / "private.zip"
    args = _query(path, raw) + ["--concept", ENDING]
    assert filing_tools.main(args) == 0
    output = capsys.readouterr()
    assert not output.err
    common = {"member": MEMBER, "context_id": "own", "instance_sha256": sha256(raw).hexdigest()}
    assert json.loads(output.out) == {
        "status": "ok",
        "tool": "xbrl",
        "attempts": 0,
        "archive_sha256": sha256(path.read_bytes()).hexdigest(),
        "corp_code": CORP_CODE,
        "period_start": None,
        "period_end": "2026-09-30",
        "basis": "standalone",
        "concepts": [CASH, ENDING],
        "facts": [
            {
                **common,
                "concept": CASH,
                "amount": "9007199254740993",
                "currency": "KRW",
                "decimals": "-3",
            },
            {**common, "concept": ENDING, "amount": "-1.20", "currency": "USD", "decimals": "2"},
        ],
    }
    assert list(tmp_path.iterdir()) == [path]


def test_duration_requires_the_exact_start_and_basis(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    raw = instance(
        fact("15", name="ifrs-full:Revenue") + fact("24", name="ifrs-full:Revenue", context="group")
    ).replace(
        b"<xbrli:instant>2026-09-30</xbrli:instant>",
        b"<xbrli:startDate>2026-01-01</xbrli:startDate><xbrli:endDate>2026-09-30</xbrli:endDate>",
    )
    args = _query(tmp_path / "private.zip", raw, basis="consolidated", concept="ifrs-full_Revenue")
    for extra in ([], ["--period-start", "2026-07-01"]):
        assert filing_tools.main(args + extra) == 0
        assert json.loads(capsys.readouterr().out)["facts"] == []
    assert filing_tools.main([*args, "--period-start", "2026-01-01"]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["basis"] == "consolidated" and result["period_start"] == "2026-01-01"
    (row,) = result["facts"]
    assert row["amount"] == "24" and row["context_id"] == "group"


def test_xbrl_requires_a_complete_query_and_the_original_zip(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = tmp_path / "private.zip"
    args = _query(path, instance(fact("1")))
    _reject(capsys, args[:-2])
    _reject(capsys, [*args[:3], *args[5:]])
    for flag, invalid in (
        ("--basis", "private"),
        ("--period-end", "20260930"),
        ("--period-end", "2026-09-31"),
        ("--period-start", "2026-10-01"),
        ("--concept", "private_Assets"),
    ):
        modified = args.copy()
        if flag in modified:
            modified[modified.index(flag) + 1] = invalid
        else:
            modified.extend((flag, invalid))
        _reject(capsys, modified)
    link = tmp_path / "link.zip"
    link.symlink_to(path)
    _reject(capsys, [*args[:2], str(link), *args[3:]])
    path.write_bytes(archive({MEMBER: instance(fact("2"))}))
    _reject(capsys, args)


def test_xbrl_rejects_partial_results_and_secret_output(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "private.zip"
    _reject(capsys, _query(path, instance(fact("1") + fact("private"))))
    _reject(capsys, _query(path, instance(fact("1") * 51)))
    monkeypatch.setenv("DART_API_KEY_3", "privateKey")
    _reject(capsys, _query(path, instance(fact("1")).replace(b"own", b"privateKey")))
