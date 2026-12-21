"""Read monetary facts from one saved DART XBRL instance without resolving external links."""

import re
from collections import defaultdict
from collections.abc import Collection, Mapping
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from hashlib import sha256
from xml.etree import ElementTree as ET

from dartness.disclosures.responses import CollectionError, read_archive
from dartness.disclosures.types import FinancialBasis

_MAX_BYTES = 32 * 1024 * 1024
_XBRL = "{http://www.xbrl.org/2003/instance}"
_EXPLICIT = "{http://xbrl.org/2006/xbrldi}explicitMember"
_NIL = "{http://www.w3.org/2001/XMLSchema-instance}nil"
_CIK = "http://dart.fss.or.kr/ifrs/CIK"
_ISO = "http://www.xbrl.org/2003/iso4217"
_TAXONOMIES = {
    "https://xbrl.ifrs.org/taxonomy/2024-03-27/ifrs-full": "ifrs-full",
    "http://xbrl.ifrs.org/taxonomy/2021-03-24/ifrs-full": "ifrs-full",
    "http://dart.fss.or.kr/taxonomy/2026-01-31/ifrs/dart": "dart",
    "http://dart.fss.or.kr/taxonomy/2024-06-30/ifrs/dart": "dart",
}


@dataclass(frozen=True)
class XbrlFact:
    concept: str
    amount: Decimal
    currency: str
    decimals: str
    context_id: str
    member: str
    instance_sha256: str


class _InstanceBuilder(ET.TreeBuilder):
    """Expand QName values while their local namespace bindings are still in scope."""

    def __init__(self) -> None:
        super().__init__()
        self.bindings: dict[str, list[str]] = defaultdict(list)

    def doctype(self, name: str, pubid: str | None, system: str | None) -> None:
        raise ValueError("unsafe_xbrl_xml")

    def start_ns(self, prefix: str, uri: str) -> None:
        self.bindings[prefix].append(uri)

    def end_ns(self, prefix: str) -> None:
        self.bindings[prefix].pop()

    def _expand(self, value: str) -> str:
        prefix, _, local = value.strip().rpartition(":")
        if not self.bindings.get(prefix):
            return ""
        return f"{{{self.bindings[prefix][-1]}}}{local}"

    def end(self, tag: str) -> ET.Element:
        node = super().end(tag)
        if tag == _EXPLICIT:
            node.set("dimension", self._expand(node.get("dimension", "")))
        if tag in (_EXPLICIT, _XBRL + "measure"):
            node.text = self._expand(node.text or "")
        return node


def _instance(payload: bytes, member: str) -> bytes:
    if len(payload) > _MAX_BYTES or not payload.startswith(b"PK\x03\x04"):
        raise ValueError("invalid_xbrl_archive")
    try:
        files = read_archive(payload)
    except (CollectionError, OSError) as exc:
        raise ValueError("invalid_xbrl_archive") from exc
    if any(re.search(r"[/\\:]", name) or name in {".", ".."} for name in files):
        raise ValueError("unsafe_xbrl_path")
    if [name for name in files if name.lower().endswith(".xbrl")] != [member]:
        raise ValueError("unexpected_xbrl_instance")
    raw = files[member]
    if len(raw) > _MAX_BYTES or b"\x00" in raw:
        raise ValueError("invalid_xbrl_xml")
    return raw


def _parse(raw: bytes) -> ET.Element:
    try:
        root = ET.fromstring(raw, ET.XMLParser(target=_InstanceBuilder(), encoding="utf-8"))
    except ET.ParseError as exc:
        raise ValueError("invalid_xbrl_xml") from exc
    if root.tag != _XBRL + "xbrl":
        raise ValueError("invalid_xbrl_root")
    ids = [node.get("id", "") for node in root if node.tag in (_XBRL + "context", _XBRL + "unit")]
    if len(ids) != len(set(ids)) or any(not key or re.search(r"\s", key) for key in ids):
        raise ValueError("ambiguous_xbrl_id")
    return root


def _matches_basis(context: ET.Element, corp_code: str, member: str) -> bool:
    entities = context.findall(_XBRL + "entity")
    identifiers = context.findall(f"{_XBRL}entity/{_XBRL}identifier")
    if (
        len(entities) != 1
        or len(identifiers) != 1
        or identifiers[0].get("scheme") != _CIK
        or len(identifiers[0])
        or (identifiers[0].text or "").strip() != corp_code
    ):
        raise ValueError("invalid_xbrl_issuer")
    segment = entities[0].find(_XBRL + "segment")
    if len(context) != 2 or len(entities[0]) != 2 or segment is None or len(segment) != 1:
        return False
    axis = segment[0]
    return (
        axis.tag == _EXPLICIT
        and not len(axis)
        and any(
            axis.get("dimension") == f"{{{uri}}}ConsolidatedAndSeparateFinancialStatementsAxis"
            and axis.text == f"{{{uri}}}{member}"
            for uri, name in _TAXONOMIES.items()
            if name == "ifrs-full"
        )
    )


