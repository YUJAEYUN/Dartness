"""Synthetic OpenDART records. A missing stock field cannot exclude a candidate."""

import pytest

from dartness.companies.universe import collect_universe
from dartness.disclosures.responses import CollectionError
from tests.companies.test_listed_universe import (
    EXECUTED,
    NOW,
    REGISTRATIONS,
    FakeDart,
    archive,
)


@pytest.mark.parametrize(
    "stock",
    [
        "400004</stock_code><stock_code>400004",
        " </stock_code><stock_code>400004",
        "<value>400004</value>",
    ],
)
def test_duplicate_or_nested_registry_fields_are_not_an_empty_stock(stock: str) -> None:
    source = FakeDart()
    source.registry = archive([*REGISTRATIONS, ("00000004", stock, "20261124")])
    source.profiles["00000004"] = b'{"status":"000","corp_cls":"E"}'
    with pytest.raises(CollectionError, match="invalid_registry_field"):
        collect_universe(EXECUTED, max_requests=5, fetch=source, clock=lambda: NOW)
    assert source.calls == [("corpCode.xml", {})]


def test_missing_stock_tag_differs_from_an_explicitly_empty_stock() -> None:
    from tests.disclosures.test_dart_collect import archive as zip_bytes

    source = FakeDart()
    xml = "".join(
        f"<list><corp_code>{code}</corp_code><stock_code>{stock}</stock_code>"
        f"<modify_date>{day}</modify_date></list>"
        for code, stock, day in REGISTRATIONS
    )
    for field in ("<stock_code/>", "<stock_code> </stock_code>", ""):
        row = f"<list><corp_code>00000004</corp_code>{field}</list>"
        source.registry = zip_bytes({"CORPCODE.xml": f"<result>{xml}{row}</result>".encode()})
        if field:
            snapshot = collect_universe(EXECUTED, max_requests=4, fetch=source, clock=lambda: NOW)
            assert len(snapshot.companies) == 3
        else:
            with pytest.raises(CollectionError, match="invalid_registry_field"):
                collect_universe(EXECUTED, max_requests=4, fetch=source, clock=lambda: NOW)


def test_ambiguous_profile_cannot_exclude_a_listed_corporation() -> None:
    source = FakeDart()
    source.registry = archive([*REGISTRATIONS, ("00000004", "400004", "20261124")])
    source.profiles["00000004"] = b'{"status":"000","corp_cls":"Y","corp_cls":"E"}'
    with pytest.raises(CollectionError, match="invalid_company_json"):
        collect_universe(EXECUTED, max_requests=5, fetch=source, clock=lambda: NOW)
