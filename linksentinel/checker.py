"""Walks the markdown files and validates every link/media reference.
Resolves against the filesystem, with optional network checks for external URLs."""
from __future__ import annotations

import fnmatch
import re
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple
from urllib.parse import unquote

from .anchors import anchor_matches, extract_anchors
from .media import validate_media
from .models import CheckResult, FileReport, RefKind, Reference, Status
from .parser import parse

MARKDOWN_EXTS = {".md", ".markdown", ".mdown", ".mkd"}
DEFAULT_IGNORES = {".git", ".hg", ".svn", "node_modules", ".venv", "venv",
                   "__pycache__", ".tox", ".mypy_cache", "site-packages"}
_SCHEME_RE = re.compile(r"^[a-zA-Z][a-zA-Z0-9+.\-]*:")
_EMAIL_RE = re.compile(r"^[^\s@/]+@[^\s@/]+\.[^\s@/]+$")
_NETWORK_SCHEMES = ("http://", "https://")
_USER_AGENT = "LinkSentinel/0.1"
_PENDING = "__linksentinel_pending__"  # marks an external URL waiting on its network check


class Checker:
    def __init__(
        self,
        root: Path,
        *,
        check_external: bool = False,
        timeout: float = 5.0,
        validate_anchors: bool = True,
        check_media: bool = True,
        excludes: Optional[List[str]] = None,
        workers: int = 8,
    ) -> None:
        self.root = root.resolve()
        self.check_external = check_external
        self.timeout = timeout
        self.validate_anchors = validate_anchors
        self.check_media = check_media
        self.excludes = excludes or []
        self.workers = max(1, workers)
        self._anchor_cache: Dict[Path, Set[str]] = {}

    def _excluded(self, path: Path) -> bool:
        if path.name in DEFAULT_IGNORES:
            return True
        rel = str(path)
        try:
            rel = str(path.relative_to(self.root))
        except ValueError:
            pass
        return any(fnmatch.fnmatch(rel, pat) or fnmatch.fnmatch(path.name, pat)
                   for pat in self.excludes)

    def discover(self, paths: List[Path]) -> List[Path]:
        found: List[Path] = []
        seen: Set[Path] = set()
        for given in paths:
            p = given.resolve()
            if p.is_file():
                if p.suffix.lower() in MARKDOWN_EXTS and p not in seen:
                    seen.add(p)
                    found.append(p)
            elif p.is_dir():
                for child in sorted(p.rglob("*")):
                    if any(self._excluded(part) for part in [child, *child.parents]):
                        continue
                    if child.is_file() and child.suffix.lower() in MARKDOWN_EXTS and child not in seen:
                        seen.add(child)
                        found.append(child)
        return found

    def _anchors_for(self, path: Path) -> Set[str]:
        if path not in self._anchor_cache:
            try:
                self._anchor_cache[path] = extract_anchors(path.read_text(encoding="utf-8", errors="replace"))
            except OSError:
                self._anchor_cache[path] = set()
        return self._anchor_cache[path]

    def _resolve_local(self, md_file: Path, target: str) -> Tuple[Status, str, Optional[str]]:
        path_part, _, fragment = target.partition("#")
        path_part = path_part.strip()

        # bare "#section" -> anchor in the current file
        if not path_part:
            if not fragment:
                return Status.BROKEN, "empty link target", None
            if not self.validate_anchors:
                return Status.OK, "", str(md_file)
            if anchor_matches(fragment, self._anchors_for(md_file)):
                return Status.OK, "", str(md_file)
            return Status.BROKEN, "anchor '#{}' not found in this file".format(fragment), None

        decoded = unquote(path_part)
        if decoded.startswith("/"):
            candidate = (self.root / decoded.lstrip("/")).resolve()
        else:
            candidate = (md_file.parent / decoded).resolve()

        if not candidate.exists():
            return Status.BROKEN, "file not found: {}".format(decoded), str(candidate)

        if candidate.is_dir():
            return Status.OK, "", str(candidate)

        if self.check_media and candidate.suffix.lower().lstrip(".") and _looks_like_media(candidate):
            reason = validate_media(candidate)
            if reason:
                return Status.CORRUPT, reason, str(candidate)

        # link points at another markdown file with an #anchor
        if fragment and candidate.suffix.lower() in MARKDOWN_EXTS:
            if not self.validate_anchors:
                return Status.OK, "", str(candidate)
            if anchor_matches(fragment, self._anchors_for(candidate)):
                return Status.OK, "", str(candidate)
            return (Status.BROKEN,
                    "anchor '#{}' not found in {}".format(fragment, candidate.name),
                    str(candidate))

        return Status.OK, "", str(candidate)

    def _classify(self, md_file: Path, ref: Reference) -> CheckResult:
        target = ref.target.strip()

        def result(status: Status, reason: str = "", resolved: Optional[str] = None) -> CheckResult:
            return CheckResult(
                file=str(md_file), line=ref.line, col=ref.col, target=ref.target,
                text=ref.text, kind=ref.kind.value, is_media=ref.is_media,
                status=status, reason=reason, resolved=resolved,
            )

        if not target:
            return result(Status.BROKEN, "empty link target")

        if target.startswith("#"):
            status, reason, resolved = self._resolve_local(md_file, target)
            return result(status, reason, resolved)

        if target.startswith("//"):
            return result(Status.EXTERNAL, "protocol-relative URL (not checked)")

        scheme = _SCHEME_RE.match(target)
        if scheme:
            lowered = target.lower()
            if lowered.startswith(_NETWORK_SCHEMES):
                if self.check_external:
                    return result(Status.EXTERNAL, _PENDING)  # checked later, in parallel
                return result(Status.EXTERNAL, "external URL (not checked)")
            return result(Status.EXTERNAL, "{} link (not checked)".format(scheme.group().rstrip(":")))

        if _EMAIL_RE.match(target):
            return result(Status.EXTERNAL, "email address (not checked)")

        status, reason, resolved = self._resolve_local(md_file, target)
        return result(status, reason, resolved)

    def _check_usages(self, md_file: Path, parse_result) -> List[CheckResult]:
        out: List[CheckResult] = []
        for usage in parse_result.usages:
            if usage.label in parse_result.definitions:
                continue
            out.append(CheckResult(
                file=str(md_file), line=usage.line, col=usage.col,
                target="[{}]".format(usage.raw_label), text=usage.text,
                kind=RefKind.REF_USAGE.value, is_media=False,
                status=Status.BROKEN,
                reason="reference '[{}]' has no matching definition".format(usage.raw_label),
            ))
        return out

    def run(self, paths: List[Path]) -> List[FileReport]:
        files = self.discover(paths)
        reports: List[FileReport] = []

        for md_file in files:
            report = FileReport(file=str(md_file))
            try:
                text = md_file.read_text(encoding="utf-8", errors="replace")
            except OSError as exc:
                report.error = "could not read file: {}".format(exc)
                reports.append(report)
                continue

            parsed = parse(text)
            for ref in parsed.references:
                report.results.append(self._classify(md_file, ref))
            report.results.extend(self._check_usages(md_file, parsed))
            reports.append(report)

        if self.check_external:
            self._resolve_external(reports)
        return reports

    def _resolve_external(self, reports: List[FileReport]) -> None:
        # run the deferred network checks concurrently, one fetch per unique url
        pending = [r for report in reports for r in report.results
                   if r.status is Status.EXTERNAL and r.reason is _PENDING]
        if not pending:
            return
        unique = {r.target for r in pending}
        with ThreadPoolExecutor(max_workers=min(self.workers, len(unique))) as pool:
            verdicts = dict(zip(unique, pool.map(
                lambda u: _check_url(u, self.timeout), unique)))
        for r in pending:
            r.status, r.reason = verdicts[r.target]


def _looks_like_media(path: Path) -> bool:
    from .parser import MEDIA_EXTS
    return path.suffix.lower().lstrip(".") in MEDIA_EXTS


def _check_url(url: str, timeout: float) -> Tuple[Status, str]:
    # try HEAD first, fall back to GET for servers that reject it
    for method in ("HEAD", "GET"):
        req = urllib.request.Request(url, method=method, headers={"User-Agent": _USER_AGENT})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                code = getattr(resp, "status", resp.getcode())
                if code and code < 400:
                    return Status.OK, ""
                return Status.BROKEN, "HTTP {}".format(code)
        except urllib.error.HTTPError as exc:
            if method == "HEAD" and exc.code in (403, 405, 501):
                continue
            if exc.code < 400:
                return Status.OK, ""
            return Status.BROKEN, "HTTP {}".format(exc.code)
        except urllib.error.URLError as exc:
            return Status.BROKEN, "unreachable ({})".format(getattr(exc, "reason", exc))
        except Exception as exc:
            return Status.BROKEN, "error ({})".format(exc)
    return Status.BROKEN, "request failed"
