"""Findings and checks.

A Finding is never just "Warning": it must state what was expected, what
was found, why it matters, what is affected, whether the software can
resolve it, whether a human must review it, and whether AI reliability is
affected (EXPLAIN UNCERTAINTY rule).  The constructor enforces this.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any

from .statuses import Severity, StageStatus


@dataclass
class Finding:
    stage: str
    severity: Severity
    code: str                     # stable machine code e.g. XREF_MISSING
    message: str                  # plain-language user message
    expected: str
    found: str
    why_it_matters: str
    affected: dict[str, Any]      # drawing / handle / layer / layout ...
    auto_resolvable: bool
    requires_review: bool
    affects_ai_reliability: bool
    technical: str | None = None  # full technical detail / traceback

    def __post_init__(self) -> None:
        for name in ("message", "expected", "found", "why_it_matters"):
            if not str(getattr(self, name) or "").strip():
                raise ValueError(f"Finding.{name} must be explained (code={self.code})")
        if isinstance(self.severity, str):
            self.severity = Severity(self.severity)

    def to_dict(self) -> dict:
        d = asdict(self)
        d["severity"] = self.severity.value
        return d


@dataclass
class Check:
    name: str
    status: StageStatus
    expected: Any = None
    found: Any = None
    detail: str = ""

    def to_dict(self) -> dict:
        return {"name": self.name, "status": self.status.value,
                "expected": self.expected, "found": self.found, "detail": self.detail}


@dataclass
class StageResult:
    stage: str
    status: StageStatus = StageStatus.PENDING
    checks: list[Check] = field(default_factory=list)
    findings: list[Finding] = field(default_factory=list)
    metrics: dict[str, Any] = field(default_factory=dict)

    def add(self, check: Check) -> Check:
        self.checks.append(check)
        return check

    def finding(self, **kw) -> Finding:
        f = Finding(stage=self.stage, **kw)
        self.findings.append(f)
        return f

    def resolve(self) -> StageStatus:
        """Derive status from checks and findings (never optimistic)."""
        from .statuses import worst
        statuses = [c.status for c in self.checks]
        for f in self.findings:
            if f.severity == Severity.CRITICAL:
                statuses.append(StageStatus.FAILED)
            elif f.severity == Severity.ERROR:
                statuses.append(StageStatus.INCOMPLETE if not f.requires_review
                                else StageStatus.REQUIRES_REVIEW)
            elif f.severity == Severity.WARNING:
                statuses.append(StageStatus.REQUIRES_REVIEW if f.requires_review
                                else StageStatus.VERIFIED_WITH_WARNINGS)
        if not statuses:
            # no checks executed is not evidence of success
            self.status = StageStatus.INCOMPLETE
        else:
            self.status = worst(statuses)
        return self.status

    def to_dict(self) -> dict:
        return {"stage": self.stage, "status": self.status.value,
                "checks": [c.to_dict() for c in self.checks],
                "findings": [f.to_dict() for f in self.findings],
                "metrics": self.metrics}
