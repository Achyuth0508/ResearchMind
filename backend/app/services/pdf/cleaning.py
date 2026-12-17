"""Text normalisation helpers for extracted PDF text."""

from __future__ import annotations

import re
import unicodedata

_LIGATURES = {
    "\ufb00": "ff", "\ufb01": "fi", "\ufb02": "fl", "\ufb03": "ffi", "\ufb04": "ffl",
    "\ufb05": "st", "\ufb06": "st", "\u00ad": "",  # soft hyphen
    "\u2010": "-", "\u2011": "-", "\u2212": "-",
}
_CONTROL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f]")
_HYPHEN_BREAK_RE = re.compile(r"(\w)-[ \t]*\n[ \t]*([a-z])")
_PARA_SPLIT_RE = re.compile(r"\n[ \t]*\n+")

_PAGE_NUM_RE = re.compile(r"^\s*(?:page\s*)?(?:\d{1,4}|(?=[ivxlc])c{0,3}(?:xc|xl|l?x{0,3})(?:ix|iv|v?i{0,3}))"
    r"(?:\s*(?:/|of)\s*\d{1,5})?\s*$", re.I)
_ARXIV_RE = re.compile(r"^\s*arxiv:\s*\d{4}\.\d{4,5}", re.I)
_RUNNING_HEADER_RE = re.compile(
    r"^\s*(?:(?:journal|proceedings|transactions|annals|review|bulletin)\b.{0,80}"
    r"(?:19|20)\d{2}|.{0,60}\bvol(?:ume)?\.?\s*\d+.{0,40})\s*$",
    re.I,
)
_PREPRINT_RE = re.compile(r"^\s*(?:preprint|under review|manuscript submitted)\b.{0,80}$", re.I)


def _normalize_chars(text: str) -> str:
    for src, dst in _LIGATURES.items():
        text = text.replace(src, dst)
    text = unicodedata.normalize("NFKC", text)
    text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\t", " ")
    return _CONTROL_RE.sub("", text)


def clean_text(text: str) -> str:
    """Normalise text, de-hyphenate, unwrap lines; paragraph breaks (blank lines) are kept."""
    if not text:
        return ""
    text = _normalize_chars(text)
    text = _HYPHEN_BREAK_RE.sub(r"\1\2", text)
    paragraphs = []
    for para in _PARA_SPLIT_RE.split(text):
        joined = " ".join(line.strip() for line in para.split("\n") if line.strip())
        joined = re.sub(r" {2,}", " ", joined).strip()
        if joined:
            paragraphs.append(joined)
    return "\n\n".join(paragraphs)


def is_noise_line(line: str) -> bool:
    """True for page numbers, running headers/footers and arXiv stamps."""
    s = line.strip()
    if not s:
        return True
    if _PAGE_NUM_RE.match(s) or _ARXIV_RE.match(s) or _PREPRINT_RE.match(s):
        return True
    if len(s.split()) <= 12 and _RUNNING_HEADER_RE.match(s):
        return True
    return False
