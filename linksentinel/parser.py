"""Pulls links, images and reference definitions out of markdown.
Code blocks and inline code are blanked out first so they're ignored, keeping offsets intact."""
from __future__ import annotations

import re
from typing import List, Tuple

from .models import ParseResult, RefKind, Reference, Usage

MEDIA_EXTS = {
    "png", "jpg", "jpeg", "gif", "bmp", "webp", "ico", "svg", "tiff", "tif",
    "pdf", "mp4", "mov", "webm", "mkv", "avi", "mp3", "wav", "ogg", "flac",
}

# regex pieces: link text (one level of nested brackets), destination, optional title
_TEXT = r"(?:\\.|[^\[\]]|\[[^\[\]]*\])*"
_DEST = r"<[^>\n]*>|[^\s)]*(?:\([^\s)]*\)[^\s)]*)*"
_TITLE = r"(?:\s+(?:\"[^\"]*\"|'[^']*'|\([^)]*\)))?"

_INLINE_RE = re.compile(
    r"(?P<bang>!?)\[(?P<text>" + _TEXT + r")\]\(\s*(?P<dest>" + _DEST + r")" + _TITLE + r"\s*\)"
)
_NESTED_IMG_RE = re.compile(
    r"!\[(?P<text>" + _TEXT + r")\]\(\s*(?P<dest>" + _DEST + r")" + _TITLE + r"\s*\)"
)
_AUTOLINK_RE = re.compile(
    r"<(?P<url>(?:[a-zA-Z][a-zA-Z0-9+.\-]*:)[^>\s]+|[^>\s@]+@[^>\s]+\.[^>\s]+)>"
)
_REF_DEF_RE = re.compile(
    r"^[ ]{0,3}\[(?P<label>(?:\\.|[^\[\]\\])+)\]:[ \t]*"
    r"(?P<dest><[^>\n]*>|\S+)" + _TITLE + r"[ \t]*$",
    re.MULTILINE,
)
_REF_USE_RE = re.compile(
    r"(?P<bang>!?)\[(?P<text>" + _TEXT + r")\]\[(?P<label>(?:\\.|[^\[\]\\])*)\]"
)
_HTML_HREF_RE = re.compile(
    r"<a\s[^>]*?href\s*=\s*(?:\"([^\"]*)\"|'([^']*)'|([^\s>]+))", re.IGNORECASE
)
_HTML_SRC_RE = re.compile(
    r"<(?:img|source|video|audio|embed|track)\s[^>]*?src\s*=\s*"
    r"(?:\"([^\"]*)\"|'([^']*)'|([^\s>]+))",
    re.IGNORECASE,
)


def _blank_line(chars: List[str], offset: int, line: str) -> None:
    for i, ch in enumerate(line):
        if ch not in "\r\n":
            chars[offset + i] = " "


def _mask_fenced(text: str) -> str:
    # blank ``` / ~~~ fenced blocks, keeping every offset
    chars = list(text)
    offset = 0
    fence: Tuple[str, int] = None  # type: ignore[assignment]
    for line in text.splitlines(keepends=True):
        stripped = line.lstrip(" ")
        indent = len(line) - len(stripped)
        is_fence = indent <= 3 and (stripped.startswith("```") or stripped.startswith("~~~"))
        fchar = stripped[0] if is_fence else ""
        flen = len(stripped) - len(stripped.lstrip(fchar)) if is_fence else 0
        if fence is None:
            if is_fence:
                fence = (fchar, flen)
                _blank_line(chars, offset, line)
        else:
            _blank_line(chars, offset, line)
            if is_fence and fchar == fence[0] and flen >= fence[1] and stripped[flen:].strip() == "":
                fence = None
        offset += len(line)
    return "".join(chars)


def _mask_inline_code(text: str) -> str:
    # blank `code` spans, matching opening/closing runs of equal length
    chars = list(text)
    n = len(chars)
    i = 0
    while i < n:
        if chars[i] != "`":
            i += 1
            continue
        j = i
        while j < n and chars[j] == "`":
            j += 1
        run = j - i
        k = j
        closed = -1
        while k < n:
            if chars[k] == "`":
                m = k
                while m < n and chars[m] == "`":
                    m += 1
                if m - k == run:
                    closed = m
                    break
                k = m
            else:
                k += 1
        if closed != -1:
            for p in range(i, closed):
                if chars[p] not in "\r\n":
                    chars[p] = " "
            i = closed
        else:
            i = j
    return "".join(chars)


