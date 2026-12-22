"""Read recorded two-session answers for held companies. The answers are claims, not results."""

import hashlib
import re
from dataclasses import dataclass
from pathlib import Path

from dartness.subagent_handoff import RecordedSubagents, load_recorded_subagents
from scripts.cash_workbook_verification import read_cash_artifact

_NAME = re.compile(r"([0-9]{8})\.json")


@dataclass(frozen=True)
class AgentReviews:
    records: dict[str, RecordedSubagents]
    sha256: tuple[str, ...]


def load_agent_reviews(folders: tuple[Path, ...]) -> AgentReviews:
    """Load `{corp_code}.json` files; one session must not answer for two companies or roles."""
    records: dict[str, RecordedSubagents] = {}
    digests: list[str] = []
    sessions: set[tuple[str, str]] = set()
    for folder in folders:
        if folder.is_symlink() or not folder.is_dir():
            raise ValueError("cash_agent_review_directory_required")
        for path in sorted(folder.iterdir()):
            name = _NAME.fullmatch(path.name)
            if name is None or name[1] in records:
                raise ValueError("cash_agent_review_unexpected_or_duplicate")
            payload = read_cash_artifact(folder, path.name)
            record = load_recorded_subagents(payload.decode("utf-8"))
            used = {(run.provider, run.session_id) for run in (record.proposer, record.reviewer)}
            if len(used) != 2 or used & sessions:
                raise ValueError("cash_agent_review_session_reused")
            sessions |= used
            records[name[1]] = record
            digests.append(hashlib.sha256(name[1].encode() + b"\0" + payload).hexdigest())
    return AgentReviews(records, tuple(digests))
