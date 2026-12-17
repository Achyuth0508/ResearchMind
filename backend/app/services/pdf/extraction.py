"""Low-level PDF text + metadata extraction with PyMuPDF."""

from __future__ import annotations

import datetime as _dt
import re
import statistics
from dataclasses import dataclass, field

import pymupdf

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from app.services.pdf.ocr import OcrEngine, OcrPage

from app.services.pdf.cleaning import clean_text


class PDFExtractionError(Exception):
    """Raised for PDFs we cannot process. ``code`` is machine-readable; str() is user-safe."""

    CODES = ("corrupted", "encrypted", "empty", "scanned", "too_many_pages")

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class TextBlock:
    """One visual text line (spans merged) with its dominant font properties."""

    text: str
    font_size: float
    is_bold: bool
    page: int
    block_index: int = field(default=0, compare=False)
    y0: float = field(default=0.0, compare=False)


@dataclass(frozen=True)
class PageText:
    number: int
    text: str
    blocks: list[TextBlock]


@dataclass(frozen=True)
class PDFMetadata:
    title: str | None
    authors: str | None
    publication_year: int | None
    doi: str | None
    page_count: int


@dataclass(frozen=True)
class ExtractedPDF:
    metadata: PDFMetadata
    pages: list[PageText]
    ocr_pages: tuple[int, ...] = field(default=(), compare=False)  # 1-based pages read via OCR


MIN_TEXT_CHARS = 100
_DOI_RE = re.compile(r"\b(10\.\d{4,9}/[^\s\"<>]+)", re.I)
_YEAR_RE = re.compile(r"(?<!\d)((?:19|20)\d{2})(?!\d)")
_JUNK_TITLE_RE = re.compile(
    r"^(?:untitled|microsoft word|document\d*|title|paper|manuscript|slide|pdf|\S+\.(?:docx?|pdf|tex|dvi|rtf))\b"
    r"|\.(?:docx?|pdf|tex|dvi)$",
    re.I,
)
_JUNK_AUTHOR_RE = re.compile(r"^(?:admin|administrator|user|owner|author|unknown|\w+-pc)$", re.I)


def _is_bold(span: dict) -> bool:
    return bool(span.get("flags", 0) & 16) or "bold" in str(span.get("font", "")).lower()


def _page_blocks(page: pymupdf.Page, number: int) -> list[TextBlock]:
    out: list[TextBlock] = []
    data = page.get_text("dict", flags=pymupdf.TEXT_PRESERVE_WHITESPACE)
    for b_idx, block in enumerate(data.get("blocks", [])):
        if block.get("type", 0) != 0:
            continue
        for line in block.get("lines", []):
            spans = [s for s in line.get("spans", []) if s.get("text", "").strip()]
            if not spans:
                continue
            text = "".join(s["text"] for s in line["spans"]).strip()
            weights = [len(s["text"].strip()) for s in spans]
            total = sum(weights) or 1
            size = max(spans, key=lambda s: len(s["text"].strip()))["size"]
            bold_chars = sum(w for s, w in zip(spans, weights) if _is_bold(s))
            out.append(
                TextBlock(
                    text=text,
                    font_size=round(float(size), 2),
                    is_bold=bold_chars / total >= 0.6,
                    page=number,
                    block_index=b_idx,
                    y0=float(line["bbox"][1]),
                )
            )
    return out


def body_font_size(pages: list[PageText]) -> float:
    """Character-weighted median font size (the body text size)."""
    sizes: list[float] = []
    for p in pages:
        for b in p.blocks:
            sizes.extend([b.font_size] * min(len(b.text), 200))
    return statistics.median(sizes) if sizes else 10.0


def _meaningful_title(t: str | None) -> str | None:
    if not t:
        return None
    t = " ".join(t.split())
    if len(t) < 6 or len(t) > 300 or _JUNK_TITLE_RE.search(t) or not re.search(r"[A-Za-z]{3}", t):
        return None
    return t


