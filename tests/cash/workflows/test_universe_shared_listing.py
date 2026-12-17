"""Synthetic cash integration checks for sharing one all-type DART listing."""

import io
import json
import zipfile
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

import pytest
from openpyxl import load_workbook

from dartness.cash.checkpoint import CashCheckpoint
from dartness.cash.workflows.survey import write_cash_survey_workbook
from dartness.cash.workflows.universe import collect_universe_cash
from dartness.disclosures.responses import CollectionError
from tests.cash.workflows.test_universe_cash import Sources
from tests.companies.test_listed_universe import listing


class MarketSources(Sources):
    """A 700 won match, a 400 won nonmatch, and a listed company with no filings."""

    def __init__(self) -> None:
        super().__init__()
        original = self.rows["list"][0]
        self.match_receipt = str(original["rcept_no"])
        self.nonmatch_receipt = str(int(self.match_receipt) + 1)
        self.market_rows = [
            {**original, "corp_cls": "E"},  # First company changed market since filing.
            {
                **original,
                "corp_code": "00000002",
                "corp_cls": "K",
                "stock_code": "200002",
                "rcept_no": self.nonmatch_receipt,
            },
            {
                **original,
                "corp_code": "00000009",
                "corp_cls": "E",
                "stock_code": "",
                "rcept_no": str(int(self.match_receipt) + 2),
            },
        ]
        self.shared_body = listing(self.market_rows)

    def fetch(self, endpoint: str, params: dict[str, str]) -> bytes:
        if endpoint == "list.json":
            self.calls.append((endpoint, dict(params)))
            if "corp_code" not in params:
                return self.shared_body
            direct_rows = [
                row for row in self.market_rows if row["corp_code"] == params["corp_code"]
            ]
            return listing(direct_rows) if direct_rows else b'{"status":"013"}'
        if endpoint == "document.xml" and params["rcept_no"] == self.nonmatch_receipt:
            self.calls.append((endpoint, dict(params)))
            with zipfile.ZipFile(io.BytesIO(self.payloads["document.xml"])) as source:
                xml = source.read(f"{self.match_receipt}.xml")
            assert b"<TD>700</TD>" in xml
            xml = xml.replace(b"00000001", b"00000002").replace(b"<TD>700</TD>", b"<TD>400</TD>")
            raw = io.BytesIO()
            with zipfile.ZipFile(raw, "w") as document:
                document.writestr(f"{self.nonmatch_receipt}.xml", xml)
            return raw.getvalue()
        return super().fetch(endpoint, params)

    def web(self, url: str) -> bytes:
        payload = super().web(url)
        if url.endswith(self.nonmatch_receipt):
            return payload.replace(b"00000001", b"00000002").replace(
                self.match_receipt.encode(), self.nonmatch_receipt.encode()
            )
        return payload


