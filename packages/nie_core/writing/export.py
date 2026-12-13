"""Export a written story: plain text, Markdown, EPUB 3, and JSON for a reading website.

Pure functions over plain data, so they can be tested without a database. Every format says the
story was written by AI: a reader has a right to know, and the web JSON carries the label as data.
"""

from __future__ import annotations

import io
import json
import re
import uuid
import zipfile
from dataclasses import dataclass, field
from datetime import UTC, datetime
from html import escape
from typing import Any

FORMATS = ("txt", "md", "epub", "json")
AI_NOTE = "Truyện do AI sáng tác (Novel Intelligence Engine), chủ truyện duyệt và chịu trách nhiệm."


@dataclass(frozen=True, slots=True)
class ExportChapter:
    number: int
    title: str
    body: str
    summary: str = ""
    word_count: int = 0
    flagged: bool = False


@dataclass(frozen=True, slots=True)
class ExportBook:
    id: str
    slug: str
    title: str
    genre: str
    genre_name: str
    chapters: list[ExportChapter]
    description: str = ""
    author: str = "AI (NIE)"
    created_at: datetime = field(default_factory=lambda: datetime.now(UTC))


def _paragraphs(body: str) -> list[str]:
    return [p.strip() for p in body.replace("\r\n", "\n").split("\n\n") if p.strip()]


def _heading(chapter: ExportChapter) -> str:
    title = chapter.title.strip()
    prefix = f"Chương {chapter.number}"
    return title if title.lower().startswith(prefix.lower()) else f"{prefix}: {title}"


def to_txt(book: ExportBook) -> str:
    parts = [book.title, f"Thể loại: {book.genre_name}", AI_NOTE, ""]
    if book.description:
        parts += [book.description, ""]
    for chapter in book.chapters:
        parts += ["", _heading(chapter), "", "\n\n".join(_paragraphs(chapter.body)), ""]
    return "\n".join(parts).strip() + "\n"


_NUMBERED = re.compile(r"^(\d+)[.)](?:\s|$)")


def _md_text(text: str) -> str:
    """Prose as Markdown: a line that would read as a heading, list or quote is escaped."""
    out = []
    for line in text.split("\n"):
        stripped = line.lstrip()
        if stripped[:1] in ("#", ">", "-", "*", "+", "|", "=", "`"):
            line = "\\" + stripped
        elif (numbered := _NUMBERED.match(stripped)) is not None:
            # "1. ..." would become a list item; a backslash before a digit is not an escape.
            line = f"{numbered.group(1)}\\{stripped[numbered.end(1) :]}"
        out.append(line)
    return "\n".join(out)


def to_md(book: ExportBook) -> str:
    parts = [f"# {_md_text(book.title)}", "", f"*Thể loại: {book.genre_name}*", "", f"> {AI_NOTE}"]
    if book.description:
        parts += ["", _md_text(book.description)]
    parts += ["", "## Mục lục", ""]
    parts += [f"{c.number}. {_md_text(_heading(c))}" for c in book.chapters]
    for chapter in book.chapters:
        parts += ["", f"## {_md_text(_heading(chapter))}", ""]
        parts += ["\n\n".join(_md_text(p) for p in _paragraphs(chapter.body))]
    return "\n".join(parts).strip() + "\n"


def to_web_json(book: ExportBook) -> dict[str, Any]:
    """A shape a reading website can import: one novel, its chapters, and the AI label."""
    return {
        "format": "nie-web-export/1",
        "ai_generated": True,
        "ai_note": AI_NOTE,
        "novel": {
            "external_id": book.id,
            "slug": book.slug,
            "title": book.title,
            "author": book.author,
            "genre": book.genre,
            "genre_name": book.genre_name,
            "description": book.description,
            "language": "vi",
            "chapter_count": len(book.chapters),
            "exported_at": datetime.now(UTC).isoformat(),
        },
        "chapters": [
            {
                "number": c.number,
                "title": _heading(c),
                "content": "\n\n".join(_paragraphs(c.body)),
                "summary": c.summary,
                "word_count": c.word_count,
                # Written with findings nobody has accepted: a site may want to hold it back.
                "needs_review": c.flagged,
            }
            for c in book.chapters
        ],
    }


def _xhtml(title: str, body: str) -> str:
    return (
        '<?xml version="1.0" encoding="utf-8"?>\n<!DOCTYPE html>\n'
        '<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops" '
        f'xml:lang="vi" lang="vi">\n<head><meta charset="utf-8"/><title>{escape(title)}</title>'
        '<link rel="stylesheet" type="text/css" href="style.css"/></head>\n'
        f"<body>\n{body}\n</body>\n</html>\n"
    )


_CSS = (
    "body{font-family:serif;line-height:1.6;margin:0 5%;}"
    "h1,h2{text-align:center;}p{text-indent:1.5em;margin:0 0 .6em 0;}"
    ".note{font-style:italic;text-align:center;text-indent:0;}"
)


