"""Retain the grid and source positions of an unchanged public filing excerpt."""

from hashlib import sha256
from pathlib import Path

from dartness.cash.extraction.source_cells import source_nodes

EXCERPT = Path(__file__).parent / "fixtures/cash/table-structure-2026/dongjin-credit-risk.xml"
EXCERPT_SHA256 = "3831f565cfa7a3db36bd1ebe388063bb1a4b9b0dd587d5a27365000fb75d9c53"


def test_public_two_level_header_keeps_columns_and_separate_unit() -> None:
    # 20261116000630.xml chars[162533:167284]. Coordinates and spans were read
    # from the raw XML before replay. The risk table is not the balance sheet.
    data = EXCERPT.read_bytes()
    assert sha256(data).hexdigest() == EXCERPT_SHA256
    by_start = {node.start: node for node in source_nodes(data.decode("utf-8"))}

    # Source range, text, and zero-based table/row/column followed by both spans.
    expected = [
        (170, 367, "(단위: 백만원)", (0, 0, 0, 1, 1)),
        (707, 795, "구분", (1, 0, 0, 2, 1)),
        (796, 886, "당분기말", (1, 0, 1, 1, 3)),
        (887, 976, "전기말", (1, 0, 4, 1, 3)),
        (1023, 1103, "차감전장부금액", (1, 1, 1, 1, 1)),
        (1183, 1269, "기말장부금액(최대노출액)", (1, 1, 3, 1, 1)),
        (1430, 1516, "기말장부금액(최대노출액)", (1, 1, 6, 1, 1)),
        (1581, 1653, "현금및현금성자산", (1, 2, 0, 1, 1)),
        (1790, 1860, "469,773", (1, 2, 3, 1, 1)),
        (1997, 2067, "371,912", (1, 2, 6, 1, 1)),
    ]
    for start, end, text, coordinates in expected:
        node = by_start[start]
        assert (node.end, node.text) == (end, text)
        assert (node.table, node.row, node.column, node.rowspan, node.colspan) == coordinates
