"""Command-line interface for LinkSentinel."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import List, Optional, Sequence

from .checker import Checker
from .report import render_json, render_text, summarize

__version__ = "0.1.0"


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="linksentinel",
        description="Crawl local markdown docs for broken links and corrupt media, "
                    "and report a health score.",
    )
    p.add_argument("paths", nargs="*", default=["."], metavar="PATH",
                   help="markdown files or directories to scan (default: current dir)")
    p.add_argument("--check-external", action="store_true",
                   help="validate http(s) links over the network (slower, needs connectivity)")
    p.add_argument("--timeout", type=float, default=5.0, metavar="SECS",
                   help="per-request timeout for external checks (default: 5)")
    p.add_argument("--workers", type=int, default=8, metavar="N",
                   help="concurrent workers for external checks (default: 8)")
    p.add_argument("--no-anchors", action="store_true",
                   help="do not validate '#fragment' heading anchors")
    p.add_argument("--no-media", action="store_true",
                   help="do not validate media files for corruption")
    p.add_argument("--exclude", action="append", default=[], metavar="GLOB",
                   help="glob of paths to exclude (repeatable)")
    p.add_argument("--format", choices=["text", "json"], default="text",
                   help="output format (default: text)")
    p.add_argument("--json", dest="as_json", action="store_true",
                   help="shorthand for --format json")
    p.add_argument("--no-color", action="store_true", help="disable ANSI colors")
    p.add_argument("-q", "--quiet", action="store_true",
                   help="only print the summary, not per-file findings")
    p.add_argument("-v", "--verbose", action="store_true",
                   help="also list healthy references")
    p.add_argument("--fail-under", type=float, default=None, metavar="SCORE",
                   help="exit non-zero if the health score is below SCORE "
                        "(default: exit non-zero on any broken/corrupt reference)")
    p.add_argument("--version", action="version", version="%(prog)s " + __version__)
    return p


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    paths: List[Path] = [Path(p) for p in (args.paths or ["."])]

    missing = [p for p in paths if not p.exists()]
    if missing:
        for p in missing:
            print("error: path does not exist: {}".format(p), file=sys.stderr)
        return 2

    root = _common_root(paths)
    checker = Checker(
        root=root,
        check_external=args.check_external,
        timeout=args.timeout,
        validate_anchors=not args.no_anchors,
        check_media=not args.no_media,
        excludes=args.exclude,
        workers=args.workers,
    )
    reports = checker.run(paths)
    summary = summarize(reports)

    if args.as_json or args.format == "json":
        render_json(reports, summary)
    else:
        render_text(reports, summary, no_color=args.no_color,
                    quiet=args.quiet, verbose=args.verbose)

    if not reports:
        print("warning: no markdown files found.", file=sys.stderr)

    if args.fail_under is not None:
        return 0 if summary.score >= args.fail_under else 1
    return 1 if summary.failures > 0 else 0


def _common_root(paths: List[Path]) -> Path:
    dirs = [p.resolve() if p.is_dir() else p.resolve().parent for p in paths]
    if len(dirs) == 1:
        return dirs[0]
    try:
        import os
        return Path(os.path.commonpath([str(d) for d in dirs]))
    except ValueError:
        return Path.cwd()


if __name__ == "__main__":
    raise SystemExit(main())
