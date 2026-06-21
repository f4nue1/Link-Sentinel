"""Heading -> slug handling so '#fragment' links can be checked.
Slugs follow GitHub's rules, plus explicit {#id} and HTML id/name anchors."""
from __future__ import annotations

import re
from typing import Dict, Set
from urllib.parse import unquote

from .parser import mask_code

_ATX_RE = re.compile(r"^[ ]{0,3}(#{1,6})[ \t]+(.*?)[ \t]*#*[ \t]*$")
_SETEXT_RE = re.compile(r"^[ ]{0,3}(=+|-+)[ \t]*$")
_EXPLICIT_ID_RE = re.compile(r"\{#([A-Za-z0-9_\-:.]+)\}\s*$")
_HTML_ANCHOR_RE = re.compile(r"(?:id|name)\s*=\s*(?:\"([^\"]+)\"|'([^']+)'|([^\s>]+))", re.IGNORECASE)


def slugify(text: str) -> str:
    text = text.strip()
    text = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", text)        # drop images
    text = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", text)     # links -> their text
    text = re.sub(r"[`*_~]", "", text)                       # drop emphasis/code markers
    text = text.lower()
    text = re.sub(r"[^\w\s\-]", "", text, flags=re.UNICODE)
    text = re.sub(r"\s", "-", text)
    return text


def _register(slug: str, anchors: Set[str], counts: Dict[str, int]) -> None:
    # github appends -1, -2, ... to duplicate slugs in order of appearance
    if not slug:
        return
    if slug in counts:
        counts[slug] += 1
        anchors.add("{}-{}".format(slug, counts[slug]))
    else:
        counts[slug] = 0
        anchors.add(slug)


def extract_anchors(text: str) -> Set[str]:
    masked = mask_code(text)
    lines = masked.splitlines()
    anchors: Set[str] = set()
    counts: Dict[str, int] = {}

    prev_nonblank = None
    for line in lines:
        heading_text = None
        m = _ATX_RE.match(line)
        if m:
            heading_text = m.group(2)
        elif _SETEXT_RE.match(line) and prev_nonblank:
            heading_text = prev_nonblank.strip()  # setext: heading is the line above

        if heading_text is not None:
            explicit = _EXPLICIT_ID_RE.search(heading_text)
            if explicit:
                anchors.add(explicit.group(1))
                heading_text = heading_text[: explicit.start()].rstrip()
            _register(slugify(heading_text), anchors, counts)

        prev_nonblank = line if line.strip() else None

    for m in _HTML_ANCHOR_RE.finditer(masked):
        anchors.add(next(g for g in m.groups() if g is not None))

    return anchors


def anchor_matches(fragment: str, anchors: Set[str]) -> bool:
    frag = unquote(fragment)
    if frag in anchors or frag.lower() in anchors:
        return True
    return slugify(frag) in anchors
