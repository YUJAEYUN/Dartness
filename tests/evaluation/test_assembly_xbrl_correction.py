"""Two archived Kayang native ZIPs. The roster, XBRL and viewer table are synthetic."""

import json
import os
from pathlib import Path

import pytest

from dartness import universe_cash_runner as runner
from dartness.cash.workflows.latest import CorrectionPair
from scripts.assemble_cash_evaluation import assemble_cash_evaluation
from tests.cash.corrections import test_same_day_cash_correction as kayang
from tests.cash.corrections.test_universe_cash_correction import ArchivedKayang
from tests.cash.workflows.test_checkpoint_runner import configure
from tests.cash.workflows.test_intake_cash_execution import intake
from tests.companies.test_listed_universe import archive, profile
from tests.disclosures.test_dart_collect import archive as xbrl_zip
from tests.disclosures.test_xbrl_facts import fact, instance
from tests.evaluation.test_assemble_cash_evaluation import WithNoFiling

official_pair = kayang.official_pair


def test_corrected_filing_replays_both_bodies_errata_and_its_own_xbrl(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    official_pair: tuple[kayang.Inputs, CorrectionPair],
) -> None:
    saved = ArchivedKayang(*official_pair)
    root = tmp_path / "root"
    source = WithNoFiling()
    source.today = kayang.CHECKED.date()
    start = configure(monkeypatch, source, root)
    config = json.loads(os.environ["UNIVERSE_CASH_CONFIG"])
    config["intake"] = json.loads(intake(minimum=str(kayang.MINIMUM)))
    config["execution"].update(max_api_requests=None, max_web_requests=None)
    monkeypatch.setenv("UNIVERSE_CASH_CONFIG", json.dumps(config))
    companies = {
        kayang.CORP_CODE: ("Y", "012200"),
        "90000002": ("K", "200002"),
        "90000003": ("N", "300003"),
    }

    def fetch(endpoint: str, params: dict[str, str], key: str) -> bytes:
        if endpoint == "corpCode.xml":
            return archive([(c, stock, "20261208") for c, (_, stock) in companies.items()])
        if endpoint == "company.json":
            return profile(*companies[params["corp_code"]])
        if endpoint == "fnlttXbrl.xml":
            assert params == {"rcept_no": kayang.CORRECTION, "reprt_code": "11014"}
            # This is the existing quarterly BS_S current-column value for the correction.
            xml = instance(fact("10755725263"), corp_code=kayang.CORP_CODE)
            return xbrl_zip({f"entity{kayang.CORP_CODE}_{kayang.AS_OF}.xbrl": xml})
        return saved.api(endpoint, params)

    def viewer(url: str) -> bytes:
        if url in saved.pages:
            return saved.web(url)
        assert f"rcpNo={kayang.CORRECTION}" in url
        return (
            '<p class="table-group-xbrl">4-1. 재무상태표</p>'
            "<table><tr><td>재무상태표</td></tr>"
            "<tr><td>제 50 기 3분기말 2026.09.30 현재</td></tr>"
            "<tr><td>제 49 기말 2025.12.31 현재</td></tr>"
            "<tr><td>(단위 : 원)</td></tr></table>"
            "<table><tr><th></th><th>제 50 기 3분기말</th><th>제 49 기말</th></tr>"
            "<tr><td>현금및현금성자산</td><td>10,755,725,263</td><td>5,301,431,124</td></tr></table>"
        ).encode()

    monkeypatch.setattr(runner, "_now", lambda: kayang.CHECKED)
    monkeypatch.setattr(runner, "fetch_bytes", fetch)
    monkeypatch.setattr(runner, "fetch_dart_viewer", viewer)
    assert runner.main() == 0
    report = json.loads((root / "report.json").read_bytes())
    pin = report["checkpoint"]["sha256"]
    output = tmp_path / "assembled"
    assemble_cash_evaluation(root, pin, start, (), output)
    first = json.loads((output / "report.json").read_bytes())["survey"]["companies"][0]
    assert first["status"] == "document_non_match"
    result = first["query_result"]
    assert {item["receipt"] for item in result["input_archives"]} == {
        kayang.ORIGINAL,
        kayang.CORRECTION,
    }
    assert result["selected_report"]["amount_krw"] == "10755725263"
    assert result["validity"]["xbrl"]["receipt"] == result["selected_receipt"] == kayang.CORRECTION
    assert result["validity"]["correction_binding"]["web_observation"]["original_receipt"] == (
        kayang.ORIGINAL
    )