def _meaningful_authors(a: str | None) -> str | None:
    if not a:
        return None
    a = " ".join(a.split())
    if len(a) < 3 or _JUNK_AUTHOR_RE.match(a):
        return None
    return a


def _infer_title(pages: list[PageText]) -> str | None:
    if not pages or not pages[0].blocks:
        return None
    blocks = pages[0].blocks
    height_cut = max(b.y0 for b in blocks) * 0.5 + 1
    top = [b for b in blocks if b.y0 <= height_cut and len(b.text) >= 3 and re.search(r"[A-Za-z]", b.text)]
    if not top:
        return None
    biggest = max(b.font_size for b in top)
    if biggest <= body_font_size(pages) + 0.5:
        return None
    lines = [b.text for b in top if abs(b.font_size - biggest) < 0.6]
    title = " ".join(" ".join(lines).split())
    return title[:300] if len(title) >= 6 else None


_AFFILIATION_RE = re.compile(
    r"\b(?:university|universit[äe]t|department|dept\.?|institute|school|college|laborator|centre|center|hospital|"
    r"faculty|corresponding|email|e-mail|received|accepted|published|journal|vol\.|doi|abstract|keywords|copyright)\b|@",
    re.I,
)
_NAME_RE = re.compile(r"\b[A-Z][a-zA-Z'\u00C0-\u017F\-]+(?:\s+(?:[A-Z]\.\s*)+|\s+(?:van|von|de|da|del|di|la|le)\s+|\s+)[A-Z][a-zA-Z'\u00C0-\u017F\-]+\b")


