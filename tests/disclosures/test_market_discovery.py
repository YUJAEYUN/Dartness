"""Exercise the public discovery and source handoff against synthetic OpenDART replies."""

import hashlib
import json
from datetime import datetime
from pathlib import Path
from typing import TypedDict, cast

import pytest

from dartness import filing_tools
from tests.companies.test_listed_universe import archive as registry_archive
from tests.disclosures.test_dart_collect import KEY, archive

BLANK_STOCK = "00000001"
LISTED = "00000002"
NO_FILING = "00000003"
OTHER_REPORT = "00000004"
UNMATCHED = "00009999"
REGISTRY = registry_archive(
    [
        (BLANK_STOCK, "", "20260301"),
        (LISTED, "100002", "20260301"),
        (NO_FILING, "", "20260301"),
        (OTHER_REPORT, "", "20260301"),
    ]
)
EMPTY = b'{"status":"013","message":"No data"}'
MARCH = ("20260330", "20260331")
APRIL = ("20260401", "20260402")
ANNUAL_RECEIPT = "20260331000001"
INTERIM_RECEIPT = "20260331000101"
QUARTERLY_RECEIPT = "20260401000001"
DOCUMENT = b"<DOCUMENT><TITLE>Synthetic annual report</TITLE></DOCUMENT>"


def _row(code: str, day: str, sequence: int, title: str) -> dict[str, str]:
    return {
        "corp_code": code,
        "corp_cls": "Y" if code == LISTED else "E",
        "corp_name": f"합성법인 {code}",
        "stock_code": "100002" if code == LISTED else "",
        "report_nm": title,
        "rcept_dt": day,
        "rcept_no": f"{day}{sequence:06d}",
    }


def _page(number: int, total: int, rows: list[dict[str, str]]) -> bytes:
    return json.dumps(
        {
            "status": "000",
            "page_no": number,
            "page_count": 100,
            "total_page": (total + 99) // 100,
            "total_count": total,
            "list": rows,
        },
        ensure_ascii=False,
    ).encode()


FIRST_PAGE = _page(
    1,
    101,
    [
        _row(BLANK_STOCK, "20260331", 1, "사업보고서 (2025.12)"),
        _row(OTHER_REPORT, "20260331", 2, "감사보고서 (2025.12)"),
        _row(UNMATCHED, "20260331", 3, "사업보고서 (2025.12)"),
        *[_row(BLANK_STOCK, "20260331", n, "기타공시") for n in range(4, 101)],
    ],
)
SECOND_PAGE = _page(2, 101, [_row(LISTED, "20260331", 101, "반기보고서 (2026.02)")])
APRIL_PAGE = _page(1, 1, [_row(BLANK_STOCK, "20260401", 1, "[기재정정]분기보고서 (2026.02)")])


def _discover(output: Path, *, limit: str = "4", end: str = "2026-04-02") -> list[str]:
    return [
        "discover",
        "--start",
        "2026-03-30",
        "--end",
        end,
        "--max-requests",
        limit,
        "--output",
        str(output),
    ]


class DiscoveryManifest(TypedDict):
    mode: str
    complete: bool
    request_count: int
    started_at: str
    collected_at: str
    registry: dict[str, str]
    counts: dict[str, int]
    unmatched_company_codes: list[str]
    candidate_filings: list[dict[str, str]]
    windows: list[object]


class WindowManifest(TypedDict):
    responses: list[dict[str, str]]


def _discovery_manifest(path: Path) -> DiscoveryManifest:
    return cast(DiscoveryManifest, json.loads(path.read_bytes()))


def _saved_pages(path: Path) -> list[dict[str, str]]:
    return cast(WindowManifest, json.loads(path.read_bytes()))["responses"]


class Source:
    def __init__(self, pages: dict[tuple[str, str, str], bytes]) -> None:
        self.pages = pages
        self.registry = REGISTRY
        self.calls: list[tuple[str, dict[str, str]]] = []

    def fetch(self, endpoint: str, params: dict[str, str], key: str) -> bytes:
        assert key == KEY
        self.calls.append((endpoint, params.copy()))
        if endpoint == "corpCode.xml":
            assert params == {}
            assert len(self.calls) == 1
            return self.registry
        if endpoint == "document.xml":
            assert params == {"rcept_no": ANNUAL_RECEIPT}
            return archive({ANNUAL_RECEIPT + ".xml": DOCUMENT})
        assert endpoint == "list.json"
        assert params == {
            "bgn_de": params["bgn_de"],
            "end_de": params["end_de"],
            "page_no": params["page_no"],
            "page_count": "100",
            "sort": "date",
            "sort_mth": "asc",
            "last_reprt_at": "N",
        }
        return self.pages[params["bgn_de"], params["end_de"], params["page_no"]]


