"""Synthetic ZIPs model the namespaces and segment layout of DART 20261116000746."""

from datetime import date
from decimal import Decimal
from hashlib import sha256

import pytest

from dartness.disclosures.xbrl import XbrlFact, read_facts
from tests.disclosures.test_dart_collect import archive

CORP_CODE = "00000001"
PERIOD_END = date(2026, 9, 30)
MEMBER = f"entity{CORP_CODE}_{PERIOD_END}.xbrl"
CASH = "ifrs-full_CashAndCashEquivalents"
ENDING = "dart_CashAndCashEquivalentsAtEndOfPeriodCf"


def fact(
    amount: str,
    *,
    name: str = "ifrs-full:CashAndCashEquivalents",
    context: str = "own",
    unit: str = "won",
    decimals: str = "0",
) -> str:
    return (
        f'<{name} contextRef="{context}" unitRef="{unit}" decimals="{decimals}">{amount}</{name}>'
    )


def instance(facts: str, *, corp_code: str = CORP_CODE, period_end: date = PERIOD_END) -> bytes:
    def context(key: str, basis: str) -> str:
        return f"""<xbrli:context id="{key}">
          <xbrli:entity>
            <xbrli:identifier scheme="http://dart.fss.or.kr/ifrs/CIK">{corp_code}</xbrli:identifier>
            <xbrli:segment>
              <xbrldi:explicitMember
                dimension="ifrs-full:ConsolidatedAndSeparateFinancialStatementsAxis">
                ifrs-full:{basis}Member
              </xbrldi:explicitMember>
            </xbrli:segment>
          </xbrli:entity>
          <xbrli:period><xbrli:instant>{period_end}</xbrli:instant></xbrli:period>
        </xbrli:context>"""

    return f"""<xbrli:xbrl xmlns:xbrli="http://www.xbrl.org/2003/instance"
        xmlns:ifrs-full="https://xbrl.ifrs.org/taxonomy/2024-03-27/ifrs-full"
        xmlns:dart="http://dart.fss.or.kr/taxonomy/2026-01-31/ifrs/dart"
        xmlns:iso4217="http://www.xbrl.org/2003/iso4217"
        xmlns:xbrldi="http://xbrl.org/2006/xbrldi"
        xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"
        xmlns:ext="urn:issuer">
        {context("own", "Separate")}{context("group", "Consolidated")}
        <xbrli:unit id="won"><xbrli:measure>iso4217:KRW</xbrli:measure></xbrli:unit>
        <xbrli:unit id="usd"><xbrli:measure>iso4217:USD</xbrli:measure></xbrli:unit>
        {facts}
    </xbrli:xbrl>""".encode()


def _read(payload: bytes) -> tuple[XbrlFact, ...]:
    return read_facts(
        payload, corp_code=CORP_CODE, period_end=PERIOD_END, basis="standalone", concepts=(CASH,)
    )


def test_evidence_preserves_raw_amounts_and_conflicts_within_the_requested_basis() -> None:
    raw = instance(
        fact("9007199254740993", decimals="-3")
        + fact("8") * 2
        + fact("0", context="group")
        + fact(
            "-13.45", name="dart:CashAndCashEquivalentsAtEndOfPeriodCf", unit="usd", decimals="2"
        )
        + fact("7", name="ifrs-full:Assets")
    )
    payload = archive({MEMBER: raw, MEMBER.replace(".xbrl", ".xsd"): b"<schema/>"})
    facts = read_facts(
        payload,
        corp_code=CORP_CODE,
        period_end=PERIOD_END,
        basis="standalone",
        concepts=(CASH, ENDING),
    )
    assert isinstance(facts, tuple)
    assert sorted((f.concept, f.amount, f.currency, f.decimals) for f in facts) == [
        (ENDING, Decimal("-13.45"), "USD", "2"),
        (CASH, Decimal("8"), "KRW", "0"),
        (CASH, Decimal("8"), "KRW", "0"),
        (CASH, Decimal("9007199254740993"), "KRW", "-3"),
    ]
    for item in facts:
        assert isinstance(item.amount, Decimal)
        assert item.context_id == "own"
        assert item.member == MEMBER
        assert item.instance_sha256 == sha256(raw).hexdigest()
    (group,) = read_facts(
        payload, corp_code=CORP_CODE, period_end=PERIOD_END, basis="consolidated", concepts=(CASH,)
    )
    assert (group.context_id, group.amount) == ("group", Decimal(0))


