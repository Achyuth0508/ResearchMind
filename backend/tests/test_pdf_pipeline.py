"""Deterministic tests for the PDF pipeline; fixture PDFs are generated in-test with PyMuPDF."""

from __future__ import annotations

import os
import textwrap

import pymupdf
import pytest

from app.services.pdf import (
    PDFExtractionError,
    chunk_sections,
    clean_text,
    detect_sections,
    estimate_tokens,
    extract_abstract,
    extract_pdf,
    is_noise_line,
    process_pdf,
)

BODY = 10
LINE = 13


def _filler(topic: str, n: int) -> list[str]:
    return [
        f"Sentence {i} about {topic} describes the experimental observations in careful detail "
        f"so that the reader can follow the argument without ambiguity."
        for i in range(n)
    ]


class _Writer:
    def __init__(self) -> None:
        self.doc = pymupdf.open()
        self.page = None
        self.y = 0.0
        self._new_page()

    def _new_page(self) -> None:
        self.page = self.doc.new_page(width=595, height=842)
        self.y = 72.0

    def _line(self, text: str, size: float = BODY, bold: bool = False) -> None:
        if self.y > 842 - 90:
            self._finish_page()
            self._new_page()
        self.y += size * 1.3
        self.page.insert_text((72, self.y), text, fontsize=size, fontname="hebo" if bold else "helv")

    def _finish_page(self) -> None:
        self.page.insert_text((290, 842 - 40), str(self.page.number + 1), fontsize=9, fontname="helv")

    def heading(self, text: str) -> None:
        self.y += 10
        self._line(text, size=12, bold=True)
        self.y += 3

    def para(self, text: str, width: int = 95) -> None:
        for line in textwrap.wrap(text, width):
            self._line(line)
        self.y += 8

    def raw_lines(self, lines: list[str]) -> None:
        for line in lines:
            self._line(line)
        self.y += 8

    def page_break(self) -> None:
        self._finish_page()
        self._new_page()

    def save(self, **kw) -> bytes:
        self._finish_page()
        return self.doc.tobytes(**kw)


DOI = "10.1234/jair.2021.5678"


def build_paper() -> bytes:
    w = _Writer()
    w._line("Learning Robust Representations for Scientific Retrieval", size=16, bold=True)
    w._line("Ada Lovelace, Alan Turing", size=11)
    w._line(f"Published 2021. doi:{DOI}", size=9)
    w.y += 12
    w.heading("Abstract")
    w.para("We study robust representations for scientific document retrieval. Our approach improves "
           "recall on three benchmarks while remaining efficient and simple to deploy.")
    w.heading("1 Introduction")
    w.para(" ".join(_filler("motivation", 6)))
    w.raw_lines(["The proposed meth-", "od is evaluated on standard data sets and compared to baselines."])
    w.heading("2 Methodology")
    w.para(" ".join(_filler("methods", 30)))  # long; crosses onto page 2
    w.heading("3 Results")
    w.para(" ".join(_filler("results", 8)))
    w.page_break()
    w.heading("4 Discussion")
    w.para(" ".join(_filler("discussion", 8)))
    w.heading("5 Limitations")
    w.para(" ".join(_filler("limitations", 4)))
    w.heading("References")
    w.para("[1] A. Author. A reference title about retrieval. Journal of Retrieval, 2019.")
    w.para("[2] B. Author. Another reference about dense vectors. Proceedings of SIGIR, 2020.")
    return w.save()


@pytest.fixture(scope="module")
def paper() -> bytes:
    return build_paper()


def test_metadata(paper: bytes) -> None:
    pdf = extract_pdf(paper)
    md = pdf.metadata
    assert md.title == "Learning Robust Representations for Scientific Retrieval"
    assert md.doi == DOI
    assert md.publication_year == 2021
    assert md.page_count == len(pdf.pages) >= 3
    assert any(b.is_bold and b.font_size == 16 for b in pdf.pages[0].blocks)