def test_shared_and_direct_listings_produce_the_same_cash_results_and_workbook(
    tmp_path: Path,
) -> None:
    direct, shared = MarketSources(), MarketSources()
    direct_plan = replace(direct.plan(), max_companies=3)
    direct_result = collect_universe_cash(direct_plan, fetch=direct.fetch, web=direct.web)
    shared_result = collect_universe_cash(
        replace(direct_plan, shared_listing=True), fetch=shared.fetch, web=shared.web
    )

    for result, provider in ((direct_result, direct), (shared_result, shared)):
        assert result.survey.counts == {
            "document_match": 1,
            "document_non_match": 1,
            "needs_review": 1,
            "not_processed": 0,
        }
        matched, nonmatch, empty = result.survey.entries
        assert (matched.company.corp_code, matched.company.market) == ("00000001", "Y")
        assert nonmatch.company.corp_code == "00000002"
        assert empty.company.corp_code == "00000003"
        assert empty.reason == "no_periodic_sources_in_captured_history"
        assert [
            params["rcept_no"] for endpoint, params in provider.calls if endpoint == "document.xml"
        ] == [
            provider.match_receipt,
            provider.nonmatch_receipt,
        ]
        assert matched.result is not None and matched.result.report is not None
        assert nonmatch.result is not None and nonmatch.result.report is not None
        assert matched.result.report.to_dict()["amount_krw"] == "700"
        assert nonmatch.result.report.to_dict()["amount_krw"] == "400"

        path = tmp_path / f"matches-{result.api_requests}.xlsx"
        write_cash_survey_workbook(result.survey, path)
        sheet = load_workbook(path).worksheets[0]
        assert (sheet.max_row, sheet.max_column) == (3, 3)
        assert sheet["A3"].value == matched.company.name
        assert sheet["A3"].hyperlink is None
        assert "근거 위치 확인 필요" in sheet["B3"].comment.text
        assert matched.result.report.to_dict()["source_url"] == (
            f"https://dart.fss.or.kr/dsaf001/main.do?rcpNo={provider.match_receipt}"
        )
        assert sheet["B3"].value == 0.000007
        assert "적용 단위: 원" in sheet["B3"].comment.text
        assert f"{provider.today.year - 1}.12.31" in sheet["C3"].value
        assert "별도" in sheet["C3"].value

    assert [
        params["corp_code"] for endpoint, params in direct.calls if endpoint == "list.json"
    ] == [
        "00000001",
        "00000002",
        "00000003",
    ]
    assert [params for endpoint, params in shared.calls if endpoint == "list.json"] == [
        {
            "bgn_de": shared.today.replace(day=1).strftime("%Y%m%d"),
            "end_de": shared.today.strftime("%Y%m%d"),
            "page_no": "1",
            "page_count": "100",
            "sort": "date",
            "sort_mth": "asc",
            "last_reprt_at": "N",
        }
    ]
    assert shared_result.api_requests == direct_result.api_requests - 2
    assert "shared_listing" not in direct_result.to_dict()
    shared_listing = shared_result.to_dict()["shared_listing"]
    assert isinstance(shared_listing, dict) and shared_listing["source"] == "shared_market_history"
    digest = shared_listing["sha256"]
    assert isinstance(digest, str) and len(digest) == 64
    for entry in shared_result.survey.entries[:2]:
        assert entry.result is not None
        assert entry.result.history.to_dict()["market_history_sha256"] == digest


def test_shared_provider_stop_preserves_targets_without_downloading_any_documents() -> None:
    source = MarketSources()
    source.shared_body = b'{"status":"020","message":"provider text not used as a reason"}'
    result = collect_universe_cash(
        replace(source.plan(), max_companies=3, shared_listing=True),
        fetch=source.fetch,
        web=source.web,
    )
    assert result.stop_reason == "rate_limit"
    assert result.survey.counts == {
        "document_match": 0,
        "document_non_match": 0,
        "needs_review": 0,
        "not_processed": 3,
    }
    assert [entry.reason for entry in result.survey.entries] == ["provider_stopped"] * 3
    assert [endpoint for endpoint, _ in source.calls] == [
        "corpCode.xml",
        "company.json",
        "company.json",
        "company.json",
        "list.json",
    ]
    assert result.api_requests == 5 and result.web_requests == 0
    assert source.web_calls == []


def test_incomplete_shared_page_is_rejected_without_falling_back_to_corporate_calls() -> None:
    source = MarketSources()
    response = json.loads(source.shared_body)
    response["total_count"] += 1
    source.shared_body = json.dumps(response).encode()
    with pytest.raises(CollectionError, match="incomplete_listing_page"):
        collect_universe_cash(
            replace(source.plan(), max_companies=3, shared_listing=True),
            fetch=source.fetch,
            web=source.web,
        )
    assert [endpoint for endpoint, _ in source.calls] == [
        "corpCode.xml",
        "company.json",
        "company.json",
        "company.json",
        "list.json",
    ]
    assert source.web_calls == []


def test_v1_checkpoint_and_shared_listing_are_incompatible_before_io(tmp_path: Path) -> None:
    source = MarketSources()

    def clock() -> datetime:
        return datetime.now(UTC)

    with (
        CashCheckpoint(tmp_path / "ordinary", source.plan(), clock=clock) as checkpoint,
        pytest.raises(ValueError, match="shared_listing_checkpoint_not_supported"),
    ):
        collect_universe_cash(
            replace(source.plan(), shared_listing=True),
            fetch=source.fetch,
            web=source.web,
            clock=clock,
            checkpoint=checkpoint,
        )
    assert source.calls == [] and source.web_calls == []
