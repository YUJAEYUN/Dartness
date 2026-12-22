"""기말 칸을 찾은 뒤 괄호 표기 때문에 대조하지 못한 두 건의 개발용 가공 사례.

2026-12-09 보관한 DART 11월 13일자 분기보고서 XML을 12월 21일에 다시 읽었다.
아래 줄 번호는 각각 법인 자체 4-1 재무상태표, 4-4 현금흐름표의 2026년 9월 말
당기 칸(둘째 열, 원)이다. 해시는 공시 본문 XML 전체의 SHA-256이다.

* 티플랙스(00497631) 1254행과 2259행
  https://dart.fss.or.kr/dsaf001/main.do?rcpNo=20261113000563
  61980e0a3fa48bcd9efd13c7feba32d60dcf77d0261c1517d53b7693854e5de7
* 에프엔씨엔터테인먼트(00925295) 13376행과 14220행
  https://dart.fss.or.kr/dsaf001/main.do?rcpNo=20261113001359
  ddb2d95342bea9aeaacbac96a316a8fddcac2ddcd0f5e035114c934df27bd70c

첫 대조는 원문 당기 숫자와 계정·기간·범위를 합성 문서에 옮겼다. 회사와 기수,
전기 값, 정정 이력은 평가하지 않는다. 전수 통합 테스트의 연간 자료는 모두 합성이다.
"""

import json
from dataclasses import replace
from decimal import Decimal
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

import pytest

from scripts.assemble_cash_evaluation import assemble_cash_evaluation
from tests.cash.verification.test_cash_statement_comparison import (
    BALANCE,
    FLOW,
    inspect,
    paired_report,
)
from tests.evaluation.test_assemble_cash_evaluation import WithNoFiling
from tests.evaluation.test_assembly_statement_conflict import _archive, _with_closing_cash
from tests.evaluation.test_m1_strict_assembly import _capture


@pytest.mark.parametrize(
    ("balance", "closing"),
    [
        pytest.param("2,179,998,774", "(1,201,847)", id="00497631"),
        pytest.param("5,994,687,512", "(1,005,312,488)", id="00925295"),
    ],
)
def test_located_closing_amount_cannot_be_normalized(balance: str, closing: str) -> None:
    source = paired_report(FLOW.replace("292,306,395", closing))
    receipt = source.disclosure.receipt
    with ZipFile(BytesIO(source.archive)) as archive:
        raw = archive.read(receipt + ".xml").decode()
    assert raw.count(BALANCE) == 1
    xml = raw.replace(BALANCE, BALANCE.replace("232,751,377", balance))
    report = inspect(replace(source, archive=_archive(receipt, xml.encode())))
    assert report.status == "document_non_match"
    comparison = report.statement_comparison
    assert comparison is not None and comparison.status == "not_compared"
    assert comparison.balance_sheet.amount_krw == Decimal(balance.replace(",", ""))
    assert comparison.cash_flow is None
    assert comparison.reason == "closing_cash_amount_unverified"


def test_missing_closing_row_has_no_amount_error() -> None:
    flow = FLOW.replace("기말현금및현금성자산", "현금및현금성자산의 증감").replace(
        "292,306,395", "-"
    )
    comparison = inspect(paired_report(flow)).statement_comparison
    assert comparison is not None and comparison.reason == "closing_cash_unverified"
    assert comparison.cash_flow is None


@pytest.mark.parametrize(("route", "minimum"), [("api", "701"), ("xbrl", "700")])
def test_m1_rejects_unreadable_closing_amount_despite_other_match(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, route: str, minimum: str
) -> None:
    _with_closing_cash(monkeypatch, 700)
    fetch = WithNoFiling.fetch

    def documents(source: WithNoFiling, endpoint: str, params: dict[str, str]) -> bytes:
        payload = fetch(source, endpoint, params)
        receipt = source.receipt(2)
        if endpoint != "document.xml" or params["rcept_no"] != receipt:
            return payload
        with ZipFile(BytesIO(payload)) as archive:
            balance, flow = archive.read(receipt + ".xml").split(b"{XBRL}CF_S")
        assert flow.count(b">700</TE>") == 1
        return _archive(receipt, balance + b"{XBRL}CF_S" + flow.replace(b">700<", b">(700)<"))

    monkeypatch.setattr(WithNoFiling, "fetch", documents)
    inputs = _capture(tmp_path, monkeypatch, route, minimum)
    regular = tmp_path / "regular"
    assemble_cash_evaluation(*inputs, (), regular)
    row = json.loads((regular / "report.json").read_bytes())["survey"]["companies"][1]
    assert row["status"] == ("document_match" if minimum == "700" else "document_non_match")
    result = row["query_result"]
    if route == "api":
        assert result["financial_api"]["document_amount_check"] == "matched"
    else:
        assert result["validity"]["xbrl"]["status"] == "matched"
    output = tmp_path / "m1"
    with pytest.raises(ValueError, match="cash_assembly_independent_evidence_required"):
        assemble_cash_evaluation(*inputs, (), output, require_complete=True, m1_evidence=True)
    assert not output.exists()
