from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from enum import Enum

from pydantic import BaseModel, ConfigDict, Field


class Severity(str, Enum):
    critical = "critical"
    high = "high"
    medium = "medium"
    low = "low"


SEVERITY_RANK = {Severity.critical: 0, Severity.high: 1, Severity.medium: 2, Severity.low: 3}


class Finding(BaseModel):
    model_config = ConfigDict(extra="ignore", str_strip_whitespace=True)

    agent: str = ""
    file: str
    line: int = Field(gt=0)
    severity: Severity
    category: str = Field(min_length=1, max_length=64)
    title: str = Field(min_length=1, max_length=120)
    explanation: str = Field(min_length=1, max_length=2000)
    suggestion: str | None = Field(default=None, max_length=2000)
    confidence: float = Field(ge=0, le=1)

    @property
    def fingerprint(self) -> str:
        """Stable identity used to avoid re-posting the same comment on every push.
        Excludes the line number so unrelated edits don't change identity."""
        key = f"{self.agent}|{self.file}|{self.category}|{self.title.lower()}"
        return hashlib.sha256(key.encode()).hexdigest()[:16]


@dataclass
class DiffLine:
    number: int
    text: str
    added: bool


@dataclass
class Hunk:
    lines: list[DiffLine] = field(default_factory=list)


@dataclass
class FileDiff:
    path: str
    hunks: list[Hunk]

    @property
    def added_lines(self) -> frozenset[int]:
        return frozenset(ln.number for h in self.hunks for ln in h.lines if ln.added)


@dataclass
class AggregateStats:
    received: int = 0
    low_confidence: int = 0
    off_diff: int = 0
    already_posted: int = 0
    duplicates: int = 0
    truncated: int = 0
    kept: list[Finding] = field(default_factory=list)


@dataclass
class ReviewReport:
    files_reviewed: int = 0
    chunks: int = 0
    redactions: int = 0
    agent_failures: list[str] = field(default_factory=list)
    stats: AggregateStats | None = None
    posted: bool = False
    skipped_reason: str | None = None
