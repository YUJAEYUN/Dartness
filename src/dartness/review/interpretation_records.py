"""Model execution receipt/audit data shapes, independent of selection or execution logic."""

from dataclasses import dataclass
from typing import Literal

type AgentRole = Literal["proposer", "reviewer"]


@dataclass(frozen=True)
class AgentReceipt:
    role: AgentRole
    session_id: str
    provider: str
    response_sha256: str
    outcome: str

    def to_dict(self) -> dict[str, str]:
        return {
            "role": self.role,
            "session_id": self.session_id,
            "provider": self.provider,
            "response_sha256": self.response_sha256,
            "outcome": self.outcome,
        }


@dataclass(frozen=True)
class InterpretationAudit:
    task_sha256: str
    selection: tuple[int, int] | None
    reason: str
    runs: tuple[AgentReceipt, ...]

    @property
    def status(self) -> str:
        return "grounded_selection" if self.selection is not None else "needs_review"

    def to_dict(self) -> dict[str, object]:
        return {
            "status": self.status,
            "task_sha256": self.task_sha256,
            "selection": list(self.selection) if self.selection else None,
            "reason": self.reason,
            "runs": [r.to_dict() for r in self.runs],
            "semantic_truth_guaranteed": False,
        }
