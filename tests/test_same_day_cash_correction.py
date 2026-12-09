"""Official same-day quarterly correction, with explicitly modified counterexamples."""

import gzip
import hashlib
import io
import json
from dataclasses import replace
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

import pytest

from dartness.cash.contract import CashValue
from dartness.cash.extraction.candidates import StoredCashReport
from dartness.cash.workflows.bundle import load_correction_pair
from dartness.cash.workflows.latest import (
    BodyObservation,
    CorrectionPair,
    LatestCashResult,
    query_latest_cash,
)
from dartness.disclosures.history import FilingHistory, HistoryResponse
from dartness.disclosures.listing import ListRequest
from dartness.query_contract import QueryRun, SnapshotRequest

FIXTURE = Path(__file__).parent / "fixtures/corrections/kayang-2026-q3"
CORP_CODE = "00102618"
ORIGINAL = "20261116002103"
CORRECTION = "20261116002257"
AS_OF = date(2026, 9, 30)
CHECKED = datetime.fromisoformat("2026-12-09T10:00:00+00:00")
MINIMUM = Decimal("50000000000")

type Inputs = tuple[FilingHistory, tuple[StoredCashReport, ...], tuple[BodyObservation, ...]]


@pytest.fixture(scope="module")
def official_pair(tmp_path_factory: pytest.TempPathFactory) -> tuple[Inputs, CorrectionPair]:
    origin = json.loads((FIXTURE / "origin.json").read_text(encoding="utf-8"))
    listing = origin["listing"]
    history = FilingHistory(
        ListRequest(date(2025, 12, 9), date(2026, 12, 9), CORP_CODE, full_period=True),
        (
            HistoryResponse(
                tuple(listing["parameters"].items()),
                (FIXTURE / listing["file"]).read_bytes(),
                listing["sha256"],
            ),
        ),
        datetime.fromisoformat(listing["started_at"]),
        datetime.fromisoformat(listing["collected_at"]),
    )
    disclosures = {d.receipt: d for d in history.replay(CHECKED).items}
    reports: list[StoredCashReport] = []
    bodies: list[BodyObservation] = []
    directory = tmp_path_factory.mktemp("official-correction-pair")
    for source in origin["reports"]:
        receipt = source["receipt"]
        archive = (FIXTURE / source["archive_file"]).read_bytes()
        viewer = gzip.decompress((FIXTURE / source["viewer_file"]).read_bytes())
        assert hashlib.sha256(archive).hexdigest() == source["archive_sha256"]
        assert hashlib.sha256(viewer).hexdigest() == source["viewer_sha256"]
        with ZipFile(io.BytesIO(archive)) as original:
            native = original.read(receipt + ".xml")
        assert hashlib.sha256(native).hexdigest() == source["main_sha256"]
        reports.append(StoredCashReport(disclosures[receipt], archive))
        # The archived replay's documented cutoff bounds both original observations.
        bodies.append(
            BodyObservation(receipt, viewer, datetime.fromisoformat(origin["body_observed_by"]))
        )
        (directory / (receipt + "-main.html")).write_bytes(viewer)

    errata = origin["errata"]
    errata_html = gzip.decompress((FIXTURE / errata["file"]).read_bytes())
    assert hashlib.sha256(errata_html).hexdigest() == errata["sha256"]
    (directory / "errata.html").write_bytes(errata_html)
    pair_file = directory / "pair.json"
    pair_file.write_text(
        json.dumps(
            {
                "original_receipt": ORIGINAL,
                "correction_receipt": CORRECTION,
                "original_main": ORIGINAL + "-main.html",
                "correction_main": CORRECTION + "-main.html",
                "errata_html": "errata.html",
                "errata_url": errata["url"],
                "observed_at": errata["observed_at"],
            }
        ),
        encoding="utf-8",
    )
    pair = load_correction_pair(pair_file)
    return (history, tuple(reports), tuple(bodies)), pair


def replay(inputs: Inputs, pairs: tuple[CorrectionPair, ...]) -> LatestCashResult:
    history, reports, bodies = inputs
    run = QueryRun(SnapshotRequest("cash", "latest", 12), CHECKED)
    return query_latest_cash(
        run,
        CORP_CODE,
        "standalone",
        MINIMUM,
        history,
        reports,
        bodies,
        pairs,
        latest_period_only=True,
    )