def _matches_period(context: ET.Element, start: date | None, end: date) -> bool:
    period = context.find(_XBRL + "period")
    if period is None or any(len(node) for node in period):
        return False
    dates = [(node.tag, (node.text or "").strip()) for node in period]
    if start is None:
        return dates == [(_XBRL + "instant", end.isoformat())]
    return dates == [(_XBRL + "startDate", start.isoformat()), (_XBRL + "endDate", end.isoformat())]


def _currencies(root: ET.Element) -> dict[str, str]:
    currencies = {}
    for unit in root.findall(_XBRL + "unit"):
        if len(unit) != 1 or unit[0].tag != _XBRL + "measure" or len(unit[0]):
            continue
        code = (unit[0].text or "").removeprefix(f"{{{_ISO}}}")
        if re.fullmatch("[A-Z]{3}", code):
            currencies[unit.attrib["id"]] = code
    return currencies


def _amount(node: ET.Element) -> Decimal:
    value = (node.text or "").strip()
    if len(node) or not re.fullmatch(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)", value):
        raise ValueError("invalid_xbrl_amount")
    if "precision" in node.attrib or not re.fullmatch(r"INF|[+-]?[0-9]+", node.get("decimals", "")):
        raise ValueError("invalid_xbrl_decimals")
    return Decimal(value)


def read_facts(
    payload: bytes,
    *,
    corp_code: str,
    period_end: date,
    basis: FinancialBasis,
    concepts: Collection[str],
    period_start: date | None = None,
) -> tuple[XbrlFact, ...]:
    """Return every matching instant fact, or only exact durations when a start is given."""
    return read_fact_groups(
        payload,
        corp_code=corp_code,
        period_end=period_end,
        basis=basis,
        concepts_by_start={period_start: concepts},
    )


def _usable_fact(node: ET.Element, currencies: dict[str, str]) -> bool:
    return node.get("unitRef") in currencies and node.get(_NIL, "false").strip() in ("0", "false")


def read_fact_groups(
    payload: bytes,
    *,
    corp_code: str,
    period_end: date,
    basis: FinancialBasis,
    concepts_by_start: Mapping[date | None, Collection[str]],
    strict_concepts: Collection[str] = (),
) -> tuple[XbrlFact, ...]:
    """Read multiple exact periods from one instance. None requests instant facts."""
    if not re.fullmatch("[0-9]{8}", corp_code) or any(
        start and start > period_end for start in concepts_by_start
    ):
        raise ValueError("invalid_xbrl_query")
    if basis not in ("standalone", "individual", "separate", "consolidated"):
        raise ValueError("invalid_xbrl_basis")
    basis_member = "ConsolidatedMember" if basis == "consolidated" else "SeparateMember"
    member = f"entity{corp_code}_{period_end}.xbrl"
    raw = _instance(payload, member)
    root = _parse(raw)
    digest = sha256(raw).hexdigest()
    contexts = [
        node
        for node in root.findall(_XBRL + "context")
        if _matches_basis(node, corp_code, basis_member)
    ]
    currencies = _currencies(root)
    facts: list[XbrlFact] = []
    for start, concepts in concepts_by_start.items():
        ids = {node.attrib["id"] for node in contexts if _matches_period(node, start, period_end)}
        tags = _concept_tags(concepts)
        candidates = (node for node in root if node.tag in tags and node.get("contextRef") in ids)
        for node in candidates:
            concept = tags[node.tag]
            if not _usable_fact(node, currencies):
                if concept in strict_concepts:
                    raise ValueError("unusable_xbrl_fact")
                continue
            facts.append(
                XbrlFact(
                    concept,
                    _amount(node),
                    currencies[node.attrib["unitRef"]],
                    node.attrib["decimals"],
                    node.attrib["contextRef"],
                    member,
                    digest,
                )
            )
    return tuple(facts)


def _concept_tags(concepts: Collection[str]) -> dict[str, str]:
    return {
        f"{{{uri}}}{concept.removeprefix(prefix + '_')}": concept
        for concept in concepts
        for uri, prefix in _TAXONOMIES.items()
        if concept.startswith(prefix + "_")
    }
