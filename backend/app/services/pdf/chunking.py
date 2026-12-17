"""Section-aware chunking with overlap and per-chunk page attribution."""

from __future__ import annotations

import math
import re
from dataclasses import dataclass

from app.services.pdf.sections import Section

MIN_CHUNK_TOKENS = 20
_SENTENCE_RE = re.compile(r"(?<=[.!?])[\"')\]]?\s+(?=[A-Z0-9\"'(\[])")


@dataclass(frozen=True)
class Chunk:
    ordinal: int
    content: str
    page_start: int
    page_end: int
    section_ordinal: int
    section_kind: str
    heading: str | None
    token_count: int


def estimate_tokens(text: str) -> int:
    """Cheap token estimate (~1.3 tokens per whitespace word)."""
    words = len(text.split())
    return math.ceil(words * 1.3) if words else 0


def _words_for_tokens(tokens: int) -> int:
    return max(1, int(tokens / 1.3))


def _units(section: Section, max_tokens: int) -> list[tuple[int, str]]:
    """Split section into (page, text) units each <= max_tokens: paragraphs, then sentences, then words."""
    paras = list(section.paragraphs) or [
        (section.page_start, p) for p in section.content.split("\n\n") if p.strip()
    ]
    out: list[tuple[int, str]] = []
    for page, para in paras:
        if estimate_tokens(para) <= max_tokens:
            out.append((page, para))
            continue
        for sent in _SENTENCE_RE.split(para):
            sent = sent.strip()
            if not sent:
                continue
            if estimate_tokens(sent) <= max_tokens:
                out.append((page, sent))
            else:
                words = sent.split()
                step = _words_for_tokens(max_tokens)
                out.extend((page, " ".join(words[i : i + step])) for i in range(0, len(words), step))
    return out


def _tail(units: list[tuple[int, str]], overlap_tokens: int) -> list[tuple[int, str]]:
    """Trailing text of the previous chunk, about overlap_tokens long (whole sentences when possible)."""
    if overlap_tokens <= 0 or not units:
        return []
    page, text = units[-1]
    sentences = [s for s in _SENTENCE_RE.split(text) if s.strip()]
    picked: list[str] = []
    for s in reversed(sentences):
        if estimate_tokens(" ".join([s, *picked])) > overlap_tokens:
            break
        picked.insert(0, s)
    if not picked:
        words = text.split()
        picked = [" ".join(words[-_words_for_tokens(overlap_tokens) :])]
    return [(page, " ".join(picked))]


def chunk_sections(
    sections: list[Section],
    target_tokens: int = 350,
    max_tokens: int = 500,
    overlap_tokens: int = 50,
) -> list[Chunk]:
    if not 0 < target_tokens <= max_tokens:
        raise ValueError("require 0 < target_tokens <= max_tokens")
    overlap_tokens = max(0, min(overlap_tokens, target_tokens // 2))
    chunks: list[Chunk] = []
    for section in sections:
        if section.kind == "references":
            continue
        unit_limit = max_tokens - overlap_tokens
        groups: list[list[tuple[int, str]]] = []
        current: list[tuple[int, str]] = []
        cur_tokens = 0
        fresh = 0  # tokens of non-overlap content in current
        for unit in _units(section, unit_limit):
            t = estimate_tokens(unit[1])
            if fresh and (cur_tokens + t > max_tokens or cur_tokens >= target_tokens):
                groups.append(current)
                current = _tail(current, overlap_tokens)
                cur_tokens = sum(estimate_tokens(x) for _, x in current)
                fresh = 0
            current.append(unit)
            cur_tokens += t
            fresh += t
        if fresh:
            if groups and fresh < MIN_CHUNK_TOKENS:
                merged = groups[-1] + current[len(_tail(groups[-1], overlap_tokens)) :]
                if sum(estimate_tokens(x) for _, x in merged) <= max_tokens:
                    groups[-1] = merged
                else:
                    groups.append(current)
            else:
                groups.append(current)

        made: list[tuple[str, int, int, int]] = []
        for g in groups:
            content = "\n\n".join(x for _, x in g).strip()
            if not content:
                continue
            pages = [p for p, _ in g]
            made.append((content, min(pages), max(pages), estimate_tokens(content)))
        if len(made) > 1:
            made = [m for m in made if m[3] >= MIN_CHUNK_TOKENS] or made[:1]
        for content, ps, pe, tok in made:
            chunks.append(
                Chunk(
                    ordinal=len(chunks),
                    content=content,
                    page_start=ps,
                    page_end=pe,
                    section_ordinal=section.ordinal,
                    section_kind=section.kind,
                    heading=section.heading,
                    token_count=tok,
                )
            )
    return chunks
