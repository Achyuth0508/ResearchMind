"""PDF extraction, cleaning, section detection and chunking (pure functions, no I/O)."""

from app.services.pdf.chunking import Chunk, chunk_sections, estimate_tokens
from app.services.pdf.cleaning import clean_text, is_noise_line
from app.services.pdf.extraction import (
    ExtractedPDF,
    PageText,
    PDFExtractionError,
    PDFMetadata,
    TextBlock,
    extract_pdf,
)
from app.services.pdf.pipeline import EXTRACTION_VERSION, ProcessedDocument, process_pdf
from app.services.pdf.sections import SECTION_KINDS, Section, detect_sections, extract_abstract

__all__ = [
    "Chunk", "chunk_sections", "estimate_tokens", "clean_text", "is_noise_line",
    "ExtractedPDF", "PageText", "PDFExtractionError", "PDFMetadata", "TextBlock", "extract_pdf",
    "EXTRACTION_VERSION", "ProcessedDocument", "process_pdf",
    "SECTION_KINDS", "Section", "detect_sections", "extract_abstract",
]
