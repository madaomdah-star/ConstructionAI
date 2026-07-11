"""Enumerations shared across the domain."""

from __future__ import annotations

from enum import Enum


class MemberType(str, Enum):
    """Structural member categories the AI engine can detect."""

    BEAM = "beam"
    COLUMN = "column"
    SLAB = "slab"
    FOOTING = "footing"
    WALL = "wall"
    UNKNOWN = "unknown"


class SteelGrade(str, Enum):
    """Reinforcement steel grades (notation prefix used on drawings)."""

    MILD = "R"      # plain round mild steel
    HIGH = "T"      # deformed high-yield (a.k.a. H / Y on some standards)
    UNKNOWN = "?"


class BendShape(str, Enum):
    """Simplified bend geometry classification used before shape-code mapping."""

    STRAIGHT = "straight"
    L_BEND = "l_bend"          # single 90 deg bend
    U_BEND = "u_bend"          # two bends (stirrup leg / cranked)
    CLOSED_LINK = "closed_link"  # rectangular closed stirrup/tie
    HOOKED = "hooked"          # end hook(s)
    UNKNOWN = "unknown"


class JobStatus(str, Enum):
    """Lifecycle states of a processing job."""

    PENDING = "pending"
    QUEUED = "queued"
    PROCESSING = "processing"
    COMPLETED = "completed"
    FAILED = "failed"


class ExportFormat(str, Enum):
    """Supported BBS/report export formats."""

    JSON = "json"
    CSV = "csv"
    EXCEL = "excel"
    PDF = "pdf"


class Severity(str, Enum):
    """Severity of an engineering validation finding."""

    INFO = "info"
    WARNING = "warning"
    ERROR = "error"
