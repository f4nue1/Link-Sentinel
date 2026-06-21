"""LinkSentinel - a markdown link and media health checker.
Crawls local docs for broken links and corrupt media and reports a health score."""
from .checker import Checker
from .models import CheckResult, FileReport, RefKind, Reference, Status
from .parser import parse
from .report import Summary, summarize

__version__ = "0.1.0"

__all__ = [
    "Checker",
    "CheckResult",
    "FileReport",
    "RefKind",
    "Reference",
    "Status",
    "Summary",
    "parse",
    "summarize",
    "__version__",
]