def test_sections_and_pages(paper: bytes) -> None:
    pdf = extract_pdf(paper)
    sections = detect_sections(pdf)
    kinds = [s.kind for s in sections]
    assert kinds[-6:] == ["introduction", "methods", "results", "discussion", "limitations", "references"]
    assert "abstract" in kinds
    by_kind = {s.kind: s for s in sections}
    assert by_kind["introduction"].heading == "1 Introduction"
    assert by_kind["introduction"].page_start == 1
    methods = by_kind["methods"]
    assert methods.page_start == 1 and methods.page_end == 2
    assert by_kind["discussion"].page_start == 3
    assert [s.ordinal for s in sections] == list(range(len(sections)))
    # Noise removed, hyphenation fixed.
    assert "method is evaluated" in by_kind["introduction"].content
    for s in sections:
        assert not any(is_noise_line(l) for l in s.content.split("\n\n"))
    abstract = extract_abstract(sections)
    assert abstract is not None and abstract.startswith("We study robust representations")
    assert "Introduction" not in abstract


def test_chunks(paper: bytes) -> None:
    doc = process_pdf(paper)
    assert doc.abstract and doc.abstract.startswith("We study")
    assert doc.chunks
    ref_ord = next(s.ordinal for s in doc.sections if s.kind == "references")
    assert all(c.section_ordinal != ref_ord and c.section_kind != "references" for c in doc.chunks)
    assert [c.ordinal for c in doc.chunks] == list(range(len(doc.chunks)))
    for c in doc.chunks:
        assert c.token_count == estimate_tokens(c.content) <= 500
        if sum(x.section_ordinal == c.section_ordinal for x in doc.chunks) > 1:
            assert c.token_count >= 20
        assert c.page_start <= c.page_end
    sec_pages = {s.ordinal: (s.page_start, s.page_end) for s in doc.sections}
    for c in doc.chunks:
        lo, hi = sec_pages[c.section_ordinal]
        assert lo <= c.page_start and c.page_end <= hi
    # Methods crosses the page break: early chunk on page 1 only, last chunk reaches page 2.
    m = [c for c in doc.chunks if c.section_kind == "methods"]
    assert len(m) >= 2
    assert m[0].page_start == m[0].page_end == 1
    assert m[-1].page_end == 2
    assert all(c.page_start == c.page_end == 2 for c in doc.chunks if c.section_kind == "results")
    disc = [c for c in doc.chunks if c.section_kind == "discussion"]
    assert disc and all(c.page_start == c.page_end == 3 for c in disc)


def test_chunk_overlap_and_limits(paper: bytes) -> None:
    sections = detect_sections(extract_pdf(paper))
    chunks = chunk_sections(sections, target_tokens=120, max_tokens=160, overlap_tokens=30)
    methods = [c for c in chunks if c.section_kind == "methods"]
    assert len(methods) >= 3
    for a, b in zip(methods, methods[1:]):
        tail_words = a.content.split()[-5:]
        assert " ".join(tail_words) in b.content  # overlap present
    assert all(c.token_count <= 160 for c in chunks)


def test_no_headings_single_other_section() -> None:
    w = _Writer()
    w.para(" ".join(_filler("plain", 10)))
    sections = detect_sections(extract_pdf(w.save()))
    assert len(sections) == 1 and sections[0].kind == "other" and sections[0].heading is None


def test_inline_abstract() -> None:
    w = _Writer()
    w._line("A Short Paper On Inline Abstracts", size=18, bold=True)
    w.para("Abstract: We show that inline abstracts are detected correctly by the pipeline. "
           + " ".join(_filler("abstract", 2)))
    w.heading("1 Introduction")
    w.para(" ".join(_filler("intro", 4)))
    sections = detect_sections(extract_pdf(w.save()))
    assert extract_abstract(sections).startswith("We show that inline abstracts")


# error cases

