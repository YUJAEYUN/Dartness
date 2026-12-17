"""Offline CLI acceptance tests using a synthetic filing, with no financial verdicts."""

import hashlib
import json
import zipfile
from pathlib import Path
from typing import TypedDict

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


class _Snippet(TypedDict):
    line: int
    text: str
    text_truncated: bool


class _Match(_Snippet):
    locator: str
    section: list[_Snippet]
    headers: list[_Snippet]
    before_table: list[_Snippet]
    cell: int
    cell_line: int


class _Result(TypedDict):
    tools: list[dict[str, object]]
    status: str
    attempts: int
    matches: list[_Match]
    match: _Match
    truncated: bool
    next_offset: int | None
    unsearched: dict[str, object]


def _run(capsys: pytest.CaptureFixture[str], *args: str) -> _Result:
    code = filing_tools.main(list(args))
    output = capsys.readouterr()
    assert not output.err
    result: _Result = json.loads(output.out)
    assert code == 0 and result["status"] == "ok", result
    assert result["attempts"] == 0
    return result


def _reject(capsys: pytest.CaptureFixture[str], *args: str) -> None:
    assert filing_tools.main(list(args)) != 0
    output = capsys.readouterr()
    assert not output.err
    result = json.loads(output.out)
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


def _save_xml(source: list[str], xml: str) -> None:
    payload = xml.encode()
    with zipfile.ZipFile(source[1], "w") as archive:
        archive.writestr(f"{RECEIPT}.xml", payload)
    source[-1] = hashlib.sha256(payload).hexdigest()


def test_table_caption_and_header_preserve_local_evidence(
    source: list[str], capsys: pytest.CaptureFixture[str]
) -> None:
    # The first table models the structure that blocked receipt 20261113001048.
    _save_xml(
        source,
        """<DOCUMENT><BODY>
<TABLE><TR><TD><IMAGE><IMG-CAPTION ATOC="N">확인서</IMG-CAPTION>
<IMG>TRY.png</IMG></IMAGE></TD></TR></TABLE>
<SECTION-1><TITLE>별도 재무제표 주석</TITLE>
<P>금융자산 (단위: 천원)</P>
<TABLE><THEAD><TR><TH>구분</TH><TH>TRY</TH></TR></THEAD>
<TBODY><TR><TD>현금및현금성자산</TD><TD>48</TD></TR></TBODY></TABLE>
</SECTION-1><SECTION-1><TITLE>연결 주석</TITLE><P>TRY</P></SECTION-1>
</BODY></DOCUMENT>""",
    )
    first, second = _run(capsys, "find", *source, "--term", "TRY")["matches"]
    assert (first["line"], first["cell"], first["cell_line"]) == (6, 2, 6)
    assert [item["text"] for item in second["section"]] == ["연결 주석"]
    (row,) = _run(capsys, "find", *source, "--term", "현금및현금성자산")["matches"]
    assert row["text"] == "현금및현금성자산 | 48"
    assert [item["text"] for item in row["section"]] == ["별도 재무제표 주석"]
    assert [item["text"] for item in row["headers"]] == ["구분 | TRY"]
    assert row["before_table"][-1]["text"] == "금융자산 (단위: 천원)"


def test_paging_rechecks_the_right_block_even_on_the_same_line(
    source: list[str], capsys: pytest.CaptureFixture[str]
) -> None:
    _save_xml(source, "<DOCUMENT><BODY><P>TRY</P><P>TRY</P></BODY></DOCUMENT>")
    query = [*source, "--term", "TRY"]
    first = _run(capsys, "find", *query, "--limit", "1")
    assert first["truncated"] and first["next_offset"] == 1
    last = _run(capsys, "find", *query, "--limit", "1", "--offset", "1")
    assert not last["truncated"] and last["next_offset"] is None
    match = last["matches"][0]
    assert first["matches"][0]["locator"] != match["locator"]
    assert _run(capsys, "verify", *query, "--locator", match["locator"])["match"] == match


@pytest.mark.parametrize("tail", ["", "</BODY></DOCUMENT><DOCUMENT/>", "<P>oops</BODY></DOCUMENT>"])
def test_first_hit_is_not_accepted_from_an_incomplete_or_invalid_document(
    source: list[str], capsys: pytest.CaptureFixture[str], tail: str
) -> None:
    _save_xml(source, "<DOCUMENT><BODY><P>TRY</P>" + tail)
    _reject(capsys, "find", *source, "--term", "TRY", "--limit", "1")