def to_epub(book: ExportBook) -> bytes:
    """EPUB 3 with a title page, a navigation document (and an NCX for older readers)."""
    book_id = f"urn:uuid:{uuid.uuid5(uuid.NAMESPACE_URL, 'nie:' + book.id)}"
    modified = book.created_at.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    files: dict[str, str] = {}
    title_body = (
        f'<h1>{escape(book.title)}</h1>\n<p class="note">{escape(book.genre_name)}</p>\n'
        f'<p class="note">{escape(AI_NOTE)}</p>'
        + (f"\n<p>{escape(book.description)}</p>" if book.description else "")
    )
    files["title.xhtml"] = _xhtml(book.title, title_body)
    for chapter in book.chapters:
        paragraphs = "\n".join(f"<p>{escape(p)}</p>" for p in _paragraphs(chapter.body))
        heading = _heading(chapter)
        files[f"ch{chapter.number:05d}.xhtml"] = _xhtml(
            heading, f"<h2>{escape(heading)}</h2>\n{paragraphs}"
        )
    nav_items = "\n".join(
        f'<li><a href="ch{c.number:05d}.xhtml">{escape(_heading(c))}</a></li>'
        for c in book.chapters
    )
    files["nav.xhtml"] = _xhtml(
        "Mục lục",
        f'<nav epub:type="toc" id="toc"><h1>Mục lục</h1><ol>\n'
        f'<li><a href="title.xhtml">{escape(book.title)}</a></li>\n{nav_items}\n</ol></nav>',
    )
    points = "\n".join(
        f'<navPoint id="p{i}" playOrder="{i}"><navLabel><text>{escape(_heading(c))}</text>'
        f'</navLabel><content src="ch{c.number:05d}.xhtml"/></navPoint>'
        for i, c in enumerate(book.chapters, start=1)
    )
    ncx = (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        '<ncx xmlns="http://www.daisy.org/z3986/2005/ncx/" version="2005-1">'
        f'<head><meta name="dtb:uid" content="{book_id}"/></head>'
        f"<docTitle><text>{escape(book.title)}</text></docTitle><navMap>\n{points}\n</navMap></ncx>\n"
    )
    chapter_files = [name for name in files if name.startswith("ch")]
    manifest = "\n".join(
        [
            '<item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>',
            '<item id="ncx" href="toc.ncx" media-type="application/x-dtbncx+xml"/>',
            '<item id="css" href="style.css" media-type="text/css"/>',
            '<item id="title" href="title.xhtml" media-type="application/xhtml+xml"/>',
            *(
                f'<item id="{n[:-6]}" href="{n}" media-type="application/xhtml+xml"/>'
                for n in chapter_files
            ),
        ]
    )
    spine = "\n".join(
        ['<itemref idref="title"/>', *(f'<itemref idref="{n[:-6]}"/>' for n in chapter_files)]
    )
    opf = (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        '<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="bookid" '
        'xml:lang="vi">\n<metadata xmlns:dc="http://purl.org/dc/elements/1.1/">\n'
        f'<dc:identifier id="bookid">{book_id}</dc:identifier>\n'
        f"<dc:title>{escape(book.title)}</dc:title>\n<dc:language>vi</dc:language>\n"
        f"<dc:creator>{escape(book.author)}</dc:creator>\n"
        f"<dc:subject>{escape(book.genre_name)}</dc:subject>\n"
        f"<dc:description>{escape(AI_NOTE)}</dc:description>\n"
        f'<meta property="dcterms:modified">{modified}</meta>\n</metadata>\n'
        f'<manifest>\n{manifest}\n</manifest>\n<spine toc="ncx">\n{spine}\n</spine>\n</package>\n'
    )
    container = (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        '<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">'
        '<rootfiles><rootfile full-path="OEBPS/content.opf" '
        'media-type="application/oebps-package+xml"/></rootfiles></container>\n'
    )
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        # The mimetype entry must come first and be stored uncompressed.
        archive.writestr(zipfile.ZipInfo("mimetype"), "application/epub+zip", zipfile.ZIP_STORED)
        archive.writestr("META-INF/container.xml", container, zipfile.ZIP_DEFLATED)
        archive.writestr("OEBPS/content.opf", opf, zipfile.ZIP_DEFLATED)
        archive.writestr("OEBPS/toc.ncx", ncx, zipfile.ZIP_DEFLATED)
        archive.writestr("OEBPS/style.css", _CSS, zipfile.ZIP_DEFLATED)
        for name, content in files.items():
            archive.writestr(f"OEBPS/{name}", content, zipfile.ZIP_DEFLATED)
    return buffer.getvalue()


def render(book: ExportBook, fmt: str) -> tuple[bytes, str, str]:
    """(content, media type, file extension) for one of FORMATS."""
    if fmt == "txt":
        return to_txt(book).encode("utf-8"), "text/plain; charset=utf-8", "txt"
    if fmt == "md":
        return to_md(book).encode("utf-8"), "text/markdown; charset=utf-8", "md"
    if fmt == "epub":
        return to_epub(book), "application/epub+zip", "epub"
    if fmt == "json":
        data = json.dumps(to_web_json(book), ensure_ascii=False, indent=1).encode("utf-8")
        return data, "application/json", "json"
    raise ValueError(f"định dạng không hỗ trợ: {fmt}")