def test_official_same_day_quarterly_correction_selects_corrected_cash(
    official_pair: tuple[Inputs, CorrectionPair],
) -> None:
    inputs, pair = official_pair
    result = replay(inputs, (pair,))

    assert result.status == "document_non_match", result.reason
    assert result.reason is None and result.report is not None
    assert result.report.disclosure.receipt == CORRECTION
    value = result.report.value
    assert isinstance(value, CashValue)
    assert value.as_of == AS_OF and value.basis == "standalone"
    assert value.raw_amount.raw_value == "10,755,725,263" and value.raw_amount.unit == "원"
    assert value.amount_krw == Decimal("10755725263")
    assert value.evidence.receipt_number == CORRECTION
    assert value.evidence.document_sha256 == (
        "ba5f31e68dbbaa51c826b7521c2b64968f475ed1f83e3494cf2527940a3f71d9"
    )
    assert result.to_dict()["latest_correction_verified"] is True
    assert result.validity is not None and "correction_binding" in result.validity


@pytest.mark.parametrize("problem", ["absent_pair", "changed_errata", "missing_correction_marker"])
def test_same_day_amount_agreement_cannot_replace_directional_evidence(
    official_pair: tuple[Inputs, CorrectionPair], problem: str
) -> None:
    inputs, pair = official_pair
    pairs: tuple[CorrectionPair, ...] = (pair,)
    if problem == "absent_pair":
        pairs = ()
    elif problem == "changed_errata":
        assert pair.web.errata_html.count("매출액".encode()) == 2
        edited = pair.web.errata_html.replace("매출액".encode(), "기타수익".encode(), 1)
        pairs = (replace(pair, web=replace(pair.web, errata_html=edited)),)
    elif problem == "missing_correction_marker":
        history, reports, bodies = inputs
        original, correction = bodies
        start = original.payload.index(b'id="family"')
        end = original.payload.index(b"</select>", start)
        family = original.payload[start:end]
        assert family.count("[정정]".encode()) == 1
        edited = (
            original.payload[:start]
            + family.replace("[정정]".encode(), b"")
            + original.payload[end:]
        )
        inputs = history, reports, (replace(original, payload=edited), correction)
        pairs = (replace(pair, web=replace(pair.web, original_main=edited)),)

    result = replay(inputs, pairs)
    assert result.status == "needs_review"
    assert result.report is None and result.reason
    assert result.to_dict()["latest_correction_verified"] is False


def test_three_same_day_versions_cannot_use_one_pair_to_select_cash(
    official_pair: tuple[Inputs, CorrectionPair],
) -> None:
    # An added, synthetic version in both the listing and the two official family views.
    (history, reports, bodies), pair = official_pair
    third_receipt = "20261116002258"
    page = json.loads(history.responses[0].payload)
    correction = next(row for row in page["list"] if row["rcept_no"] == CORRECTION)
    page["list"].append({**correction, "rcept_no": third_receipt})
    page["list"].sort(key=lambda row: (row["rcept_dt"], row["rcept_no"]))
    page["total_count"] += 1
    payload = json.dumps(page, ensure_ascii=False).encode()
    response = replace(
        history.responses[0], payload=payload, sha256=hashlib.sha256(payload).hexdigest()
    )
    history = replace(history, responses=(response,))

    with ZipFile(io.BytesIO(reports[1].archive)) as correction_archive:
        native = correction_archive.read(CORRECTION + ".xml")
    output = io.BytesIO()
    with ZipFile(output, "w", ZIP_DEFLATED) as archive:
        archive.writestr(third_receipt + ".xml", native)
    third_disclosure = next(d for d in history.replay(CHECKED).items if d.receipt == third_receipt)
    reports = (*reports, StoredCashReport(third_disclosure, output.getvalue()))

    def add_version(page: bytes) -> bytes:
        end = page.index(b"</select>", page.index(b'id="family"'))
        option = (
            f'<option value="rcpNo={third_receipt}" title="분기보고서">'
            "2026.11.16 [정정]분기보고서</option>"
        ).encode()
        return page[:end] + option + page[end:]

    original, corrected = (replace(body, payload=add_version(body.payload)) for body in bodies)
    pair = replace(
        pair,
        web=replace(pair.web, original_main=original.payload, correction_main=corrected.payload),
    )
    result = replay((history, reports, (original, corrected)), (pair,))

    assert result.status == "needs_review"
    assert result.report is None and result.reason
    assert result.to_dict()["latest_correction_verified"] is False