def _code(data: bytes) -> str:
    with pytest.raises(PDFExtractionError) as ei:
        extract_pdf(data)
    assert str(ei.value)
    return ei.value.code


def test_corrupted() -> None:
    assert _code(os.urandom(4096)) == "corrupted"
    assert _code(b"%PDF-1.7\nnot really a pdf") == "corrupted"


def test_encrypted(paper: bytes) -> None:
    doc = pymupdf.open(stream=paper, filetype="pdf")
    data = doc.tobytes(encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw="secret", owner_pw="owner")
    assert _code(data) == "encrypted"


def test_empty() -> None:
    doc = pymupdf.open()
    doc.new_page()
    doc.new_page()
    assert _code(doc.tobytes()) == "empty"


def test_scanned() -> None:
    doc = pymupdf.open()
    page = doc.new_page()
    pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 50, 50), False)
    pix.set_rect(pix.irect, (200, 200, 200))
    page.insert_image(page.rect, pixmap=pix)
    with pytest.raises(PDFExtractionError) as ei:
        extract_pdf(doc.tobytes())
    assert ei.value.code == "scanned" and "OCR" in str(ei.value)


def test_too_many_pages(paper: bytes) -> None:
    with pytest.raises(PDFExtractionError) as ei:
        extract_pdf(paper, max_pages=1)
    assert ei.value.code == "too_many_pages"


# cleaning

def test_clean_text() -> None:
    raw = "The \ufb01rst e\ufb00ect of the meth-\nod was\nsigni\ufb01cant.\x07\n\n  Second   para-\n graph."
    assert clean_text(raw) == "The first effect of the method was significant.\n\nSecond paragraph."
    assert clean_text("well-\nKnown") == "well- Known"  # capitalised continuation kept as-is


def test_noise_lines() -> None:
    for s in ["12", "Page 3 of 10", "iv", "arXiv:2101.01234v2 [cs.CL] 4 Jan 2021",
              "Journal of Machine Learning Research 2021"]:
        assert is_noise_line(s), s
    for s in ["1 Introduction", "civil engineering results", "We propose a new method."]:
        assert not is_noise_line(s), s


def _image_only_paper() -> bytes:
    """Render a text page to an image and embed only the image (simulates a scanned paper)."""
    source = pymupdf.open()
    page = source.new_page()
    page.insert_text((72, 100), "Abstract", fontsize=18)
    page.insert_text((72, 140), "Sleep deprivation reduced recall accuracy in adolescents.", fontsize=14)
    page.insert_text((72, 170), "Participants who slept eight hours remembered more words.", fontsize=14)
    pix = page.get_pixmap(dpi=200)
    scanned = pymupdf.open()
    scanned.new_page().insert_image(scanned[0].rect, pixmap=pix)
    return scanned.tobytes()


def test_ocr_extracts_scanned_page_with_page_number() -> None:
    from app.services.pdf.ocr import get_ocr_engine

    engine = get_ocr_engine("auto")
    if engine is None:
        pytest.skip("No local OCR engine (Windows OCR / Tesseract) on this machine.")
    result = extract_pdf(_image_only_paper(), ocr=engine)
    assert result.ocr_pages == (1,)
    text = " ".join(p.text for p in result.pages).lower()
    assert "recall accuracy" in text and "adolescents" in text
    assert result.pages[0].number == 1


class _FailingOcr:
    def recognize(self, pages, dpi):  # noqa: ANN001, ANN201
        raise RuntimeError("engine crashed")


def test_ocr_failure_is_reported_not_marked_successful() -> None:
    with pytest.raises(PDFExtractionError) as ei:
        extract_pdf(_image_only_paper(), ocr=_FailingOcr())
    assert ei.value.code == "scanned" and "OCR failed" in str(ei.value)


def test_text_pdf_never_invokes_ocr(paper: bytes) -> None:
    result = extract_pdf(paper, ocr=_FailingOcr())  # would raise if OCR were called
    assert result.ocr_pages == ()
