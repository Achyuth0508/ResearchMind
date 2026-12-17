"""Heuristic section detection over styled PDF lines."""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field

from app.services.pdf.cleaning import clean_text, is_noise_line
from app.services.pdf.extraction import ExtractedPDF, TextBlock, body_font_size

SECTION_KINDS = (
    "abstract", "introduction", "background", "methods", "results",
    "discussion", "conclusion", "limitations", "references", "other",
)


@dataclass(frozen=True)
class Section:
    ordinal: int
    kind: str
    heading: str | None
    page_start: int
    page_end: int
    content: str
    # Internal: cleaned (page, paragraph) pairs used by the chunker for page attribution.
    paragraphs: tuple[tuple[int, str], ...] = field(default=(), compare=False, repr=False)


# Order matters: first match wins.
_KIND_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("abstract", re.compile(r"^(?:abstract|summary)\b")),
    ("references", re.compile(r"^(?:references|bibliography|works cited|literature cited|reference list)\b")),
    ("limitations", re.compile(r"\b(?:limitations?|threats to validity)\b")),
    ("conclusion", re.compile(r"\b(?:conclusions?|concluding remarks|future work|summary and)\b")),
    ("introduction", re.compile(r"^(?:introduction|overview|motivation)\b")),
    ("background", re.compile(r"\b(?:related work|background|literature review|prior work|preliminaries|review of)\b")),
    ("methods", re.compile(
        r"\b(?:(?:statistical|data|erp|eeg|image|imaging|power) analys[ie]s|statistics|methods?|methodology|materials and methods|experimental (?:setup|design|procedure)|approach|"
        r"proposed (?:method|approach|model|framework)|study design|data collection|participants|"
        r"model|framework|implementation)\b")),
    ("results", re.compile(r"\b(?:results?|findings|experiments?|evaluation|empirical)\b")),
    ("discussion", re.compile(r"\b(?:discussion|analysis|implications)\b")),
]
_KNOWN_EXACT = re.compile(
    r"^(?:abstract|introduction|background|related work|methods?|methodology|materials and methods|"
    r"results?|discussion|conclusions?|limitations|references|bibliography|acknowledge?ments?|appendix)$",
    re.I,
)
_NUMBER_PREFIX = re.compile(r"^(?:(?:\d{1,2}(?:\.\d{1,2}){0,3}\.?)|(?:[IVX]{1,5}\.)|(?:[A-H]\.))\s+(?=[A-Z])")
_INLINE_ABSTRACT = re.compile(r"^\s*abstract\s*[\.:\u2014\u2013-]\s*(\S.*)$", re.I)


_SECTION_NUMBER = re.compile(r"^\s*(\d{1,2})((?:\.\d{1,2}){0,3})\.?\s+(?=[A-Z])")
# A subsection keeps its own kind only for these; otherwise "3.2.1 The N2 component" is part of Results.
_OVERRIDING_SUBSECTION_KINDS = {"limitations", "conclusion", "references"}
_STRUCTURED_LABEL = re.compile(
    r"^(?:background|introduction|objectives?|aims?|purpose|context|methods?|methodology|design|setting|"
    r"participants|results?|findings|discussion|conclusions?|interpretation|significance)\s*:\s*\S",
    re.I,
)
_KEYWORDS_LINE = re.compile(r"^(?:key\s?words?|index terms)\b", re.I)


def section_number(heading: str | None) -> tuple[str, int] | None:
    """('3', depth) for '3.2.1 The N2 component'; None for unnumbered headings."""
    m = _SECTION_NUMBER.match(heading or "")
    if not m:
        return None
    return m.group(1), m.group(2).count(".")


def inherit_kinds(drafts: list["_Draft"]) -> None:
    """Numbered subsections inherit the kind of their top-level section: '3.1.2 The N2 component' under
    '3. Results' is results, '2.5 Data analysis' under '2. Materials and methods' is methods. Found in the
    real-paper evaluation, where results subsections were labelled 'other' and statistics sections
    'discussion', which removed them from section-aware retrieval and verification."""
    top: dict[str, str] = {}
    for d in drafts:
        number = section_number(d.heading)
        if number is None:
            continue
        major, depth = number
        if depth == 0:
            top[major] = d.kind
            continue
        parent = top.get(major)
        if parent and parent != "other" and d.kind not in _OVERRIDING_SUBSECTION_KINDS:
            d.kind = parent


def split_structured_abstract(front: "_Draft") -> list["_Draft"]:
    """Front matter without an 'Abstract' heading but with a structured abstract ('Introduction: ...',
    'Methods: ...', 'Results: ...') — common in journal layouts. Returns [front, abstract, rest]."""
    labelled = [i for i, (_, lines) in enumerate(front.paragraphs) if _STRUCTURED_LABEL.match(" ".join(lines))]
    if len(labelled) < 2:
        return [front]
    start = labelled[0]
    end = next(
        (i for i, (_, lines) in enumerate(front.paragraphs) if i > start and _KEYWORDS_LINE.match(" ".join(lines))),
        len(front.paragraphs),
    )
    abstract = _Draft("abstract", "Abstract", front.paragraphs[start][0], front.paragraphs[start:end])
    rest = _Draft("other", None, front.paragraphs[end][0], front.paragraphs[end:]) if end < len(front.paragraphs) else None
    head = _Draft(front.kind, front.heading, front.page_start, front.paragraphs[:start])
    return [d for d in (head, abstract, rest) if d is not None and (d.paragraphs or d.heading)]


