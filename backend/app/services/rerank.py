"""Reranking: a separate stage after candidate fusion, scoring each candidate against the query.

`LocalReranker` is deterministic and runs without network or compiled ML runtimes:
  score = 0.65 * calibrated semantic similarity (active embedding model, if available)
        + 0.35 * lexical, lexical = 0.5 * IDF-weighted query-term coverage + 0.5 * normalised BM25
        + priors for the section/kind of passage the question asks for (methods for "how many participants",
          test statistics for "was it significant", limitation statements for "limitations"/proposals)
        + a small prior for evidence-bearing sections.
Without embeddings it falls back to the lexical score alone.

Why not a BGE cross-encoder: it needs PyTorch or ONNX Runtime, unsigned compiled DLLs that
Windows Smart App Control blocks on the development machine. A cross-encoder can implement the
same `Reranker` protocol later without touching retrieval or generation.
"""
from __future__ import annotations

import math
import re
from dataclasses import replace
from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    from app.services.retrieval import Evidence

STOPWORDS = frozenset(
    "the a an and or of in on for to with by from at as is are was were be been being this that these those "
    "it its into than then there their what which who whom how why when where does do did can could should "
    "would may might will shall about over under between within across among per via not no yes paper papers "
    "study studies research help me my our we you your understand understanding explain tell show give "
    "author authors researcher researchers main describe provide identify happened happen evidence involved possible "
    "based only clearly distinguish propose please answer support supported they them many much observe observed following".split()
)
EVIDENCE_SECTIONS = {"abstract", "methods", "results", "discussion", "conclusion", "limitations"}
SEMANTIC_FLOOR, SEMANTIC_SPAN = 0.55, 0.25  # gemini-embedding-2: unrelated text ~0.50-0.56, relevant ~0.70-0.80


_SUFFIXES = (
    ("ies", "y"), ("ied", "y"), ("sis", "s"), ("ses", "s"), ("ions", ""), ("ion", ""), ("ings", ""), ("ing", ""),
    ("ments", ""), ("ment", ""), ("edly", ""), ("ed", ""), ("ly", ""), ("es", ""), ("s", ""), ("e", ""),
)


def stem(word: str) -> str:
    """Light suffix stripping so inflections meet: hypothesis/hypotheses → hypothes, investigate/
    investigated/investigation → investigat, increase/increased/increasing → increas."""
    for suffix, replacement in _SUFFIXES:
        if len(word) > len(suffix) + 3 and word.endswith(suffix):
            return word[: -len(suffix)] + replacement
    return word


# Short technical identifiers carry meaning in academic text: ERP components (N2, P3), conditions
# (RS, TSD, NS), hypotheses (H1). They are kept even though they are shorter than three letters.
_SHORT_ID_RE = re.compile(r"\b(?:[A-Za-z]\d{1,2}|[A-Z]{2,5}\d{0,2})\b")
_CAPS_STOP = frozenset("or and in of to an as at by is it no on us we if so be do he me my up the for not".split())


def content_terms(text: str) -> set[str]:
    terms = {stem(w) for w in re.findall(r"[a-z][a-z0-9\-]{2,}", text.lower()) if w not in STOPWORDS}
    terms.update(t.lower() for t in _SHORT_ID_RE.findall(text) if t.lower() not in _CAPS_STOP and t.lower() not in STOPWORDS)
    return terms


def calibrate_semantic(similarity: float | None) -> float | None:
    if similarity is None:
        return None
    return max(0.0, min(1.0, (similarity - SEMANTIC_FLOOR) / SEMANTIC_SPAN))


class Reranker(Protocol):
    name: str

    def rerank(self, query: str, candidates: list["Evidence"], intents: set[str] | None = None) -> list["Evidence"]: ...


INTENT_PRIOR = 0.12  # section the question type is normally answered in (Methods for participants, ...)
STATISTICS_PRIOR = 0.06  # passage carries test statistics and the question asks for them
QUANTITY_PRIOR = 0.12  # passage reports counts ("42 healthy students", "n = 20") and the question asks "how many"
EXTENT_PRIOR = 0.12  # passage bounds an effect (baseline, limited, partial) and the question asks "completely ...?"
LIMITATIONS_PRIOR = 0.15  # passage states limitations/open problems and the question asks for them or for proposals


# A few research-writing equivalences (stemmed): a question about returning "to normal" is answered by a
# passage about "baseline"; "divided into groups" by "assigned to groups".
_SYNONYM_GROUPS = (
    ("normal", "baseline"), ("restor", "recover", "recovery"), ("complet", "full"), ("divid", "assign", "allocat"),
    ("participant", "subject", "volunteer", "student"), ("accuracy", "correct"), ("task", "paradigm"),
)
SYNONYMS: dict[str, set[str]] = {}
for _group in _SYNONYM_GROUPS:
    for _term in _group:
        SYNONYMS.setdefault(_term, set()).update(t for t in _group if t != _term)


BM25_K1, BM25_B = 1.2, 0.75


