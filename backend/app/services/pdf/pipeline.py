"""End-to-end PDF -> metadata, abstract, sections, chunks."""

from __future__ import annotations

from dataclasses import dataclass, field

from app.services.pdf.chunking import Chunk, chunk_sections
from app.services.pdf.extraction import PDFExtractionError, PDFMetadata, extract_pdf
from app.services.pdf.sections import Section, detect_sections, extract_abstract

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from app.services.pdf.ocr import OcrEngine

EXTRACTION_VERSION = 2  # 2: OCR for image-only pages, configurable chunking
MAX_TEXT_CHARS = 3_000_000  # ~1,500 dense pages; bounds memory, chunk count and embedding cost

__all__ = ["EXTRACTION_VERSION", "PipelineConfig", "ProcessedDocument", "process_pdf", "PDFExtractionError"]


@dataclass(frozen=True)
class PipelineConfig:
    chunk_target_tokens: int = 350
    chunk_max_tokens: int = 500
    chunk_overlap_tokens: int = 50
    max_pages: int = 500
    ocr: "OcrEngine | None" = None
    ocr_max_pages: int = 100
    ocr_dpi: int = 300


@dataclass(frozen=True)
class ProcessedDocument:
    metadata: PDFMetadata
    abstract: str | None
    sections: list[Section]
    chunks: list[Chunk]
    ocr_pages: tuple[int, ...] = field(default=())


def process_pdf(data: bytes, config: PipelineConfig | None = None) -> ProcessedDocument:
    """Run the full pipeline. Raises PDFExtractionError for unusable PDFs."""
    config = config or PipelineConfig()
    pdf = extract_pdf(
        data, max_pages=config.max_pages, ocr=config.ocr, max_ocr_pages=config.ocr_max_pages, ocr_dpi=config.ocr_dpi
    )
    if sum(len(page.text) for page in pdf.pages) > MAX_TEXT_CHARS:
        raise PDFExtractionError("too_much_text", "The PDF contains too much text to process.")
    sections = detect_sections(pdf)
    return ProcessedDocument(
        metadata=pdf.metadata,
        abstract=extract_abstract(sections),
        sections=sections,
        chunks=chunk_sections(
            sections,
            target_tokens=config.chunk_target_tokens,
            max_tokens=config.chunk_max_tokens,
            overlap_tokens=config.chunk_overlap_tokens,
        ),
        ocr_pages=pdf.ocr_pages,
    )
