"""Modified #196 Kayang Q3 evidence, never a claim of an actual later filing.

tests/fixtures/corrections/kayang-2026-q3/origin.json documents the original dates.
In both XMLs the separate BS_S and CF_S closing cells show 10,755,725,263 won.
Only the synthetic correction moves to Nov 17, leaving first submission on Nov 16.
"""

import hashlib
import json
from dataclasses import replace
from datetime import timedelta
from decimal import Decimal
from io import BytesIO
from zipfile import ZIP_DEFLATED, ZipFile

import pytest

from dartness.cash.corrections.binding import bind_native_correction
from dartness.cash.extraction.candidates import StoredCashReport
from dartness.cash.workflows.latest import BodyObservation, CorrectionPair
from dartness.disclosures.candidate import CandidateKey, CandidateRequest
from dartness.disclosures.history import FilingHistory
from dartness.query.contract import QueryRun, SnapshotRequest
from tests.cash.corrections import test_same_day_cash_correction as source

official_pair = source.official_pair
LATER = "20261117002257"
FIRST_DAY = "2026년 11월 16일".encode()
CORRECTED_DAY = "2026년 11월 17일".encode()

type Case = tuple[source.Inputs, CorrectionPair]


def _listing(history: FilingHistory) -> FilingHistory:
    (response,) = history.responses
    page = json.loads(response.payload)
    row = next(row for row in page["list"] if row["rcept_no"] == source.CORRECTION)
    row.update(rcept_no=LATER, rcept_dt=LATER[:8])
    page["list"].sort(key=lambda item: (item["rcept_dt"], item["rcept_no"]))
    payload = json.dumps(page, ensure_ascii=False).encode()
    updated = replace(response, payload=payload, sha256=hashlib.sha256(payload).hexdigest())
    return replace(history, responses=(updated,))


def _viewer(body: BodyObservation) -> BodyObservation:
    page = body.payload.replace(source.CORRECTION.encode(), LATER.encode())
    # Each viewer lists the correction first and the original second.
    index = page.index(b"rcpNo=" + LATER.encode(), page.index(b'id="family"'))
    page = page[:index] + page[index:].replace(b"2026.11.16", b"2026.11.17", 1)
    if body.receipt == source.CORRECTION:
        page = page.replace(b"/2026.11.16</title>", b"/2026.11.17</title>")
        return replace(body, receipt=LATER, payload=page)
    return replace(body, payload=page)


def _xml(report: StoredCashReport) -> bytes:
    with ZipFile(BytesIO(report.archive)) as archive:
        return archive.read(report.disclosure.receipt + ".xml")


def _archive(receipt: str, xml: bytes) -> bytes:
    output = BytesIO()
    with ZipFile(output, "w", ZIP_DEFLATED) as archive:
        archive.writestr(receipt + ".xml", xml)
    return output.getvalue()


@pytest.fixture(scope="module")
def later_pair(official_pair: Case) -> Case:
    (history, reports, bodies), pair = official_pair
    history = _listing(history)
    correction = next(r for r in history.replay(source.CHECKED).items if r.receipt == LATER)
    xml = _xml(reports[1])
    assert xml.count(FIRST_DAY) == pair.web.errata_html.count(FIRST_DAY) == 2
    updated = StoredCashReport(
        correction, _archive(LATER, xml.replace(FIRST_DAY, CORRECTED_DAY, 1))
    )
    original, corrected = map(_viewer, bodies)
    web = replace(
        pair.web,
        original_main=original.payload,
        correction_main=corrected.payload,
        errata_url=pair.web.errata_url.replace(source.CORRECTION, LATER),
        errata_html=pair.web.errata_html.replace(FIRST_DAY, CORRECTED_DAY, 1),
    )
    inputs = history, (reports[0], updated), (original, corrected)
    return inputs, CorrectionPair(source.ORIGINAL, LATER, web)


def test_later_quarter_requires_matched_cash_and_selects_corrected_evidence(
    later_pair: Case,
) -> None:
    inputs, pair = later_pair
    result = source.replay(inputs, (pair,))

    assert result.status == "document_non_match", result.reason
    assert result.to_dict()["latest_correction_verified"] is True
    assert result.report is not None and result.report.disclosure.receipt == LATER
    comparison = result.report.statement_comparison
    assert comparison is not None and comparison.status == "matched"
    assert comparison.cash_flow is not None
    for value in (comparison.balance_sheet, comparison.cash_flow):
        assert value.evidence.receipt_number == LATER
        assert value.as_of == source.AS_OF and value.basis == "standalone"
        assert value.amount_krw == Decimal("10755725263")