@pytest.fixture(autouse=True)
def _offline(monkeypatch: pytest.MonkeyPatch) -> None:
    def forbidden(endpoint: str, params: dict[str, str], key: str) -> bytes:
        pytest.fail("Unexpected network request")

    monkeypatch.setenv("DART_API_KEY", KEY)
    monkeypatch.setattr(filing_tools, "fetch_bytes", forbidden)


@pytest.fixture
def provider(monkeypatch: pytest.MonkeyPatch) -> Source:
    source = Source(
        {
            (*MARCH, "1"): FIRST_PAGE,
            (*MARCH, "2"): SECOND_PAGE,
            (*APRIL, "1"): APRIL_PAGE,
        }
    )
    monkeypatch.setattr(filing_tools, "fetch_bytes", source.fetch)
    return source


def test_discovery_uses_all_verified_pages_and_includes_blank_stock(
    provider: Source, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    out = tmp_path / "discovery"
    assert filing_tools.main(_discover(out)) == 0
    summary = json.loads(capsys.readouterr().out)
    assert summary["status"] == "ok" and summary["attempts"] == 4
    assert [endpoint for endpoint, _ in provider.calls] == [
        "corpCode.xml",
        "list.json",
        "list.json",
        "list.json",
    ]
    manifest = _discovery_manifest(out / "manifest.json")
    assert manifest["mode"] == "market_discovery" and manifest["complete"] is True
    assert manifest["request_count"] == 4 and len(manifest["windows"]) == 2
    registry = manifest["registry"]
    assert (out / registry["file"]).read_bytes() == REGISTRY
    assert registry["sha256"] == hashlib.sha256(REGISTRY).hexdigest()
    assert (
        datetime.fromisoformat(manifest["started_at"])
        <= datetime.fromisoformat(registry["observed_at"])
        <= datetime.fromisoformat(manifest["collected_at"])
    )
    assert manifest["counts"] == {
        "filing_count": 102,
        "registered_company_count": 4,
        "registered_filing_company_count": 3,
        "registered_no_filing_count": 1,
        "unmatched_company_count": 1,
        "candidate_company_count": 2,
        "candidate_filing_count": 3,
    }
    assert manifest["unmatched_company_codes"] == [UNMATCHED]
    candidates = {item["receipt"]: item for item in manifest["candidate_filings"]}
    assert set(candidates) == {ANNUAL_RECEIPT, INTERIM_RECEIPT, QUARTERLY_RECEIPT}
    assert candidates[ANNUAL_RECEIPT] == {
        "corp_code": BLANK_STOCK,
        "corp_name": f"합성법인 {BLANK_STOCK}",
        "title": "사업보고서 (2025.12)",
        "filed_on": "2026-03-31",
        "receipt": ANNUAL_RECEIPT,
        "source_url": f"https://dart.fss.or.kr/dsaf001/main.do?rcpNo={ANNUAL_RECEIPT}",
        "list_manifest": "windows/2026-03/manifest.json",
    }
    assert candidates[INTERIM_RECEIPT]["corp_code"] == LISTED
    assert candidates[QUARTERLY_RECEIPT]["title"] == "[기재정정]분기보고서 (2026.02)"
    assert candidates[QUARTERLY_RECEIPT]["list_manifest"] == "windows/2026-04/manifest.json"
    for month, responses in (("2026-03", [FIRST_PAGE, SECOND_PAGE]), ("2026-04", [APRIL_PAGE])):
        window = out / "windows" / month
        records = _saved_pages(window / "manifest.json")
        assert len(records) == len(responses)
        for record, original in zip(records, responses, strict=True):
            assert (window / record["file"]).read_bytes() == original
            assert record["response_sha256"] == hashlib.sha256(original).hexdigest()


def test_discovery_budget_counts_registry_and_does_not_publish_partial_completion(
    provider: Source, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    short = tmp_path / "preflight-unsupported"
    assert filing_tools.main(_discover(short, limit="2")) == 1
    summary = json.loads(capsys.readouterr().out)
    assert summary["status"] == "error" and summary["reason"] == "listing_request_budget"
    assert summary["attempts"] == 0 and not provider.calls
    assert not (short / "manifest.json").exists()

    out = tmp_path / "exhausted"
    assert filing_tools.main(_discover(out, limit="3")) == 1
    exhausted = json.loads(capsys.readouterr().out)
    assert exhausted["status"] == "error" and exhausted["reason"] == "listing_request_budget"
    assert exhausted["attempts"] == len(provider.calls) == 3
    assert provider.calls[0] == ("corpCode.xml", {})
    assert not (out / "manifest.json").exists()


@pytest.mark.parametrize(
    ("response", "reason"),
    [
        (_page(2, 101, []), "incomplete_listing_page"),
        (b'{"status":"020","message":"sensitive diagnostic"}', "rate_limit"),
    ],
)
def test_incomplete_page_and_provider_stop_are_not_empty_or_complete(
    response: bytes,
    reason: str,
    provider: Source,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    provider.pages[(*MARCH, "2")] = response
    out = tmp_path / "failed"
    assert filing_tools.main(_discover(out)) == 1
    captured = capsys.readouterr().out
    assert "sensitive diagnostic" not in captured
    summary = json.loads(captured)
    assert summary["status"] == "error" and summary["reason"] == reason
    assert summary["attempts"] == len(provider.calls) == 3
    saved_pages = [
        path for path in (out / "windows").rglob("*.json") if path.name != "manifest.json"
    ]
    assert [path.read_bytes() for path in saved_pages] == [FIRST_PAGE]
    assert not (out / "manifest.json").exists()


@pytest.mark.parametrize(
    ("response", "reason"),
    [
        (b'{"status":"020","message":"diagnostic-marker"}', "rate_limit"),
        (
            _page(1, 1, [_row(LISTED, "20260331", 1, "diagnostic-marker")]),
            "credential_in_output",
        ),
        (
            _page(1, 1, [_row(LISTED, "20260331", 1, "분기보고서")]).replace(
                b'"status":', b'"status":"diagnostic-marker","status":'
            ),
            "invalid_response",
        ),
    ],
)
def test_discovery_never_saves_json_with_an_escaped_credential(
    response: bytes,
    reason: str,
    provider: Source,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    escaped = "".join(f"\\u{ord(character):04x}" for character in KEY).encode()
    provider.pages[(*MARCH, "1")] = response.replace(b"diagnostic-marker", escaped)
    assert KEY.encode() not in provider.pages[(*MARCH, "1")]
    out = tmp_path / "no-list"
    assert filing_tools.main(_discover(out)) == 1
    captured = capsys.readouterr().out
    assert KEY not in captured and escaped.decode() not in captured
    assert json.loads(captured)["reason"] == reason
    assert (out / "registry.zip").exists()
    assert not any(out.rglob("*.json"))


@pytest.mark.parametrize(
    ("text", "encoding", "reason"),
    [
        ("<corp_name>" + "&#65;" * 40 + "</corp_name>", "utf-8", "credential_in_output"),
        (f"<!--{KEY}-->", "utf-16", "invalid_registry_archive"),
    ],
)
def test_discovery_does_not_save_registry_with_hidden_credentials(
    text: str,
    encoding: str,
    reason: str,
    provider: Source,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    registry = f"<result><list><corp_code>{LISTED}</corp_code>{text}</list></result>"
    provider.registry = archive({"CORPCODE.xml": registry.encode(encoding)})
    out = tmp_path / "no-registry"
    assert filing_tools.main(_discover(out)) == 1
    captured = capsys.readouterr().out
    assert KEY not in captured
    assert json.loads(captured)["reason"] == reason
    assert provider.calls == [("corpCode.xml", {})]
    assert list(out.iterdir()) == []


def test_complete_empty_month_retains_registry_and_no_filing_count(
    provider: Source, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    provider.pages[(*MARCH, "1")] = EMPTY
    out = tmp_path / "empty"
    assert filing_tools.main(_discover(out, end="2026-03-31", limit="2")) == 0
    summary = json.loads(capsys.readouterr().out)
    assert summary["status"] == "ok" and summary["attempts"] == len(provider.calls) == 2
    manifest = _discovery_manifest(out / "manifest.json")
    assert manifest["complete"] is True
    assert manifest["counts"] == {
        "filing_count": 0,
        "registered_company_count": 4,
        "registered_filing_company_count": 0,
        "registered_no_filing_count": 4,
        "unmatched_company_count": 0,
        "candidate_company_count": 0,
        "candidate_filing_count": 0,
    }
    assert manifest["candidate_filings"] == [] and manifest["unmatched_company_codes"] == []


def test_document_handoff_revalidates_even_a_page_without_the_selected_receipt(
    provider: Source, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    out = tmp_path / "discovery"
    assert filing_tools.main(_discover(out)) == 0
    capsys.readouterr()
    manifest = _discovery_manifest(out / "manifest.json")
    candidate = next(
        item for item in manifest["candidate_filings"] if item["receipt"] == ANNUAL_RECEIPT
    )
    source_path = out / candidate["list_manifest"]
    args = ["document", "--receipt", ANNUAL_RECEIPT, "--list-manifest", str(source_path)]
    valid_output = tmp_path / "valid-document"
    assert filing_tools.main([*args, "--output", str(valid_output)]) == 0
    valid = json.loads(capsys.readouterr().out)
    assert valid["attempts"] == 1 and Path(valid["document_path"]).read_bytes() == DOCUMENT
    selected = json.loads((valid_output / "manifest.json").read_bytes())["selected_filing"]
    assert selected["corp_code"] == BLANK_STOCK and selected["receipt"] == ANNUAL_RECEIPT
    assert provider.calls[-1] == ("document.xml", {"rcept_no": ANNUAL_RECEIPT})

    # Appending whitespace leaves the second page's JSON and every row unchanged.
    # The exact captured SHA must still be checked before any document request.
    other_page = source_path.parent / _saved_pages(source_path)[1]["file"]
    other_page.write_bytes(other_page.read_bytes() + b"\n")
    call_count = len(provider.calls)
    invalid_output = tmp_path / "invalid-document"
    assert filing_tools.main([*args, "--output", str(invalid_output)]) == 1
    failed = json.loads(capsys.readouterr().out)
    assert failed["reason"] == "invalid_listing_bundle" and failed["attempts"] == 0
    assert len(provider.calls) == call_count
    assert not (invalid_output / "manifest.json").exists()


def test_market_window_requires_no_registry_and_reads_the_final_page(
    provider: Source, tmp_path: Path
) -> None:
    from dartness.disclosures.bundle import read_collection_json, verified_list

    out = tmp_path / "market"
    # A later date can precede an earlier receipt on a different page.
    early = _row(LISTED, "20260330", 101, "분기보고서 (2026.03)")
    provider.pages[(*MARCH, "2")] = _page(2, 101, [early])
    args = _discover(out, limit="2", end="2026-03-31")
    assert filing_tools.main([*args, "--window-only"]) == 0
    assert [name for name, _ in provider.calls] == ["list.json", "list.json"]
    index = json.loads((out / "manifest.json").read_bytes())
    assert index["complete"] is True and index["mode"] == "market_window_only"
    assert index["counts"] == {"filing_count": 101}
    assert index["api_attempt_count"] == index["request_count"] == 2
    assert "registry" not in index and "candidate_filings" not in index
    assert not (out / "registry.zip").exists()
    path = out / index["list_manifest"]
    assert path == out / "windows/2026-03/manifest.json"
    result = verified_list(path, read_collection_json(path))
    assert len(result.items) == 101
    assert early["rcept_no"] in {row.receipt for row in result.items}


@pytest.mark.parametrize(
    ("end", "budget", "calls"), [("2026-04-02", "4", 0), ("2026-03-31", "1", 1)]
)
def test_standalone_market_window_does_not_mark_partial_pages_complete(
    end: str, budget: str, calls: int, provider: Source, tmp_path: Path
) -> None:
    out = tmp_path / "market"
    assert filing_tools.main([*_discover(out, limit=budget, end=end), "--window-only"]) == 1
    assert len(provider.calls) == calls
    assert not (out / "manifest.json").exists()
    assert not list(out.glob("windows/*/manifest.json"))