def test_qnames_resolve_through_namespace_bindings() -> None:
    raw = (
        instance(fact("4")).replace(b"xmlns:ifrs-full=", b"xmlns:f=").replace(b"ifrs-full:", b"f:")
    )
    (item,) = _read(archive({MEMBER: raw}))
    assert (item.concept, item.amount) == (CASH, Decimal("4"))


@pytest.mark.parametrize(
    ("original", "replacement"),
    [
        ("2026-09-30", "2025-09-30"),
        (
            "<xbrli:instant>2026-09-30</xbrli:instant>",
            "<xbrli:startDate>2026-01-01</xbrli:startDate><xbrli:endDate>2026-09-30</xbrli:endDate>",
        ),
        ("ifrs-full:SeparateMember", "ext:SeparateMember"),
        ("ifrs-full:ConsolidatedAndSeparateFinancialStatementsAxis", "ifrs-full:OtherAxis"),
        (
            "</xbrli:segment>",
            '<xbrldi:explicitMember dimension="ext:A">ext:Part</xbrldi:explicitMember>'
            "</xbrli:segment>",
        ),
        ("http://www.xbrl.org/2003/iso4217", "urn:false-currency"),
        (
            "<xbrli:measure>iso4217:KRW</xbrli:measure>",
            """<xbrli:divide><xbrli:unitNumerator><xbrli:measure>iso4217:KRW</xbrli:measure>
            </xbrli:unitNumerator><xbrli:unitDenominator><xbrli:measure>xbrli:shares</xbrli:measure>
            </xbrli:unitDenominator></xbrli:divide>""",
        ),
        ("ifrs-full:CashAndCashEquivalents", "ext:CashAndCashEquivalents"),
        ('decimals="0">4', 'xsi:nil="true">'),
    ],
)
def test_unmatched_or_nil_fact_is_absent(original: str, replacement: str) -> None:
    raw = instance(fact("4"))
    assert original.encode() in raw
    assert _read(archive({MEMBER: raw.replace(original.encode(), replacement.encode())})) == ()


VALID = instance(fact("4"))


@pytest.mark.parametrize(
    "payload",
    [
        pytest.param(b"invalid ZIP", id="invalid-zip"),
        pytest.param(archive({MEMBER.replace(CORP_CODE, "00000002"): VALID}), id="wrong-name"),
        pytest.param(archive({MEMBER.replace("2026-09-30", "2026-06-30"): VALID}), id="wrong-end"),
        pytest.param(archive({"../" + MEMBER: VALID}), id="unsafe-path"),
        pytest.param(archive({MEMBER: VALID, "other.xbrl": VALID}), id="multiple-instances"),
        pytest.param(archive({MEMBER: VALID[:-1]}), id="broken-xml"),
        pytest.param(archive({MEMBER: b"<!DOCTYPE xbrli:xbrl>" + VALID}), id="dtd"),
        pytest.param(archive({MEMBER: instance(fact("4"), corp_code="00000002")}), id="issuer"),
        pytest.param(archive({MEMBER: VALID.replace(b"ifrs/CIK", b"ifrs/other")}), id="scheme"),
        pytest.param(archive({MEMBER: instance(fact("NaN"))}), id="non-finite"),
        pytest.param(archive({MEMBER: instance(fact("-"))}), id="dash"),
    ],
)
def test_invalid_source_or_amount_is_rejected(payload: bytes) -> None:
    with pytest.raises(ValueError):
        _read(payload)
