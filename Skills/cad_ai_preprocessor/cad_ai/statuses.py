"""Shared status and severity model.

Every stage in the pipeline resolves to exactly one StageStatus and every
finding carries a Severity.  Nothing may be skipped silently.
"""
from __future__ import annotations

from enum import Enum


class StageStatus(str, Enum):
    PENDING = "PENDING"
    RUNNING = "RUNNING"
    VERIFIED = "VERIFIED"
    VERIFIED_WITH_WARNINGS = "VERIFIED_WITH_WARNINGS"
    INCOMPLETE = "INCOMPLETE"
    FAILED = "FAILED"
    REQUIRES_REVIEW = "REQUIRES_REVIEW"

    @property
    def is_terminal_ok(self) -> bool:
        return self in (StageStatus.VERIFIED, StageStatus.VERIFIED_WITH_WARNINGS)


class Severity(str, Enum):
    INFO = "INFO"
    WARNING = "WARNING"
    ERROR = "ERROR"
    CRITICAL = "CRITICAL"


# Ranking used to aggregate outcomes.
_STATUS_RANK = {
    StageStatus.PENDING: 0,
    StageStatus.RUNNING: 0,
    StageStatus.VERIFIED: 1,
    StageStatus.VERIFIED_WITH_WARNINGS: 2,
    StageStatus.REQUIRES_REVIEW: 3,
    StageStatus.INCOMPLETE: 4,
    StageStatus.FAILED: 5,
}


def worst(statuses: list[StageStatus]) -> StageStatus:
    """Return the most severe status from a collection."""
    if not statuses:
        return StageStatus.FAILED
    return max(statuses, key=lambda s: _STATUS_RANK[s])
