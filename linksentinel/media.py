"""Cheap media validation via magic bytes.
Catches empty, truncated or mislabeled files (a .png that isn't really a png) without any image libs."""
from __future__ import annotations

from pathlib import Path
from typing import Callable, Dict, Optional


def _png(h: bytes) -> bool:
    return h.startswith(b"\x89PNG\r\n\x1a\n")


def _jpg(h: bytes) -> bool:
    return h.startswith(b"\xff\xd8\xff")


def _gif(h: bytes) -> bool:
    return h.startswith((b"GIF87a", b"GIF89a"))


def _bmp(h: bytes) -> bool:
    return h.startswith(b"BM")


def _webp(h: bytes) -> bool:
    return h.startswith(b"RIFF") and h[8:12] == b"WEBP"


def _ico(h: bytes) -> bool:
    return h.startswith((b"\x00\x00\x01\x00", b"\x00\x00\x02\x00"))


def _tiff(h: bytes) -> bool:
    return h.startswith((b"II*\x00", b"MM\x00*"))


def _pdf(h: bytes) -> bool:
    return h.startswith(b"%PDF-")


def _svg(h: bytes) -> bool:
    head = h.lstrip().lower()
    return head.startswith(b"<?xml") or b"<svg" in head or head.startswith(b"<!doctype svg")


def _mp4(h: bytes) -> bool:
    return h[4:8] == b"ftyp"


def _matroska(h: bytes) -> bool:  # webm / mkv
    return h.startswith(b"\x1a\x45\xdf\xa3")


def _riff(h: bytes) -> bool:  # avi / wav
    return h.startswith(b"RIFF")


def _mp3(h: bytes) -> bool:
    return h.startswith(b"ID3") or (len(h) >= 2 and h[0] == 0xFF and (h[1] & 0xE0) == 0xE0)


def _ogg(h: bytes) -> bool:
    return h.startswith(b"OggS")


def _flac(h: bytes) -> bool:
    return h.startswith(b"fLaC")


_SIGNATURES: Dict[str, Callable[[bytes], bool]] = {
    "png": _png,
    "jpg": _jpg, "jpeg": _jpg,
    "gif": _gif,
    "bmp": _bmp,
    "webp": _webp,
    "ico": _ico,
    "tiff": _tiff, "tif": _tiff,
    "pdf": _pdf,
    "svg": _svg,
    "mp4": _mp4, "mov": _mp4,
    "webm": _matroska, "mkv": _matroska,
    "avi": _riff, "wav": _riff,
    "mp3": _mp3,
    "ogg": _ogg,
    "flac": _flac,
}


def validate_media(path: Path) -> Optional[str]:
    # returns a reason string if the file looks corrupt, else None
    try:
        size = path.stat().st_size
    except OSError as exc:
        return "cannot read file ({})".format(exc.strerror or exc)
    if size == 0:
        return "file is empty (0 bytes)"

    ext = path.suffix.lower().lstrip(".")
    validator = _SIGNATURES.get(ext)
    if validator is None:
        return None  # known media type but no signature to check; non-empty is enough

    try:
        with open(path, "rb") as fh:
            head = fh.read(64)
    except OSError as exc:
        return "cannot read file ({})".format(exc.strerror or exc)

    if not validator(head):
        return "invalid {} header — file may be corrupt or mislabeled".format(ext.upper())
    return None