def _token_stems(text: str, abbreviations: dict[str, str]) -> list[str]:
    """Stemmed tokens with repetitions (for term frequency); abbreviations count for their long form too."""
    out: list[str] = []
    for raw in re.findall(r"[A-Za-z][A-Za-z0-9\-]*", text):
        low = raw.lower()
        if low in STOPWORDS:
            continue
        if len(low) >= 3:
            out.append(stem(low))
        elif _SHORT_ID_RE.fullmatch(raw) and low not in _CAPS_STOP:
            out.append(low)
        if low in abbreviations:
            out.extend(stem(w) for w in abbreviations[low].lower().split() if w not in STOPWORDS)
    return out


def _expanded_terms(text: str, abbreviations: dict[str, str]) -> set[str]:
    terms = content_terms(text)
    for short, long in abbreviations.items():
        if short in terms:
            terms |= content_terms(long)
    return terms


class LocalReranker:
    name = "local-hybrid-v2"

    def rerank(self, query: str, candidates: list["Evidence"], intents: set[str] | None = None) -> list["Evidence"]:
        from app.services.query import (
            COUNT_PASSAGE_RE, EXTENT_PASSAGE_RE, LIMITATION_PASSAGE_RE, STAT_PASSAGE_RE, section_intents, wants_extent,
            wants_limitations, wants_quantity, wants_statistics,
        )

        from app.services.statistics import abbreviations as find_abbreviations

        # Papers define abbreviations once ("recovery sleep (RS)") and use only the short form in Results;
        # expanding them lets a question about "recovery sleep" match a passage that says "RS".
        abbreviations = find_abbreviations([c.content for c in candidates])
        query_terms = _expanded_terms(query, abbreviations)
        intents = section_intents(query) if intents is None else intents
        statistical = wants_statistics(query)
        limitations = wants_limitations(query)
        quantity = wants_quantity(query)
        extent = wants_extent(query)
        passage_terms_by_id = {
            item.chunk_id: _expanded_terms(f"{item.heading or ''} {item.content}", abbreviations) for item in candidates
        }
        # Inverse document frequency over the candidate pool: terms every passage shares ("sleep") identify
        # nothing; rare ones ("N2", "P3", "latency") do. Coverage is the IDF-weighted share of query terms.
        n = len(candidates)
        df = {t: sum(1 for terms in passage_terms_by_id.values() if t in terms or SYNONYMS.get(t, set()) & terms) for t in query_terms}
        weights = {t: math.log(1 + (n + 1) / (1 + df[t])) for t in query_terms}
        total = sum(weights.values())
        # BM25 term frequency: a passage that reports "N2 latency" five times is about N2; one that mentions it
        # once in passing is not. Normalised by the best candidate so it blends with coverage in [0, 1].
        token_lists = {item.chunk_id: _token_stems(f"{item.heading or ''} {item.content}", abbreviations) for item in candidates}
        avg_len = sum(len(t) for t in token_lists.values()) / max(1, n)
        bm25 = {}
        for item in candidates:
            tokens = token_lists[item.chunk_id]
            counts: dict[str, int] = {}
            for t in tokens:
                counts[t] = counts.get(t, 0) + 1
            total_bm25 = 0.0
            for t, w in weights.items():
                tf = counts.get(t, 0) + sum(counts.get(x, 0) for x in SYNONYMS.get(t, ()))
                if tf:
                    total_bm25 += w * tf * (BM25_K1 + 1) / (tf + BM25_K1 * (1 - BM25_B + BM25_B * len(tokens) / max(1.0, avg_len)))
            bm25[item.chunk_id] = total_bm25
        top_bm25 = max(bm25.values(), default=0.0) or 1.0
        scored: list[Evidence] = []
        for item in candidates:
            passage_terms = passage_terms_by_id[item.chunk_id]
            coverage = sum(w for t, w in weights.items() if t in passage_terms or SYNONYMS.get(t, set()) & passage_terms) / total if total else 0.0
            semantic = calibrate_semantic(item.semantic_score)
            lexical = 0.5 * coverage + 0.5 * bm25[item.chunk_id] / top_bm25
            score = lexical if semantic is None else 0.65 * semantic + 0.35 * lexical
            if item.section_kind in EVIDENCE_SECTIONS:
                score += 0.03
            if item.section_kind in intents:
                score += INTENT_PRIOR
            if statistical and STAT_PASSAGE_RE.search(item.content):
                score += STATISTICS_PRIOR
            if extent and EXTENT_PASSAGE_RE.search(item.content):
                score += EXTENT_PRIOR
            if quantity and COUNT_PASSAGE_RE.search(item.content):
                score += QUANTITY_PRIOR
            if limitations and LIMITATION_PASSAGE_RE.search(item.content):
                score += LIMITATIONS_PRIOR
            scored.append(replace(item, rerank_score=round(min(1.0, score), 4), term_coverage=round(coverage, 3)))
        return sorted(scored, key=lambda e: e.rerank_score or 0.0, reverse=True)


def get_reranker() -> Reranker:
    return LocalReranker()
