"""Offline CLI acceptance tests using a synthetic filing, with no financial verdicts."""

import hashlib
import json
import zipfile
from pathlib import Path
from typing import Any

import pytest

from dartness import filing_tools

RECEIPT = "20260321000001"
CODE = "ifrs-full_CashAndCashEquivalents"
DOCUMENT = f"""<DOCUMENT><BODY>
<TABLE><TBODY>
<TR><TD>외화자산</TD><TD>TRY</TD><TD>120</TD></TR>
<TR><TD>외화부채</TD><TD>try</TD><TD>100</TD></TR>
<TR><TD>순노출액</TD><TD>TrY</TD><TD>20</TD></TR>
<TR><TD>현금및현금성자산</TD><TE ACODE="{CODE}">85</TE></TR>
<TR><TD>다른 계정</TD><TE ACODE="{CODE}Abstract">99</TE></TR>
</TBODY></TABLE>
<P>표시 통화 예시 (TRY, USD)</P>
<P>COUNTRY TRYING</P>
<P TITLE="TRY">속성만 일치</P>
<P><SCRIPT>TRY</SCRIPT>화면에 없는 내용</P>
<P>{CODE}</P>
</BODY></DOCUMENT>""".encode()
SHA256 = hashlib.sha256(DOCUMENT).hexdigest()


@pytest.fixture(autouse=True)
def _offline(monkeypatch: pytest.MonkeyPatch) -> None:
    def forbidden(endpoint: str, params: dict[str, str], key: str) -> bytes:
        pytest.fail("Unexpected network request")

    for key in ("DART_API_KEY", "DART_API_KEY_2", "DART_API_KEY_3"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setattr(filing_tools, "fetch_bytes", forbidden)


@pytest.fixture
def source(tmp_path: Path) -> list[str]:
    path = tmp_path / "private-filing.zip"
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("attachment.xml", b"<DOCUMENT><P>TRY attachment</P></DOCUMENT>")
        archive.writestr(f"{RECEIPT}.xml", DOCUMENT)
    return ["--archive", str(path), "--receipt", RECEIPT, "--document-sha256", SHA256]


def _run(capsys: pytest.CaptureFixture[str], *args: str) -> dict[str, Any]:
    code = filing_tools.main(list(args))
    output = capsys.readouterr()
    assert not output.err
    result: dict[str, Any] = json.loads(output.out)
    assert code == 0 and result["status"] == "ok", result
    assert result["attempts"] == 0
    return result


def _reject(capsys: pytest.CaptureFixture[str], *args: str) -> None:
    assert filing_tools.main(list(args)) != 0
    output = capsys.readouterr()
    assert not output.err
    result: dict[str, Any] = json.loads(output.out)
    assert result["status"] == "error" and result["attempts"] == 0 and result["reason"]
    assert "match" not in result and "matches" not in result
    for value in ("private-filing", "private-input", RECEIPT, SHA256, "외화자산"):
        assert value not in json.dumps(result, ensure_ascii=False)


def test_catalog_lists_collection_and_offline_commands(capsys: pytest.CaptureFixture[str]) -> None:
    result = _run(capsys, "catalog")
    names = {tool["name"] for tool in result["tools"]}
    assert {"catalog", "list", "discover", "document", "find", "verify"} <= names


def test_try_mentions_keep_their_source_context_without_asset_decisions(
    source: list[str], capsys: pytest.CaptureFixture[str]
) -> None:
    result = _run(capsys, "find", *source, "--term", "TRY", "--limit", "4")
    assert result["truncated"] is False
    matches = result["matches"]
    assert [match["line"] for match in matches] == [3, 4, 5, 9]
    assert len({match["locator"] for match in matches}) == 4
    forbidden = {"eligible", "is_asset", "amount", "amount_krw", "exchange_rate", "decision"}
    assert forbidden.isdisjoint(result)
    for match, words in zip(
        matches,
        [
            ("외화자산", "TRY", "120"),
            ("외화부채", "try", "100"),
            ("순노출액", "TrY", "20"),
            ("표시 통화 예시", "TRY", "USD"),
        ],
        strict=True,
    ):
        assert isinstance(match["locator"], str) and match["locator"]
        assert all(word in match["text"] for word in words)
        assert "<" not in match["text"] and forbidden.isdisjoint(match)


def test_result_limit_and_absent_term_are_distinct(
    source: list[str], capsys: pytest.CaptureFixture[str]
) -> None:
    limited = _run(capsys, "find", *source, "--term", "TRY", "--limit", "2")
    assert limited["truncated"] is True
    assert [match["line"] for match in limited["matches"]] == [3, 4]
    empty = _run(capsys, "find", *source, "--term", "EUR")
    assert empty["matches"] == [] and empty["truncated"] is False


def test_account_code_is_an_exact_case_sensitive_attribute(
    source: list[str], capsys: pytest.CaptureFixture[str]
) -> None:
    query = [*source, "--account-code", CODE]
    (match,) = _run(capsys, "find", *query)["matches"]
    assert match["line"] == 6
    assert "현금및현금성자산" in match["text"] and "85" in match["text"]
    assert _run(capsys, "verify", *query, "--locator", match["locator"])["match"] == match
    assert _run(capsys, "find", *source, "--account-code", CODE.lower())["matches"] == []


def test_verify_rechecks_query_location_and_original_bytes(
    source: list[str], capsys: pytest.CaptureFixture[str]
) -> None:
    query = [*source, "--term", "TRY"]
    match = _run(capsys, "find", *query)["matches"][-1]
    assert match["line"] == 9
    locator = match["locator"]
    assert _run(capsys, "verify", *query, "--locator", locator)["match"] == match
    # Both terms are present in this paragraph. The old search must not verify as USD.
    _reject(capsys, "verify", *source, "--term", "USD", "--locator", locator)
    _reject(capsys, "verify", *query, "--locator", locator + "private-input")
    with zipfile.ZipFile(source[1], "w") as archive:
        archive.writestr(f"{RECEIPT}.xml", DOCUMENT.replace(b"120", b"121"))
    _reject(capsys, "verify", *query, "--locator", locator)
    _reject(capsys, "find", *query)


@pytest.mark.parametrize(
    "params",
    [
        [],
        ["--term", "private-input", "--account-code", CODE],
        ["--term", "private-input", "--limit", "0"],
        ["--term", "private-input", "--limit", "-1"],
        ["--term", "private-input", "--limit", "provider"],
    ],
)
def test_find_requires_one_search_and_a_positive_limit(
    source: list[str], params: list[str], capsys: pytest.CaptureFixture[str]
) -> None:
    _reject(capsys, "find", *source, *params)


def test_find_requires_the_selected_main_document_and_its_hash(
    source: list[str], capsys: pytest.CaptureFixture[str]
) -> None:
    term = ["--term", "private-input"]
    _reject(capsys, "find", *source[:-2], *term)
    _reject(capsys, "find", *source[:-1], "0" * 64, *term)
    with zipfile.ZipFile(source[1], "w") as archive:
        archive.writestr("attachment.xml", DOCUMENT)
    _reject(capsys, "find", *source, *term)