def _assert_held(inputs: source.Inputs, pairs: tuple[CorrectionPair, ...]) -> None:
    result = source.replay(inputs, pairs)
    assert result.status == "needs_review"
    assert result.report is None and result.reason
    assert result.to_dict()["latest_correction_verified"] is False


def test_agreeing_errata_with_wrong_first_submission_do_not_prove_pair(later_pair: Case) -> None:
    (history, reports, bodies), pair = later_pair
    wrong = "2026년 11월 15일".encode()
    xml = _xml(reports[1]).replace(FIRST_DAY, wrong)
    corrected = replace(reports[1], archive=_archive(LATER, xml))
    web = replace(pair.web, errata_html=pair.web.errata_html.replace(FIRST_DAY, wrong))
    _assert_held((history, (reports[0], corrected), bodies), (replace(pair, web=web),))


def test_later_quarter_needs_fresh_directional_evidence(later_pair: Case) -> None:
    inputs, pair = later_pair
    _assert_held(inputs, ())
    stale = replace(pair.web, observed_at=pair.web.observed_at - timedelta(days=1))
    _assert_held(inputs, (replace(pair, web=stale),))


@pytest.mark.parametrize("index", [0, 1], ids=["original", "correction"])
@pytest.mark.parametrize("problem", ["conflicting", "missing"])
def test_later_quarter_needs_both_statements_for_each_version(
    later_pair: Case, index: int, problem: str
) -> None:
    (history, reports, bodies), pair = later_pair
    report = reports[index]
    xml = _xml(report)
    start = xml.index(b'<TABLE-GROUP ACLASS="{XBRL}CF_S">')
    end = xml.index(b"</TABLE-GROUP>", start) + len(b"</TABLE-GROUP>")
    flow = xml[start:end]
    assert flow.count(b"10,755,725,263") == 1
    # A one-won discrepancy matters even when neither value reaches the threshold.
    changed = (
        flow.replace(b"10,755,725,263", b"10,755,725,264") if problem == "conflicting" else b""
    )
    archive = _archive(report.disclosure.receipt, xml[:start] + changed + xml[end:])
    versions = list(reports)
    versions[index] = replace(report, archive=archive)
    _assert_held((history, tuple(versions), bodies), (pair,))


def _additional_correction(page: bytes) -> bytes:
    start = page.index(b'<option value="rcpNo=', page.index(b'id="family"'))
    third = (
        '<option value="rcpNo=20261118002258" title="분기보고서">'
        "2026.11.18 [정정]분기보고서</option>"
    ).encode()
    return page[:start] + third + page[start:]


@pytest.mark.parametrize("problem", ["wrong_month", "third_version", "another_correction"])
def test_direct_binding_rejects_unresolved_later_quarter(later_pair: Case, problem: str) -> None:
    (_, (original, correction), _), pair = later_pair
    web = pair.web
    if problem == "wrong_month":
        # The two listing titles agree, but the covers show September and the errata omit a month.
        assert ">분기보고서</TD>".encode() in web.errata_html
        title = "분기보고서 (2026.03)"
        original = replace(original, disclosure=replace(original.disclosure, report_name=title))
        correction = replace(
            correction, disclosure=replace(correction.disclosure, report_name="[기재정정]" + title)
        )
    elif problem == "third_version":
        web = replace(
            web,
            original_main=_additional_correction(web.original_main),
            correction_main=_additional_correction(web.correction_main),
        )
    else:
        correction = replace(correction, disclosure=replace(correction.disclosure, remarks="정"))

    run = QueryRun(SnapshotRequest("cash", "latest", 12), source.CHECKED)
    key = CandidateKey(source.CORP_CODE, "cash", "cash-and-cash-equivalents", "standalone", "KRW")
    result = bind_native_correction(
        CandidateRequest(run, key), source.AS_OF, original, correction, web, report_code="11013"
    )
    assert result.status == "needs_review" and result.failure
    assert result.to_dict()["full_document_binding_verified"] is False
