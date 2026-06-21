"""Turns the check results into a score and prints them, as text or JSON."""
from __future__ import annotations

import json
import os
import sys
from dataclasses import dataclass
from typing import Dict, List, Optional, TextIO

from .models import FileReport, Status


@dataclass
class Summary:
    files: int
    total: int
    ok: int
    broken: int
    corrupt: int
    external: int
    score: float
    grade: str

    @property
    def failures(self) -> int:
        return self.broken + self.corrupt


def grade_for(score: float) -> str:
    if score >= 95:
        return "A"
    if score >= 85:
        return "B"
    if score >= 70:
        return "C"
    if score >= 50:
        return "D"
    return "F"


def summarize(reports: List[FileReport]) -> Summary:
    counts: Dict[Status, int] = {s: 0 for s in Status}
    for report in reports:
        for r in report.results:
            counts[r.status] += 1
    total = sum(counts.values())
    checkable = total - counts[Status.EXTERNAL]
    score = round(100.0 * counts[Status.OK] / checkable, 1) if checkable else 100.0
    return Summary(
        files=len(reports),
        total=total,
        ok=counts[Status.OK],
        broken=counts[Status.BROKEN],
        corrupt=counts[Status.CORRUPT],
        external=counts[Status.EXTERNAL],
        score=score,
        grade=grade_for(score),
    )


class _C:
    RESET = "\033[0m"
    BOLD = "\033[1m"
    DIM = "\033[2m"
    RED = "\033[31m"
    GREEN = "\033[32m"
    YELLOW = "\033[33m"
    CYAN = "\033[36m"
    GREY = "\033[90m"


_STATUS_STYLE = {
    Status.OK: ("OK", _C.GREEN, "✓"),
    Status.BROKEN: ("BROKEN", _C.RED, "✗"),
    Status.CORRUPT: ("CORRUPT", _C.YELLOW, "⚠"),
    Status.EXTERNAL: ("SKIP", _C.GREY, "•"),
}


class _Painter:
    def __init__(self, enabled: bool) -> None:
        self.enabled = enabled

    def __call__(self, text: str, *styles: str) -> str:
        if not self.enabled or not styles:
            return text
        return "".join(styles) + text + _C.RESET


def _use_color(no_color: bool, stream: TextIO) -> bool:
    if no_color or os.environ.get("NO_COLOR"):
        return False
    return bool(getattr(stream, "isatty", lambda: False)())


def render_text(
    reports: List[FileReport],
    summary: Summary,
    *,
    no_color: bool = False,
    quiet: bool = False,
    verbose: bool = False,
    stream: Optional[TextIO] = None,
) -> None:
    stream = stream if stream is not None else sys.stdout
    paint = _Painter(_use_color(no_color, stream))
    out = stream.write

    out(paint("Link Sentinel", _C.BOLD, _C.CYAN) + paint(" — Markdown Link Health\n", _C.BOLD))
    out(paint("─" * 60 + "\n", _C.GREY))

    if not quiet:
        for report in reports:
            shown = [r for r in report.results
                     if verbose or r.status.is_failure or report.error]
            if report.error:
                out("\n" + paint(report.file, _C.BOLD) + "\n")
                out("  " + paint("✗ " + report.error, _C.RED) + "\n")
                continue
            if not shown:
                continue
            out("\n" + paint(report.file, _C.BOLD))
            out(paint("  ({:.1f}%)\n".format(report.score),
                      _C.GREY if report.score == 100 else _C.YELLOW))
            for r in sorted(shown, key=lambda x: (x.line, x.col)):
                label, color, glyph = _STATUS_STYLE[r.status]
                loc = paint("{}:{}".format(r.line, r.col).ljust(7), _C.GREY)
                tag = paint("{} {}".format(glyph, label).ljust(10), color)
                target = paint(r.target, _C.CYAN)
                line = "  {} {} {}".format(loc, tag, target)
                if r.reason:
                    line += paint("  — {}".format(r.reason), _C.DIM)
                out(line + "\n")

    out("\n" + paint("─" * 60 + "\n", _C.GREY))
    _render_summary(out, paint, summary)


def _render_summary(out, paint, summary: Summary) -> None:
    grade_color = (_C.GREEN if summary.grade in ("A", "B")
                   else _C.YELLOW if summary.grade == "C" else _C.RED)
    out(paint("Health score: ", _C.BOLD)
        + paint("{:.1f}%".format(summary.score), _C.BOLD, grade_color)
        + paint("  (grade {})\n".format(summary.grade), grade_color))
    out("  {} files · {} references checked\n".format(summary.files, summary.total))
    out("  " + paint("✓ {} ok".format(summary.ok), _C.GREEN))
    out("   " + paint("✗ {} broken".format(summary.broken),
                      _C.RED if summary.broken else _C.GREY))
    out("   " + paint("⚠ {} corrupt".format(summary.corrupt),
                      _C.YELLOW if summary.corrupt else _C.GREY))
    out("   " + paint("• {} external/skipped".format(summary.external), _C.GREY))
    out("\n")
    if summary.failures == 0:
        out(paint("\nNo broken links or corrupt media found. \n", _C.GREEN, _C.BOLD))
    else:
        out(paint("\n{} problem(s) need attention.\n".format(summary.failures),
                  _C.RED, _C.BOLD))


def render_json(reports: List[FileReport], summary: Summary,
                stream: Optional[TextIO] = None) -> None:
    stream = stream if stream is not None else sys.stdout
    payload = {
        "tool": "linksentinel",
        "version": "0.1.0",
        "summary": {
            "files": summary.files,
            "references": summary.total,
            "ok": summary.ok,
            "broken": summary.broken,
            "corrupt": summary.corrupt,
            "external": summary.external,
            "score": summary.score,
            "grade": summary.grade,
        },
        "files": [
            {
                "file": report.file,
                "score": report.score,
                "error": report.error,
                "results": [r.to_dict() for r in report.results],
            }
            for report in reports
        ],
    }
    json.dump(payload, stream, indent=2)
    stream.write("\n")
