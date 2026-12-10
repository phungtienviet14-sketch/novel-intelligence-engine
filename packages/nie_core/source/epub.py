"""Read the chapters of a Vietnamese novel from an EPUB.

The archive is treated as untrusted data: nothing is extracted to disk, no XML parser runs,
and entry sizes are limited.
"""

from __future__ import annotations

import html
import posixpath
import re
import unicodedata
import zipfile
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import unquote

MAX_ENTRY_BYTES = 8 * 1024 * 1024
MAX_TOTAL_BYTES = 600 * 1024 * 1024
_HEADING_LINES = 4  # a chapter heading is one of the first lines of its document
_TOC_HEADINGS = 20  # a document with this many headings is a table of contents

_HEADING = re.compile(r"^\W{0,3}chương\s*(\d{1,5})\s*[:：.\-–—]?\s*(.*)$", re.IGNORECASE)
_VOLUME = re.compile(r"^quyển\s*\d+", re.IGNORECASE)
_CREDIT = re.compile(
    r"^(dịch|dịch giả|nhóm dịch|nguồn|editor|edit|biên|biên tập|beta|converter|convert)\s*[:：]",
    re.IGNORECASE,
)
_LINK = re.compile(r"https?://|www\.|\b[\w-]+\.(com|net|vn|org|info)\b", re.IGNORECASE)
_BLOCK_END = re.compile(r"</(p|div|h[1-6]|li|tr)>|<br[^>]*>", re.IGNORECASE)
_HIDDEN = re.compile(r"<(head|script|style)\b.*?</\1>", re.IGNORECASE | re.DOTALL)
_TAG = re.compile(r"<[^>]+>")
_INVISIBLE = str.maketrans("", "", "\x00\xad​‌‍﻿")


class EpubError(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class BookChapter:
    number: int
    title: str
    volume: str
    body: str
    volume_index: int = 0  # position of the volume in reading order
    source_number: int | None = None  # number in the heading, when ``number`` was reassigned


def _lines(markup: str) -> list[str]:
    text = _BLOCK_END.sub("\n", _HIDDEN.sub("", markup))
    text = html.unescape(_TAG.sub("", text))
    text = unicodedata.normalize("NFC", text.translate(_INVISIBLE))
    return [line.strip() for line in text.split("\n") if line.strip()]


def _read(archive: zipfile.ZipFile, name: str) -> str:
    if archive.getinfo(name).file_size > MAX_ENTRY_BYTES:
        raise EpubError(f"Mục quá lớn trong EPUB: {name}")
    return archive.read(name).decode("utf-8", "replace")


def _spine(archive: zipfile.ZipFile) -> tuple[str, list[str]]:
    names = set(archive.namelist())
    package = next((n for n in archive.namelist() if n.endswith(".opf")), None)
    if package is None:
        raise EpubError("File không phải EPUB (thiếu .opf).")
    opf = _read(archive, package)
    title = re.search(r"<dc:title[^>]*>([^<]*)<", opf)
    manifest: dict[str, str] = {}
    for tag in re.findall(r"<item\b[^>]*>", opf):
        attrs = dict(re.findall(r'([\w-]+)="([^"]*)"', tag))
        if "id" in attrs and "href" in attrs:
            manifest[attrs["id"]] = unquote(html.unescape(attrs["href"]))
    base = posixpath.dirname(package)
    documents = [
        path
        for ref in re.findall(r'<itemref\b[^>]*?idref="([^"]+)"', opf)
        if ref in manifest
        and (path := posixpath.normpath(posixpath.join(base, manifest[ref]))) in names
    ]
    return (html.unescape(title.group(1)).strip() if title else ""), documents


def _clean_body(lines: list[str]) -> str:
    kept: list[str] = []
    for index, line in enumerate(lines):
        if index < 6 and (_CREDIT.match(line) or (len(line) < 150 and _HEADING.match(line))):
            continue  # translator credits and the repeated heading
        if not any(c.isalnum() for c in line):
            continue
        if _LINK.search(line):
            if len(line) < 200:
                continue
            line = _LINK.sub("", line)
        kept.append(line)
    return "\n\n".join(kept)


def read_epub(path: Path) -> tuple[str, list[BookChapter]]:
    """Return the book title and its chapters ordered by chapter number."""
    try:
        archive = zipfile.ZipFile(path)
    except (OSError, zipfile.BadZipFile) as exc:
        raise EpubError(f"Không mở được EPUB: {type(exc).__name__}") from exc
    with archive:
        if sum(i.file_size for i in archive.infolist()) > MAX_TOTAL_BYTES:
            raise EpubError("EPUB giải nén quá lớn.")
        title, documents = _spine(archive)
        chapters: dict[tuple[int, int], BookChapter] = {}
        volume = ""
        volume_index = 0
        for name in documents:
            lines = _lines(_read(archive, name))
            if sum(1 for x in lines if len(x) < 150 and _HEADING.match(x)) >= _TOC_HEADINGS:
                continue
            found = next(
                (
                    (i, m)
                    for i, line in enumerate(lines[:_HEADING_LINES])
                    if len(line) < 200 and (m := _HEADING.match(line))
                ),
                None,
            )
            if found is None:
                continue
            index, match = found
            new_volume = next((x for x in lines[:index] if _VOLUME.match(x)), volume)
            if new_volume != volume:
                volume_index += 1  # "Quyển 2": the same chapter number may start again
                volume = new_volume
            number = int(match.group(1))
            body = _clean_body(lines[index + 1 :])
            known = chapters.get((volume_index, number))
            if body and (known is None or len(body) > len(known.body)):
                heading = match.group(2).strip() or f"Chương {number}"
                chapters[(volume_index, number)] = BookChapter(
                    number, heading[:300], volume[:300], body, volume_index
                )
    if not chapters:
        raise EpubError("Không tìm thấy chương nào (cần tiêu đề dạng 'Chương 12: ...').")
    ordered = [chapters[key] for key in sorted(chapters)]
    numbers = [c.number for c in ordered]
    if len(set(numbers)) == len(numbers):
        return title, ordered
    # Numbering restarts in each volume: keep every chapter by numbering them in reading order.
    return title, [
        BookChapter(i, c.title, c.volume, c.body, c.volume_index, c.number)
        for i, c in enumerate(ordered, start=1)
    ]
