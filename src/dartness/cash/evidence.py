"""Cash evidence data shapes and structural validation; no execution or IO."""

import re
from dataclasses import dataclass
from urllib.parse import urlsplit

from dartness.cash.contract import CashValue
from dartness.disclosures.viewer import viewer_parameters
from dartness.interpretation_records import AgentReceipt


@dataclass(frozen=True)
class CellSelection:
    account: int
    header: int
    value: int
    period: int
    unit: int

    def to_dict(self) -> dict[str, int]:
        return {
            "account": self.account,
            "header": self.header,
            "value": self.value,
            "period": self.period,
            "unit": self.unit,
        }


@dataclass(frozen=True)
class CellAudit:
    task_sha256: str
    selection: CellSelection | None
    reason: str
    runs: tuple[AgentReceipt, ...]

    def to_dict(self) -> dict[str, object]:
        return {
            "task_sha256": self.task_sha256,
            "selection": self.selection.to_dict() if self.selection else None,
            "reason": self.reason,
            "runs": [r.to_dict() for r in self.runs],
            "semantic_truth_guaranteed": False,
            "session_identity_origin": "executor_supplied_not_authenticated",
        }


@dataclass(frozen=True)
class CashViewerLink:
    url: str
    value: CashValue
    main_sha256: str
    section_sha256: str

    def __post_init__(self) -> None:
        params = viewer_parameters(self.url)
        if urlsplit(self.url).path != "/report/viewer.do":
            raise ValueError("table_viewer_url_required")
        if params["rcpNo"] != [self.value.evidence.receipt_number]:
            raise ValueError("viewer_receipt_mismatch")
        if any(
            not re.fullmatch(r"[0-9a-f]{64}", digest)
            for digest in (self.main_sha256, self.section_sha256)
        ):
            raise ValueError("viewer_response_hash_required")

    def to_dict(self) -> dict[str, object]:
        return {
            "status": "verified_table_section",
            "url": self.url,
            "main_response_sha256": self.main_sha256,
            "section_response_sha256": self.section_sha256,
            "verification": "same_receipt_company_basis_date_unit_amount",
        }
