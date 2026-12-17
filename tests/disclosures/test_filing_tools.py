"""Check the two commands against synthetic OpenDART responses."""

import hashlib
import io
import json
import zipfile
from pathlib import Path

import pytest

from dartness import filing_tools
from tests.disclosures.test_dart_collect import KEY, archive

CORP = "01234567"
RECEIPT = "20260321000001"
DOCUMENT = b"<DOCUMENT><TITLE>Annual report</TITLE></DOCUMENT>"


def _listing(output: Path, *, end: str = "2026-03-31", limit: str = "2") -> list[str]:
    return [
        "list",
        "--corp-code",
        CORP,
        "--start",
        "2026-03-01",
        "--end",
        end,
        "--max-requests",
        limit,
        "--output",
        str(output),
    ]


def _document(output: Path, receipt: str = RECEIPT) -> list[str]:
    return ["document", "--receipt", receipt, "--output", str(output)]


@pytest.fixture(autouse=True)
def _offline(monkeypatch: pytest.MonkeyPatch) -> None:
    def forbidden(endpoint: str, params: dict[str, str], key: str) -> bytes:
        pytest.fail("Unexpected network request")

    monkeypatch.setenv("DART_API_KEY", KEY)
    monkeypatch.setattr(filing_tools, "fetch_bytes", forbidden)