def classify_heading(heading: str) -> str:
    h = _NUMBER_PREFIX.sub("", heading).strip().lower()
    h = re.sub(r"[^a-z ]+", " ", h)
    h = " ".join(h.split())
    for kind, pat in _KIND_PATTERNS:
        if pat.search(h):
            return kind
    return "other"


def _is_heading(b: TextBlock, body: float) -> bool:
    text = b.text.strip()
    words = text.split()
    if not words or len(words) > 12 or len(text) > 120:
        return False
    if text.endswith((",", ";")) or not re.search(r"[A-Za-z]{3}", text):
        return False
    bare = _NUMBER_PREFIX.sub("", text).strip().rstrip(".:")
    styled = b.is_bold or b.font_size > body + 0.9
    numbered = bool(_NUMBER_PREFIX.match(text))
    known = bool(_KNOWN_EXACT.match(bare))
    if known and (styled or len(words) <= 3 and text[0].isupper()):
        return True
    if styled and numbered and bare[:1].isupper():
        return True
    return False


def _repeated_lines(pdf: ExtractedPDF) -> set[str]:
    """Lines repeated on many pages (running headers/footers)."""
    n = len(pdf.pages)
    if n < 3:
        return set()
    counts: Counter[str] = Counter()
    for p in pdf.pages:
        counts.update({re.sub(r"\d+", "#", b.text.strip()) for b in p.blocks})
    return {t for t, c in counts.items() if c >= max(3, n * 0.5) and len(t) < 120}


@dataclass
class _Draft:
    kind: str
    heading: str | None
    page_start: int
    paragraphs: list[tuple[int, list[str]]] = field(default_factory=list)


def detect_sections(pdf: ExtractedPDF) -> list[Section]:
    body = body_font_size(pdf.pages)
    repeated = _repeated_lines(pdf)
    title = (pdf.metadata.title or "").strip().lower()
    first_page = pdf.pages[0].number if pdf.pages else 1
    drafts: list[_Draft] = [_Draft(kind="other", heading=None, page_start=first_page)]
    found_heading = False

    for page in pdf.pages:
        last_block: int | None = None
        for b in page.blocks:
            text = b.text.strip()
            if is_noise_line(text) or re.sub(r"\d+", "#", text) in repeated:
                continue
            cur = drafts[-1]
            m = _INLINE_ABSTRACT.match(text)
            if m and not any(d.kind == "abstract" for d in drafts):
                drafts.append(_Draft("abstract", "Abstract", page.number, [(page.number, [m.group(1)])]))
                found_heading, last_block = True, b.block_index
                continue
            if _is_heading(b, body) and not (page.number == first_page and title and text.lower() in title):
                drafts.append(_Draft(classify_heading(text), text, page.number))
                found_heading, last_block = True, None
                continue
            if cur.paragraphs and last_block == b.block_index and cur.paragraphs[-1][0] == page.number:
                cur.paragraphs[-1][1].append(text)
            else:
                cur.paragraphs.append((page.number, [text]))
            last_block = b.block_index

    if not found_heading:
        drafts = [_Draft("other", None, first_page, drafts[0].paragraphs)]
    else:
        front = drafts[0]
        if front.paragraphs and re.search(r"\babstract\b", " ".join(" ".join(l) for _, l in front.paragraphs[:3]), re.I):
            front.kind = "abstract"
        elif not any(d.kind == "abstract" for d in drafts):
            drafts = split_structured_abstract(front) + drafts[1:]
        inherit_kinds(drafts)

    sections: list[Section] = []
    for d in drafts:
        paras = tuple(
            (pg, c) for pg, lines in d.paragraphs if (c := clean_text("\n".join(lines)))
        )
        if not paras and d.heading is None:
            continue
        pages = [pg for pg, _ in paras] or [d.page_start]
        sections.append(
            Section(
                ordinal=len(sections),
                kind=d.kind,
                heading=d.heading,
                page_start=min([d.page_start, *pages]),
                page_end=max(pages),
                content="\n\n".join(c for _, c in paras),
                paragraphs=paras,
            )
        )
    return sections


def extract_abstract(sections: list[Section]) -> str | None:
    for s in sections:
        if s.kind == "abstract" and s.content.strip():
            text = s.content.strip()
            text = re.sub(r"^abstract\s*[\.:\u2014\u2013-]?\s*", "", text, flags=re.I)
            if len(text) > 3000:
                cut = text[:3000]
                text = cut[: cut.rfind(". ") + 1] or cut
            return text or None
    return None