def _infer_authors(pages: list[PageText], title: str | None) -> str | None:
    """Byline between the title and the abstract on page 1 (names only, affiliations dropped)."""
    if not pages or not pages[0].blocks:
        return None
    blocks = pages[0].blocks
    title_norm = " ".join((title or "").lower().split())
    names: list[str] = []
    for block in blocks[:40]:
        text = " ".join(block.text.split())
        low = text.lower()
        if re.match(r"^(?:\d+\s*)?(?:abstract|introduction|summary)\b", low) or len(text.split()) > 25:
            break
        if not text or (title_norm and low in title_norm) or _AFFILIATION_RE.search(text):
            continue
        cleaned = re.sub(r"[\d*†‡§¶,;]+(?=\s|$)", ",", text)
        parts = [p.strip(" ,") for p in re.split(r",|\band\b|&", cleaned) if p.strip(" ,")]
        found = [p for p in parts if _NAME_RE.fullmatch(p) and len(p.split()) <= 5]
        if found and len(found) >= max(1, len(parts) // 2):
            names.extend(found)
        if len(names) >= 30:
            break
    unique = list(dict.fromkeys(names))
    return ", ".join(unique) if unique else None


def _find_doi(pages: list[PageText]) -> str | None:
    for p in pages[:2]:
        m = _DOI_RE.search(p.text)
        if m:
            return m.group(1).rstrip(".,;)]}").strip()
    return None


def _find_year(pages: list[PageText], creation_date: str | None) -> int | None:
    max_year = _dt.date.today().year + 1

    def ok(y: int) -> bool:
        return 1900 <= y <= max_year

    if pages:
        lines = [b.text for b in pages[0].blocks] or pages[0].text.splitlines()
        priority = [l for l in lines if re.search(r"©|\(c\)|copyright|published|accepted|received", l, re.I)]
        for line in priority + lines[:15]:
            for m in _YEAR_RE.finditer(line):
                if ok(int(m.group(1))):
                    return int(m.group(1))
    if creation_date:
        m = re.search(r"(?:D:)?((?:19|20)\d{2})", creation_date)
        if m and ok(int(m.group(1))):
            return int(m.group(1))
    return None


OCR_GLYPH_TO_FONT = 0.72  # OCR line height (glyph box) is ~72% of the nominal font size


def _ocr_page_text(number: int, ocr_page: "OcrPage") -> PageText:
    blocks = [
        TextBlock(
            text=line.text,
            font_size=round(line.height / OCR_GLYPH_TO_FONT, 1) if line.height else 10.0,
            is_bold=False,
            page=number,
            block_index=index,
            y0=line.y,
        )
        for index, line in enumerate(ocr_page.lines)
    ]
    return PageText(number=number, text="\n".join(b.text for b in blocks), blocks=blocks)


def _needs_ocr(page: pymupdf.Page, text: str) -> bool:
    """A page needs OCR when it has (almost) no text layer but does have visual content."""
    if len(text.strip()) >= 20:
        return False
    return bool(page.get_images(full=False)) or bool(page.get_drawings())


def extract_pdf(
    data: bytes,
    max_pages: int = 500,
    ocr: "OcrEngine | None" = None,
    max_ocr_pages: int = 100,
    ocr_dpi: int = 300,
) -> ExtractedPDF:
    """Extract per-page text, styled lines and bibliographic metadata from PDF bytes.

    Pages without a usable text layer are OCR'd when an engine is supplied; ordinary text pages
    are never OCR'd.
    """
    if not data:
        raise PDFExtractionError("empty", "The file is empty.")
    try:
        doc = pymupdf.open(stream=data, filetype="pdf")
    except Exception as exc:  # pymupdf raises various types for garbage input
        raise PDFExtractionError("corrupted", "The file is not a readable PDF.") from exc
    try:
        if doc.needs_pass or doc.is_encrypted:
            raise PDFExtractionError("encrypted", "The PDF is password-protected. Upload an unlocked copy.")
        page_count = doc.page_count
        if page_count == 0:
            raise PDFExtractionError("empty", "The PDF has no pages.")
        if page_count > max_pages:
            raise PDFExtractionError(
                "too_many_pages", f"The PDF has {page_count} pages; the limit is {max_pages}."
            )
        pages: list[PageText] = []
        image_pages = 0
        needs_ocr: list[int] = []
        try:
            for i, page in enumerate(doc, start=1):
                text = page.get_text("text") or ""
                if len(text.strip()) < 20 and page.get_images(full=False):
                    image_pages += 1
                if _needs_ocr(page, text):
                    needs_ocr.append(i)
                pages.append(PageText(number=i, text=text, blocks=_page_blocks(page, i)))
        except PDFExtractionError:
            raise
        except Exception as exc:
            raise PDFExtractionError("corrupted", "The PDF is damaged and could not be read.") from exc

        ocr_done: list[int] = []
        ocr_failure: str | None = None
        if ocr is not None and needs_ocr:
            targets = needs_ocr[:max_ocr_pages]
            try:
                recognized = ocr.recognize([doc[n - 1] for n in targets], dpi=ocr_dpi)
            except Exception as exc:  # noqa: BLE001 - OCR problems must not crash extraction
                recognized = []
                ocr_failure = str(exc) or type(exc).__name__
            for number, result in zip(targets, recognized):
                if result.lines:
                    pages[number - 1] = _ocr_page_text(number, result)
                    ocr_done.append(number)
            image_pages = max(0, image_pages - len(ocr_done))

        total_chars = sum(len(clean_text(p.text)) for p in pages)
        if total_chars < MIN_TEXT_CHARS or image_pages > page_count / 2:
            if image_pages or needs_ocr:
                if ocr is None:
                    detail = "OCR is not available on this server."
                elif ocr_failure:
                    detail = "OCR failed on this PDF."
                else:
                    detail = "OCR could not recognise enough text."
                raise PDFExtractionError("scanned", f"The PDF appears to be scanned images. {detail}")
            raise PDFExtractionError("empty", "The PDF contains no extractable text.")

        meta = doc.metadata or {}
        title = _meaningful_title(meta.get("title")) or _infer_title(pages)
        metadata = PDFMetadata(
            title=title,
            authors=_meaningful_authors(meta.get("author")) or _infer_authors(pages, title),
            publication_year=_find_year(pages, meta.get("creationDate")),
            doi=_find_doi(pages),
            page_count=page_count,
        )
        return ExtractedPDF(metadata=metadata, pages=pages, ocr_pages=tuple(ocr_done))
    finally:
        doc.close()
