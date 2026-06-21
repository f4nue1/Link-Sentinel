"""Data classes shared across the package: references, usages and results."""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Dict, List, Optional


class Status(str, Enum):
    OK = "ok"
    BROKEN = "broken"
    CORRUPT = "corrupt"
    EXTERNAL = "external"  # external url that wasn't checked over the network

    @property
    def is_failure(self) -> bool:
        return self in (Status.BROKEN, Status.CORRUPT)


class RefKind(str, Enum):
    INLINE_LINK = "inline-link"
    INLINE_IMAGE = "inline-image"
    AUTOLINK = "autolink"
    REF_DEFINITION = "ref-definition"
    HTML_LINK = "html-link"
    HTML_IMAGE = "html-image"
    REF_USAGE = "ref-usage"


@dataclass
class Reference:
    """A single link or media reference found in a file."""

    target: str
    line: int
    col: int
    kind: RefKind
    text: str = ""
    is_media: bool = False


@dataclass
class Usage:
    """A reference-style usage like [text][label] whose label must resolve."""

    label: str  # normalized
    raw_label: str
    line: int
    col: int
    text: str


@dataclass
class ParseResult:
    references: List[Reference] = field(default_factory=list)
    definitions: Dict[str, str] = field(default_factory=dict)
    usages: List[Usage] = field(default_factory=list)


@dataclass
class CheckResult:
    """The verdict for one reference, ready to print or serialize."""

    file: str
    line: int
    col: int
    target: str
    text: str
    kind: str
    is_media: bool
    status: Status
    reason: str = ""
    resolved: Optional[str] = None

    def to_dict(self) -> dict:
        return {
            "line": self.line,
            "col": self.col,
            "target": self.target,
            "text": self.text,
            "kind": self.kind,
            "is_media": self.is_media,
            "status": self.status.value,
            "reason": self.reason,
            "resolved": self.resolved,
        }


@dataclass
class FileReport:
    """All results for one file plus its derived score (external refs excluded)."""

    file: str
    results: List[CheckResult] = field(default_factory=list)
    error: Optional[str] = None

    @property
    def checkable(self) -> List[CheckResult]:
        return [r for r in self.results if r.status is not Status.EXTERNAL]

    @property
    def healthy(self) -> int:
        return sum(1 for r in self.checkable if r.status is Status.OK)

    @property
    def failures(self) -> List[CheckResult]:
        return [r for r in self.results if r.status.is_failure]

    @property
    def score(self) -> float:
        denom = len(self.checkable)
        if denom == 0:
            return 100.0
        return round(100.0 * self.healthy / denom, 1)