def mask_code(text: str) -> str:
    return _mask_inline_code(_mask_fenced(text))


def _normalize_label(label: str) -> str:
    return re.sub(r"\s+", " ", label.strip()).lower()


def _strip_angles(dest: str) -> str:
    dest = dest.strip()
    if dest.startswith("<") and dest.endswith(">"):
        return dest[1:-1]
    return dest


def _is_media(target: str, kind: RefKind) -> bool:
    if kind in (RefKind.INLINE_IMAGE, RefKind.HTML_IMAGE):
        return True
    path = target.split("#", 1)[0].split("?", 1)[0]
    ext = path.rsplit(".", 1)[-1].lower() if "." in path.rsplit("/", 1)[-1] else ""
    return ext in MEDIA_EXTS


def _line_col(text: str, pos: int) -> Tuple[int, int]:
    line = text.count("\n", 0, pos) + 1
    col = pos - (text.rfind("\n", 0, pos))
    return line, col


def parse(text: str) -> ParseResult:
    masked = mask_code(text)
    result = ParseResult()

    # [label]: url "title"
    for m in _REF_DEF_RE.finditer(masked):
        label = _normalize_label(m.group("label"))
        dest = _strip_angles(m.group("dest"))
        if not dest:
            continue
        result.definitions[label] = dest
        line, col = _line_col(masked, m.start())
        result.references.append(
            Reference(target=dest, line=line, col=col, kind=RefKind.REF_DEFINITION,
                      text=m.group("label"), is_media=_is_media(dest, RefKind.REF_DEFINITION))
        )

    # [text](dest) and ![alt](dest)
    for m in _INLINE_RE.finditer(masked):
        dest = _strip_angles(m.group("dest"))
        kind = RefKind.INLINE_IMAGE if m.group("bang") else RefKind.INLINE_LINK
        line, col = _line_col(masked, m.start())
        result.references.append(
            Reference(target=dest, line=line, col=col, kind=kind,
                      text=m.group("text"), is_media=_is_media(dest, kind))
        )
        # image nested inside link text, e.g. a clickable badge
        if not m.group("bang"):
            for nm in _NESTED_IMG_RE.finditer(m.group("text")):
                ndest = _strip_angles(nm.group("dest"))
                result.references.append(
                    Reference(target=ndest, line=line, col=col, kind=RefKind.INLINE_IMAGE,
                              text=nm.group("text"), is_media=True)
                )

    # <https://...> and <user@host>
    for m in _AUTOLINK_RE.finditer(masked):
        url = m.group("url")
        line, col = _line_col(masked, m.start())
        result.references.append(
            Reference(target=url, line=line, col=col, kind=RefKind.AUTOLINK, text=url)
        )

    # [text][label] and collapsed [text][]
    for m in _REF_USE_RE.finditer(masked):
        raw = m.group("label") or m.group("text")
        line, col = _line_col(masked, m.start())
        result.usages.append(
            Usage(label=_normalize_label(raw), raw_label=raw, line=line, col=col,
                  text=m.group("text"))
        )

    # raw HTML <a href> and <img/video/... src>
    for m in _HTML_HREF_RE.finditer(masked):
        url = next(g for g in m.groups() if g is not None)
        line, col = _line_col(masked, m.start())
        result.references.append(
            Reference(target=url, line=line, col=col, kind=RefKind.HTML_LINK, text="",
                      is_media=_is_media(url, RefKind.HTML_LINK))
        )
    for m in _HTML_SRC_RE.finditer(masked):
        url = next(g for g in m.groups() if g is not None)
        line, col = _line_col(masked, m.start())
        result.references.append(
            Reference(target=url, line=line, col=col, kind=RefKind.HTML_IMAGE, text="",
                      is_media=True)
        )

    result.references.sort(key=lambda r: (r.line, r.col))
    return result