def test_rejects_truncated_and_unsafe_archives_and_never_prints_secrets(
    source: list[str], capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DART_API_KEY_2", "private-input")
    _save_xml(source, "<DOCUMENT><BODY><P>TRY private-input</P></BODY></DOCUMENT>")
    _reject(capsys, "find", *source, "--term", "TRY")
    _save_xml(source, "<!DOCTYPE document><DOCUMENT><BODY><P>TRY</P></BODY></DOCUMENT>")
    _reject(capsys, "find", *source, "--term", "TRY")
    Path(source[1]).write_bytes(b"private-input")
    _reject(capsys, "find", *source, "--term", "TRY")


def test_saved_document_outputs_feed_find_then_verify_after_key_removal(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    from tests.disclosures.test_dart_collect import KEY, archive

    calls: list[str] = []

    def fetch(endpoint: str, params: dict[str, str], key: str) -> bytes:
        calls.append(endpoint)
        assert params == {"rcept_no": RECEIPT} and key == KEY
        return archive({f"{RECEIPT}.xml": DOCUMENT})

    monkeypatch.setenv("DART_API_KEY", KEY)
    monkeypatch.setattr(filing_tools, "fetch_bytes", fetch)
    output = tmp_path / "saved"
    assert filing_tools.main(["document", "--receipt", RECEIPT, "--output", str(output)]) == 0
    saved = json.loads(capsys.readouterr().out)
    monkeypatch.delenv("DART_API_KEY")
    query = [
        "--archive",
        saved["archive_path"],
        "--receipt",
        saved["receipt"],
        "--document-sha256",
        saved["document_sha256"],
        "--term",
        "TRY",
    ]
    row = _run(capsys, "find", *query)["matches"][0]
    assert "외화자산" in row["text"]
    assert _run(capsys, "verify", *query, "--locator", row["locator"])["match"] == row
    assert calls == ["document.xml"]


def test_image_contents_do_not_create_or_hide_currency_tokens(
    source: list[str], capsys: pytest.CaptureFixture[str]
) -> None:
    _save_xml(
        source,
        """<DOCUMENT><BODY>
<P>T<IMAGE><IMG>image.png</IMG></IMAGE>RY</P>
<P>TRY<IMAGE><IMG>logo.jpg</IMG></IMAGE>5,000</P>
<P>T<SCRIPT>hidden</SCRIPT>RY</P>
</BODY></DOCUMENT>""",
    )
    (hit,) = _run(capsys, "find", *source, "--term", "TRY")["matches"]
    assert hit["line"] == 3 and hit["text_truncated"] is True
    assert hit["text"] == "TRY … 5,000"


def test_refuses_a_redirected_source_even_when_the_hash_is_valid(
    source: list[str], tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    link = tmp_path / "redirect.zip"
    link.symlink_to(source[1])
    source[1] = str(link)
    _reject(capsys, "find", *source, "--term", "TRY")


@pytest.mark.parametrize(
    "label",
    [
        '<SPAN USERMARK="B"><ESG 평가 서비스></SPAN>',
        "<DAISHIN SINGAPORE PTE. LTD.(싱가포르 현지법인)>",
        "설명<CDP 활용 가능 분야 예시>",
        "<NICE신용평가 신용등급체계>- 개별 신용등급별 정의",
    ],
)
def test_unescaped_paragraph_labels_are_accounted_for_without_losing_table_evidence(
    source: list[str], capsys: pytest.CaptureFixture[str], label: str
) -> None:
    _save_xml(
        source,
        f"""<DOCUMENT><BODY>
<P>{label}</P>
<TABLE><TR><TD>TRY</TD><TD>100</TD></TR></TABLE>
</BODY></DOCUMENT>""",
    )
    query = [*source, "--term", "TRY"]
    found = _run(capsys, "find", *query)
    (row,) = found["matches"]
    assert row["line"] == 3 and row["text"] == "TRY | 100"
    assert found["unsearched"] == {"count": 1, "first_lines": [2]}
    checked = _run(capsys, "verify", *query, "--locator", row["locator"])
    assert checked["match"] == row and checked["unsearched"] == found["unsearched"]
    absent = _run(capsys, "find", *source, "--term", "EUR")
    assert not absent["matches"] and absent["unsearched"] == found["unsearched"]


@pytest.mark.parametrize(
    "markup",
    [
        "<TABLE 오류>",
        "<SCRIPT 숨김>",
        "<TR 머리글>",
        "<ARTICLE 본문>",
        "<PGBRK 오류>",
        "<CORRECTION 정정>",
        "<COVER 표지>",
        "<A 링크>",
        "<SECTION 본문>",
        "<TEMPLATE><SPAN><X 시범></SPAN></TEMPLATE>",
        "<SPAN>",
        "<X A='1'>",
    ],
)
def test_an_unclosed_element_still_rejects_the_document(
    source: list[str], capsys: pytest.CaptureFixture[str], markup: str
) -> None:
    _save_xml(source, f"<DOCUMENT><BODY><P>TRY{markup}</P></BODY></DOCUMENT>")
    _reject(capsys, "find", *source, "--term", "TRY")


def test_two_periods_in_a_single_row_keep_both_values_and_first_matching_cell(
    source: list[str], capsys: pytest.CaptureFixture[str]
) -> None:
    _save_xml(
        source,
        f"""<DOCUMENT><BODY><TABLE><TR>
<TD>현금및현금성자산</TD>
<TE ACODE="{CODE}">700</TE>
<TE ACODE="{CODE}">600</TE>
</TR></TABLE></BODY></DOCUMENT>""",
    )
    (row,) = _run(capsys, "find", *source, "--account-code", CODE)["matches"]
    assert (row["line"], row["cell"], row["cell_line"]) == (1, 2, 3)
    assert row["text"] == "현금및현금성자산 | 700 | 600"


@pytest.mark.parametrize("label", ["<PUBG: 배틀그라운드>", "<SPAN><PUBG: 배틀그라운드></SPAN>"])
def test_colon_label_is_skipped_without_joining_words_or_losing_later_evidence(
    source: list[str], capsys: pytest.CaptureFixture[str], label: str
) -> None:
    # Synthetic paragraph based on line 409 of receipt 20261116001814.
    _save_xml(
        source,
        "<DOCUMENT><BODY>" + "\n" * 408 + f"<P>R{label}SU</P>\n"
        "<TABLE><TR><TD>RSU</TD><TD>주식보상</TD></TR></TABLE></BODY></DOCUMENT>",
    )
    query = [*source, "--term", "RSU"]
    found = _run(capsys, "find", *query)
    (row,) = found["matches"]
    assert (row["line"], row["text"]) == (410, "RSU | 주식보상")
    assert found["unsearched"] == {"count": 1, "first_lines": [409]}
    checked = _run(capsys, "verify", *query, "--locator", row["locator"])
    assert checked["match"] == row and checked["unsearched"] == found["unsearched"]
    missing = _run(capsys, "find", *source, "--term", "배틀그라운드")
    assert not missing["matches"] and missing["unsearched"] == found["unsearched"]


@pytest.mark.parametrize(
    "tail",
    [
        "<P><TABLE: 잘못된표></P>",
        "<P><SCRIPT: 숨김></P>",
        "<P><TEMPLATE><SPAN><PUBG: 배틀그라운드></SPAN></TEMPLATE></P>",
        "<P><PUBG: 이름='배틀그라운드'></P>",
        '<P TITLE="<PUBG: 배틀그라운드>">설명</P>',
        "<TABLE><TR><TD><PUBG: 배틀그라운드></TD></TR></TABLE>",
        "<P><PUBG: 배틀그라운드></P><TABLE>",
    ],
)
def test_colon_label_exception_does_not_mask_invalid_markup(
    source: list[str], capsys: pytest.CaptureFixture[str], tail: str
) -> None:
    _save_xml(source, f"<DOCUMENT><BODY><P>RSU</P>{tail}</BODY></DOCUMENT>")
    _reject(capsys, "find", *source, "--term", "RSU", "--limit", "1")


@pytest.mark.parametrize(("label", "term"), [("부 여", "부여"), ("미지급금", "미 지 급 금")])
def test_hangul_cell_spacing_preserves_display_text_location_and_query(
    source: list[str], capsys: pytest.CaptureFixture[str], label: str, term: str
) -> None:
    # The first synthetic row models the separate cells in receipt 20261112000294.
    _save_xml(
        source,
        f"""<DOCUMENT><BODY><TABLE>
<TR>
<TD>{label}</TD><TD>993,000</TD>
</TR></TABLE></BODY></DOCUMENT>""",
    )
    query = [*source, "--term", term]
    (row,) = _run(capsys, "find", *query)["matches"]
    assert row["text"] == f"{label} | 993,000"
    assert (row["line"], row["cell"], row["cell_line"]) == (2, 1, 3)
    assert _run(capsys, "verify", *query, "--locator", row["locator"])["match"] == row
    _reject(capsys, "verify", *source, "--term", label, "--locator", row["locator"])


def test_spacing_is_ignored_only_for_a_whole_hangul_cell(
    source: list[str], capsys: pytest.CaptureFixture[str]
) -> None:
    _save_xml(
        source,
        """<DOCUMENT><BODY>
<P>부 여</P>
<TABLE>
<TR><TD>부 여일</TD><TD>신규 부 여</TD></TR>
<TR><TD>부</TD><TD>여</TD></TR>
<TR><TD>부<IMAGE><IMG>logo.jpg</IMG></IMAGE>여</TD></TR>
<TR><TD>R SU</TD><TD>99 3000</TD></TR>
</TABLE>
<P>신규 부여 내역</P>
</BODY></DOCUMENT>""",
    )
    (exact,) = _run(capsys, "find", *source, "--term", "부여")["matches"]
    assert exact["text"] == "신규 부여 내역"
    for term in ("RSU", "993000"):
        assert not _run(capsys, "find", *source, "--term", term)["matches"]


def test_escaped_attribute_text_does_not_hide_a_valid_document(
    source: list[str], capsys: pytest.CaptureFixture[str]
) -> None:
    _save_xml(
        source,
        '<DOCUMENT><BODY><P TITLE="&lt;ABC: 설명&gt;">본문</P></BODY></DOCUMENT>',
    )
    (match,) = _run(capsys, "find", *source, "--term", "본문")["matches"]
    assert match["text"] == "본문"
    assert not _run(capsys, "find", *source, "--term", "설명")["matches"]


def test_literal_cell_keeps_priority_and_fallback_is_visible_across_pages(
    source: list[str], capsys: pytest.CaptureFixture[str]
) -> None:
    _save_xml(
        source,
        """<DOCUMENT><BODY><TABLE>
<TR><TD>부 여</TD><TD>부여</TD></TR>
<TR><TD>당기</TD><TD>부　여</TD><TD>250</TD></TR>
</TABLE></BODY></DOCUMENT>""",
    )
    query = [*source, "--term", "부여"]
    page = _run(capsys, "find", *query, "--limit", "1")
    (literal,) = page["matches"]
    assert literal["cell"] == 2 and "spacing_ignored" not in literal
    assert page["next_offset"] == 1
    (spaced,) = _run(capsys, "find", *query, "--offset", "1")["matches"]
    assert spaced["cell"] == 2 and spaced.get("spacing_ignored") is True
    assert spaced["text"] == "당기 | 부 여 | 250"
    assert _run(capsys, "verify", *query, "--locator", spaced["locator"])["match"] == spaced


def test_other_colon_titles_allow_padding_and_still_reject_invalid_suffixes(
    source: list[str], capsys: pytest.CaptureFixture[str]
) -> None:
    paragraph = "<DOCUMENT><BODY><P><ABC:   사업 개요></P><P>본문</P></BODY></DOCUMENT>"
    _save_xml(source, paragraph)
    result = _run(capsys, "find", *source, "--term", "본문")
    assert result["unsearched"] == {"count": 1, "first_lines": [1]}
    _save_xml(source, paragraph.replace("사업 개요", " " * 12_000 + "단어!"))
    _reject(capsys, "find", *source, "--term", "본문")


@pytest.mark.parametrize(
    "paragraph",
    ["<P>R<PUBG: 배틀그라운드/>SU</P>", "<P><SCRIPT: 숨김>RSU</SCRIPT:></P>"],
)
def test_unrecognized_trailing_colon_cannot_expose_or_join_text(
    source: list[str], capsys: pytest.CaptureFixture[str], paragraph: str
) -> None:
    _save_xml(source, f"<DOCUMENT><BODY>{paragraph}</BODY></DOCUMENT>")
    _reject(capsys, "find", *source, "--term", "RSU")
