"""Free, local OCR for image-only PDF pages, behind a small interface.

Engines:
- WindowsOcrEngine: the OCR engine built into Windows 10/11 (Windows.Media.Ocr), driven by a
  PowerShell script. No download, no service, no cost. Requires an installed OCR language.
- TesseractOcrEngine: PyMuPDF's Tesseract integration, used when Tesseract is installed (e.g. on
  Linux/macOS). Not installed on the current dev machine.

Only pages without a usable text layer are OCR'd (see extraction.py).
"""
from __future__ import annotations

import json
import logging
import os
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Protocol

import pymupdf

logger = logging.getLogger(__name__)
SCRIPT = Path(__file__).with_name("windows_ocr.ps1")


@dataclass(frozen=True)
class OcrLine:
    text: str
    y: float  # top, in PDF points
    height: float  # approximate glyph height, in PDF points


@dataclass(frozen=True)
class OcrPage:
    lines: list[OcrLine]
    error: str | None = None


class OcrEngine(Protocol):
    name: str

    def recognize(self, pages: list[pymupdf.Page], dpi: int) -> list[OcrPage]: ...


class OcrUnavailableError(Exception):
    pass


@dataclass
class WindowsOcrEngine:
    language: str = ""
    seconds_per_page: float = 15.0
    name: str = "windows"

    def recognize(self, pages: list[pymupdf.Page], dpi: int) -> list[OcrPage]:
        if not pages:
            return []
        scale = 72.0 / dpi
        with tempfile.TemporaryDirectory(prefix="rm-ocr-") as folder:
            paths = []
            for index, page in enumerate(pages):
                path = os.path.join(folder, f"page-{index}.png")
                page.get_pixmap(dpi=dpi, colorspace=pymupdf.csGRAY).save(path)
                paths.append(path)
            manifest = os.path.join(folder, "manifest.json")
            with open(manifest, "w", encoding="utf-8") as handle:
                json.dump(paths, handle)
            try:
                completed = subprocess.run(
                    ["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                     "-File", str(SCRIPT), manifest, self.language],
                    capture_output=True, text=True, encoding="utf-8",
                    timeout=30 + self.seconds_per_page * len(pages),
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
            except (subprocess.TimeoutExpired, OSError) as exc:
                raise OcrUnavailableError(f"Windows OCR did not complete: {type(exc).__name__}") from exc
        try:
            payload = json.loads(completed.stdout.strip() or "null")
        except json.JSONDecodeError as exc:
            raise OcrUnavailableError("Windows OCR returned unreadable output.") from exc
        if isinstance(payload, dict) and payload.get("fatal"):
            raise OcrUnavailableError(str(payload["fatal"]))
        if completed.returncode != 0 or not isinstance(payload, list) or len(payload) != len(pages):
            raise OcrUnavailableError("Windows OCR failed.")
        results = []
        for item in payload:
            lines = [
                OcrLine(text=str(line.get("text") or "").strip(), y=float(line.get("y") or 0) * scale,
                        height=float(line.get("h") or 0) * scale)
                for line in (item.get("lines") or [])
                if str(line.get("text") or "").strip()
            ]
            results.append(OcrPage(lines=lines, error=item.get("error")))
        return results


@dataclass
class TesseractOcrEngine:
    language: str = "eng"
    name: str = "tesseract"

    def recognize(self, pages: list[pymupdf.Page], dpi: int) -> list[OcrPage]:
        results = []
        for page in pages:
            try:
                textpage = page.get_textpage_ocr(language=self.language or "eng", dpi=dpi, full=True)
                data = page.get_text("dict", textpage=textpage)
            except Exception as exc:  # noqa: BLE001
                results.append(OcrPage(lines=[], error=type(exc).__name__))
                continue
            lines = []
            for block in data.get("blocks", []):
                for line in block.get("lines", []):
                    text = "".join(span.get("text", "") for span in line.get("spans", [])).strip()
                    if text:
                        size = max((span.get("size", 0) for span in line.get("spans", [])), default=0)
                        lines.append(OcrLine(text=text, y=float(line["bbox"][1]), height=float(size) * 0.7))
            results.append(OcrPage(lines=lines))
        return results


def _windows_ocr_available() -> bool:
    return sys.platform == "win32" and SCRIPT.exists() and shutil.which("powershell") is not None


def _tesseract_available() -> bool:
    return shutil.which("tesseract") is not None or bool(os.environ.get("TESSDATA_PREFIX"))


@lru_cache
def get_ocr_engine(mode: str = "auto", language: str = "") -> OcrEngine | None:
    """Resolve the configured engine; None means OCR is disabled/unavailable."""
    mode = (mode or "auto").lower()
    if mode == "none":
        return None
    if mode in {"auto", "windows"} and _windows_ocr_available():
        return WindowsOcrEngine(language=language)
    if mode in {"auto", "tesseract"} and _tesseract_available():
        return TesseractOcrEngine(language=language or "eng")
    if mode != "auto":
        logger.warning("Configured OCR engine %r is not available on this machine.", mode)
    return None