def test_list_then_save_chosen_original(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    long_title = "사업보고서" + "가" * 200
    rows = [
        {
            "corp_code": CORP,
            "corp_cls": "K",
            "corp_name": "합성 법인",
            "report_nm": long_title if day == 21 else "기타공시",
            "rcept_dt": f"202603{day:02}",
            "rcept_no": f"202603{day:02}000001",
        }
        for day in range(1, 22)
    ]
    listing = json.dumps(
        {
            "status": "000",
            "page_no": 1,
            "page_count": 100,
            "total_page": 1,
            "total_count": len(rows),
            "list": rows,
        }
    ).encode()
    original = archive({RECEIPT + ".xml": DOCUMENT, "../unexpected.xml": b"attachment"})
    calls: list[str] = []

    def fetch(endpoint: str, params: dict[str, str], key: str) -> bytes:
        calls.append(endpoint)
        assert key == KEY
        if endpoint == "list.json":
            assert params["corp_code"] == CORP and params["last_reprt_at"] == "N"
            return listing
        assert endpoint == "document.xml" and params == {"rcept_no": RECEIPT}
        return original

    monkeypatch.setattr(filing_tools, "fetch_bytes", fetch)
    assert filing_tools.main(_listing(tmp_path / "list")) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["status"] == "ok" and result["attempts"] == 1
    assert result["item_count"] == 21 and result["preview_truncated"] is True
    assert len(result["preview"]) == 20
    selection = result["preview"][-1]
    link = f"https://dart.fss.or.kr/dsaf001/main.do?rcpNo={RECEIPT}"
    assert selection == {
        "receipt": RECEIPT,
        "title": long_title[:160],
        "title_truncated": True,
        "filed_on": "2026-03-21",
        "source_url": link,
    }
    manifest_path = Path(result["manifest_path"])
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert len(manifest["items"]) == 21 and manifest["items"][-1]["report_name"] == long_title
    assert (manifest_path.parent / manifest["responses"][0]["file"]).read_bytes() == listing
    assert filing_tools.main(_document(tmp_path / "doc", selection["receipt"])) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["attempts"] == 1 and result["source_url"] == link
    assert result["document_sha256"] == hashlib.sha256(DOCUMENT).hexdigest()
    assert Path(result["document_path"]).read_bytes() == DOCUMENT
    assert Path(result["archive_path"]).read_bytes() == original
    assert Path(result["manifest_path"]).is_file()
    assert not list(tmp_path.rglob("unexpected.xml"))
    assert calls == ["list.json", "document.xml"]


@pytest.mark.parametrize(
    ("args", "reason"),
    [
        (["document", "--receipt", KEY], "invalid_arguments"),
        (["document", "--receipt", KEY, "--output", "unused"], "invalid_receipt"),
        (
            [
                "list",
                "--corp-code",
                CORP,
                "--start",
                "20260301",
                "--end",
                "2026-03-31",
                "--max-requests",
                "1",
                "--output",
                "unused",
            ],
            "invalid_history_request",
        ),
        (
            [
                "list",
                "--corp-code",
                CORP,
                "--start",
                "2026-03-01",
                "--end",
                "2026-03-31",
                "--max-requests",
                "0",
                "--output",
                "unused",
            ],
            "invalid_arguments",
        ),
    ],
)
def test_bad_arguments_fail_without_echoing_inputs(
    args: list[str], reason: str, capsys: pytest.CaptureFixture[str]
) -> None:
    assert filing_tools.main(args) == 1
    captured = capsys.readouterr()
    assert KEY not in captured.out and not captured.err
    result = json.loads(captured.out)
    assert result["attempts"] == 0 and result["reason"] == reason


def test_help_does_not_require_key(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv("DART_API_KEY")
    with pytest.raises(SystemExit) as done:
        filing_tools.main(["list", "--help"])
    assert done.value.code == 0 and "--max-requests" in capsys.readouterr().out


def test_existing_directory_and_symlink_are_rejected(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    existing = tmp_path / "existing"
    existing.mkdir()
    manifest = existing / "manifest.json"
    manifest.write_bytes(b"keep")
    symlink = tmp_path / "symlink"
    symlink.symlink_to(tmp_path / "missing")
    for path in (existing, symlink):
        assert filing_tools.main(_document(path)) == 1
        result = json.loads(capsys.readouterr().out)
        assert result["reason"] == "output_exists" and result["attempts"] == 0
    assert manifest.read_bytes() == b"keep" and symlink.is_symlink()


def test_missing_key_and_credential_in_path_fail_before_output(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    path = tmp_path / KEY
    assert filing_tools.main(_document(path)) == 1
    captured = capsys.readouterr()
    assert json.loads(captured.out)["reason"] == "credential_in_output"
    assert KEY not in captured.out and not path.exists()
    monkeypatch.delenv("DART_API_KEY")
    assert filing_tools.main(_document(path)) == 1
    assert json.loads(capsys.readouterr().out)["reason"] == "missing_or_invalid_key"
    assert not path.exists()


def test_list_budget_and_provider_stop_are_distinct_from_empty(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    evidence = tmp_path / "budget"
    assert filing_tools.main(_listing(evidence, end="2026-04-01", limit="1")) == 1
    result = json.loads(capsys.readouterr().out)
    assert result["reason"] == "listing_request_budget" and result["attempts"] == 0
    assert not (evidence / "manifest.json").exists()

    responses = iter([b'{"status":"013"}', b'{"status":"020","message":"do not echo"}'])
    monkeypatch.setattr(filing_tools, "fetch_bytes", lambda *args: next(responses))
    assert filing_tools.main(_listing(tmp_path / "empty")) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["status"] == "ok" and result["item_count"] == 0 and result["preview"] == []

    responses = iter([b'{"status":"013"}', b'{"status":"020","message":"do not echo"}'])
    evidence = tmp_path / "stopped"
    assert filing_tools.main(_listing(evidence, end="2026-05-01", limit="provider")) == 1
    captured = capsys.readouterr().out
    result = json.loads(captured)
    assert result["reason"] == "rate_limit" and result["attempts"] == 2
    assert "do not echo" not in captured and not (evidence / "manifest.json").exists()


@pytest.mark.parametrize(
    ("payload", "reason"),
    [
        (b"<result><status>014</status></result>", "missing_file"),
        (b'{"status":"800","message":"do not echo"}', "maintenance"),
        (archive({"other.xml": DOCUMENT}), "requested_main_document_missing"),
        (archive({RECEIPT + ".xml": DOCUMENT, "extra.xml": KEY.encode()}), "credential_in_output"),
    ],
)
def test_bad_or_sensitive_original_is_not_saved(
    payload: bytes,
    reason: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(filing_tools, "fetch_bytes", lambda *args: payload)
    path = tmp_path / "doc"
    assert filing_tools.main(_document(path)) == 1
    captured = capsys.readouterr().out
    result = json.loads(captured)
    assert result["reason"] == reason and result["attempts"] == 1
    assert KEY not in captured and "do not echo" not in captured and list(path.iterdir()) == []


def test_failed_manifest_promotion_does_not_leave_a_success_manifest(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def deny_rename(self: Path, target: Path) -> Path:
        raise OSError("synthetic write error")

    monkeypatch.setattr(
        filing_tools, "fetch_bytes", lambda *args: archive({RECEIPT + ".xml": DOCUMENT})
    )
    monkeypatch.setattr(Path, "rename", deny_rename)
    path = tmp_path / "doc"
    assert filing_tools.main(_document(path)) == 1
    assert json.loads(capsys.readouterr().out)["reason"] == "output_error"
    assert not (path / "manifest.json").exists()


def test_invalid_deflate_data_is_a_handled_source_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    stream = io.BytesIO()
    name = f"{RECEIPT}.xml"
    with zipfile.ZipFile(stream, "w", compression=zipfile.ZIP_DEFLATED) as zipped:
        zipped.writestr(name, DOCUMENT)
    payload = bytearray(stream.getvalue())
    # A ZIP local header without extra fields is 30 bytes plus the filename.
    payload[30 + len(name)] = 0b111  # DEFLATE block type 3 is reserved.
    monkeypatch.setattr(filing_tools, "fetch_bytes", lambda *args: bytes(payload))
    path = tmp_path / "corrupt"
    assert filing_tools.main(_document(path)) == 1
    result = json.loads(capsys.readouterr().out)
    assert result["reason"] == "invalid_zip" and result["attempts"] == 1
    assert list(path.iterdir()) == []
