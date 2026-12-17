"""Deterministic statistical-interpretation checks for claim verification.

Academic answers go wrong in predictable ways that a semantic verifier (an LLM) does not reliably catch:
  * a non-significant trend (p = 0.11, "tended to") reported as a significant effect;
  * a significant result reported as "no change";
  * improvement relative to an impaired state reported as complete recovery to baseline;
  * an abstract/discussion sentence ("a significant decrease in N2 latency") repeated as a finding when
    the paper's own Results report the same comparison as non-significant — a source-internal
    inconsistency that must be surfaced, not hidden.

Every p-value is attached to the clause that precedes it ("N2 latency (p = 0.01) increased significantly
and showed a decreasing trend after the 8 h RS (p = 0.11)" yields two segments with different labels).
Labels: significant · trend · null · unlabelled. No confidence numbers are produced.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass
from typing import Any

from app.services.rerank import content_terms

P_VALUE_RE = re.compile(r"\bp\s*(<|>|=|≤|≥|&lt;|&gt;)\s*(0?\.\d+|1(?:\.0+)?)\b", re.I)
TREND_RE = re.compile(
    r"\b(?:trend(?:ed|ing|s)?|tended to|tendency|marginal(?:ly)?(?: significant)?|approach(?:ed|ing) significance|"
    r"borderline)\b",
    re.I,
)
NULL_RE = re.compile(
    r"\b(?:no (?:statistically )?significant|not (?:statistically )?significant|non-?significant|n\.s\.|"
    r"did not (?:reach|differ|change|affect|alter|reduce|increase|improve|impair|decrease)|no (?:main |interaction )?"
    r"effects? (?:of|on|for)|no (?:difference|change)s?|were not significant|was not significant|"
    r"differences? (?:were|was) not)\b",
    re.I,
)
SIGNIFICANT_RE = re.compile(r"\bsignifican(?:t|tly|ce)\b", re.I)
NEGATION_NEAR_RE = re.compile(r"\b(?:no|not|non|without|nor|n't)\b", re.I)
COMPLETE_RECOVERY_RE = re.compile(
    r"\b(?:complete(?:ly)?|full(?:y)?|entire(?:ly)?|total(?:ly)?) (?:recover\w*|restor\w*|reversed?|normali[sz]\w*)|"
    r"\b(?:recover\w*|restor\w*|returned|came back) (?:completely|fully|entirely)\b|"
    r"\b(?:return\w*|back) to (?:the )?(?:baseline|normal|pre-?\w+|control) (?:levels?|values?|performance)?|"
    r"\b(?:no longer|not) (?:impaired|different from (?:baseline|controls?))\b|\bfull recovery\b|\bcomplete recovery\b",
    re.I,
)
BASELINE_EQUIVALENCE_RE = re.compile(
    r"\b(?:returned to (?:the )?(?:baseline|normal|pre-?\w+)|comparable to (?:the )?(?:baseline|controls?)|"
    r"(?:no|not) (?:significant(?:ly)? )?differ\w* (?:from|compared (?:with|to)|relative to) (?:the )?(?:baseline|"
    r"pre-?\w+|controls?|normal|rested)|(?:fully|completely) (?:recovered|restored))\b",
    re.I,
)
PARTIAL_RE = re.compile(
    r"\b(?:partial(?:ly)?|limited|did not fully|not fully|incomplete(?:ly)?|attenuat\w*|only (?:partly|partially)|"
    r"remained (?:impaired|below|lower|higher|elevated))\b",
    re.I,
)
ATTRIBUTION_RE = re.compile(
    r"\b(?:the authors? (?:state|claim|report|conclude|write|describe|suggest)s?|according to the (?:abstract|"
    r"discussion|authors?|conclusion)|the (?:abstract|discussion|conclusion) (?:states?|claims?|reports?|says?))\b",
    re.I,
)
CLAUSE_SPLIT_RE = re.compile(r";|\b(?:but|whereas|while|although|however)\b|,\s(?=(?:and|whereas|while)\b)", re.I)
DIRECTION_UP = ("increas", "improv", "higher", "greater", "enhanc", "longer", "rise", "rose", "elevat", "restor", "recover")
DIRECTION_DOWN = ("decreas", "reduc", "lower", "impair", "declin", "shorter", "drop", "fell", "worsen", "slow")
# Words that describe the statistic rather than the measure; they must not count as "same measure".
STAT_WORDS = {
    "signific", "significantli", "significant", "trend", "tend", "tended", "effect", "main", "interact", "differ",
    "differenc", "statist", "statisticalli", "show", "showed", "observ", "found", "report", "result", "p", "f",
    "after", "befor", "dure", "follow", "compar", "group", "state", "condit", "induc", "chang", "also", "both",
    "increas", "decreas", "improv", "reduc", "higher", "lower", "restor", "recover", "marginal", "marginalli",
    "there", "wa", "were", "abl", "us", "particip", "subject", "time", "h", "hour", "ms",
}


@dataclass(frozen=True)
class StatSegment:
    text: str
    label: str  # significant | trend | null | unlabelled
    p_values: tuple[str, ...]
    direction: int  # +1 up, -1 down, 0 unknown


def _p_float(op: str, value: str) -> tuple[str, float]:
    op = {"&lt;": "<", "&gt;": ">", "≤": "<", "≥": ">"}.get(op, op)
    return op, float(value if not value.startswith(".") else "0" + value)


def _direction(text: str) -> int:
    low = text.lower()
    up = any(w in low for w in DIRECTION_UP)
    down = any(w in low for w in DIRECTION_DOWN)
    return 1 if up and not down else -1 if down and not up else 0


def label_text(text: str, p_values: list[tuple[str, float]] | None = None) -> str:
    p_values = p_values or []
    if TREND_RE.search(text):
        return "trend"
    if NULL_RE.search(text):
        return "null"
    if p_values:
        op, value = p_values[-1]
        if op in ("<", "=") and value < 0.05:
            return "significant"
        if op == "<" and value <= 0.05:
            return "significant"
        if value >= 0.05:
            return "null" if value >= 0.1 or op == ">" else "trend"
    if SIGNIFICANT_RE.search(text) and not NEGATION_NEAR_RE.search(text):
        return "significant"
    return "unlabelled"


# Partial eta squared is printed "η2 p = 0.024" / "η2\np = 0.307": the "p" is part of the effect size.
EFFECT_SIZE_RE = re.compile(r"(?:η|eta|ω|omega)\s*(?:2|²|\^2)?\s*_?\s*p\s*(?=[<=>])", re.I)


def strip_effect_sizes(text: str) -> str:
    return EFFECT_SIZE_RE.sub("eta_partial ", text)


def segments(sentence: str) -> list[StatSegment]:
    """Split a source sentence into statistical segments, one per reported p-value (plus the remainder)."""
    sentence = strip_effect_sizes(sentence)
    out: list[StatSegment] = []
    start = 0
    for m in P_VALUE_RE.finditer(sentence):
        end = sentence.find(")", m.end())
        end = m.end() if end == -1 or end - m.end() > 40 else end + 1
        chunk = sentence[start:end]
        # The clause the p-value belongs to starts after the previous clause boundary within the chunk.
        bound = max(chunk.rfind(" and "), chunk.rfind(";"), chunk.rfind(", "), 0) if start else 0
        clause = chunk[bound:] if len(chunk[bound:].split()) >= 4 else chunk
        op, value = _p_float(m.group(1), m.group(2))
        out.append(StatSegment(clause.strip(" ,;"), label_text(clause, [(op, value)]), (f"p {op} {m.group(2)}",), _direction(clause)))
        start = end
    rest = sentence[start:]
    if rest.strip() and len(rest.split()) >= 4:
        for part in split_effects(rest):
            if len(part.split()) >= 3:
                out.append(StatSegment(part.strip(" ,;"), label_text(part), (), _direction(part)))
    return out


EFFECT_SPLIT_RE = re.compile(
    r"\band (?=(?:a |an |the )?(?:significant|non-?significant|marked|slight|small|large)?\s?(?:increase|decrease|"
    r"reduction|improvement|change|trend|effect|rise|decline)\b)",
    re.I,
)


def split_effects(text: str) -> list[str]:
    """'a significant decrease in N2 latency and a significant increase in P3 amplitude' → two effects."""
    pieces: list[str] = []
    for part in CLAUSE_SPLIT_RE.split(text):
        if part and part.strip():
            pieces.extend(x.strip() for x in EFFECT_SPLIT_RE.split(part) if x and x.strip())
    return pieces


def claim_segments(claim_text: str) -> list[StatSegment]:
    claim_text = strip_effect_sizes(claim_text)
    return [StatSegment(p, label_text(p, [_p_float(m.group(1), m.group(2)) for m in P_VALUE_RE.finditer(p)]),
                        tuple(m.group(0) for m in P_VALUE_RE.finditer(p)), _direction(p)) for p in split_effects(claim_text)]


STAT_PREFIXES = ("signific", "increas", "decreas", "improv", "reduc", "trend", "tend", "notabl", "statistic", "effect",
                 "differ", "chang", "observ", "show", "found", "report", "induc", "marginal", "elevat", "declin",
                 # discourse connectives say how a sentence relates to the answer, never what was measured
                 "additional", "furthermor", "moreover", "specific", "however", "similar", "likewis", "conversel",
                 "notabl", "final", "overall", "abstract")


def measure_terms(text: str) -> set[str]:
    """Content terms that identify WHAT was measured (statistical/direction vocabulary removed)."""
    text = re.sub(r"\[S\d+(?:\s*,\s*S\d+)*\]", " ", text)
    return {t for t in content_terms(text) if t not in STAT_WORDS and not t.isdigit() and not t.startswith(STAT_PREFIXES)}


def _sentences(text: str) -> list[str]:
    from app.services.verification import _sentences as split

    return split(text)


MATCH_COVERAGE = 0.65  # weighted share of the claim's measure terms a source sentence must contain


def find_statistical_conflicts(
    claim_text: str, passages: list[dict[str, Any]], abbreviations: dict[str, str] | None = None
) -> list[dict[str, Any]]:
    """Source segments that report the SAME measure with a different statistical status than the claim.

    passages: {content, page_start, page_end, document_id, section_kind?, title?}. Terms are weighted by
    rarity across the passages (inverse sentence frequency), so the words that identify a measure
    ("N2", "latency", "amplitude") decide the match rather than words every sentence shares ("sleep").
    Only the best-matching sentences (weighted coverage >= MATCH_COVERAGE and close to the best) are
    examined; a conflict is a segment of one of them with a different label and a compatible direction."""
    expand = abbreviations or {}
    # "The abstract reports ..." names where a statement comes from, not the measure: its words must not
    # decide which source sentence the claim is about.
    claim_text = ATTRIBUTION_RE.sub(" ", claim_text)
    pool: list[tuple[str, set[str], dict[str, Any]]] = []
    for passage in passages:
        for sentence in _sentences(passage["content"]):
            pool.append((sentence, _expand(measure_terms(sentence), expand), passage))
    if not pool:
        return []
    df: dict[str, int] = {}
    for _, terms, _ in pool:
        for t in terms:
            df[t] = df.get(t, 0) + 1
    n = len(pool)

    def weight(term: str) -> float:
        return math.log(1 + n / (1 + df.get(term, 0)))

    found: list[dict[str, Any]] = []
    for cseg in claim_segments(claim_text):
        if cseg.label not in ("significant", "null"):
            continue
        # Terms found in no source sentence ("researchers", "observed") cannot identify the measure.
        cterms = {t for t in _expand(measure_terms(cseg.text), expand) if t in df}
        if len(cterms) < 2:
            continue
        total = sum(weight(t) for t in cterms)
        # The two most distinctive terms ("N2" + "amplitude") must both be present: they name the measure.
        key_terms = set(sorted(cterms, key=lambda t: (-weight(t), t))[:2])
        best: dict[str, Any] | None = None
        for sentence, terms, passage in pool:
            if not key_terms <= terms:
                continue
            sentence_segments = segments(sentence)
            subject = _expand(measure_terms(sentence_segments[0].text), expand) if sentence_segments else set()
            for sseg in sentence_segments:
                if sseg.label in ("unlabelled", cseg.label) or (cseg.label == "null" and sseg.label == "trend"):
                    continue
                if cseg.direction and sseg.direction and cseg.direction != sseg.direction:
                    continue  # a different comparison (e.g. the increase after deprivation)
                seg_terms = _expand(measure_terms(sseg.text), expand)
                context = seg_terms | subject
                # Identifier tokens (N2, P3, H1, F1) name the measure: a clause about P3 is not about N2.
                if _ids(seg_terms) - cterms or not key_terms <= context:
                    continue
                if _ids(cterms) and _ids(context) and not (_ids(cterms) & _ids(context)):
                    continue  # the sentence is about another measure (P3 claim vs an N2 sentence)
                coverage = sum(weight(t) for t in cterms & context) / total
                if coverage < MATCH_COVERAGE:
                    continue
                candidate = {
                    "claim_segment": cseg.text[:200],
                    "claim_label": cseg.label,
                    "source_segment": sseg.text[:300],
                    "source_label": sseg.label,
                    "p_values": list(sseg.p_values),
                    "sentence": sentence[:400],
                    "page_start": passage.get("page_start"),
                    "page_end": passage.get("page_end"),
                    "section_kind": passage.get("section_kind"),
                    "document_id": str(passage.get("document_id")),
                    "match": round(coverage, 2),
                    "shared_terms": sorted(cterms & context)[:10],
                    "explicit_statistic": bool(sseg.p_values),
                }
                if best is None or (candidate["explicit_statistic"], coverage) > (best["explicit_statistic"], best["match"]):
                    best = candidate
        if best:
            found.append(best)
    return found


def _ids(terms: set[str]) -> set[str]:
    return {t for t in terms if re.fullmatch(r"[a-z]\d{1,2}", t)}


def _expand(terms: set[str], abbreviations: dict[str, str]) -> set[str]:
    out = set(terms)
    for t in terms:
        if t in abbreviations:
            out.update(measure_terms(abbreviations[t]))
    for short, long in abbreviations.items():
        if measure_terms(long) and measure_terms(long) <= terms:
            out.add(short)
    return out


ABBREVIATION_RE = re.compile(r"\b((?:[A-Za-z][\w\-]*\s){1,5}?[A-Za-z][\w\-]*)\s\(([A-Z][A-Za-z0-9]{1,6})\)")


def abbreviations(texts: list[str]) -> dict[str, str]:
    """'recovery sleep (RS)' → {'rs': 'recovery sleep'}; the long form's initials must match."""
    found: dict[str, str] = {}
    for text in texts:
        for long, short in ABBREVIATION_RE.findall(text):
            letters = [c for c in short if c.isalpha()]
            words = long.split()[-len(letters):] if len(letters) <= len(long.split()) else []
            if words and all(w[0].lower() == c.lower() for w, c in zip(words, letters)):
                found.setdefault(short.lower(), " ".join(words))
    return found


def recovery_check(claim_text: str, cited_passages: list[str], other_passages: list[str]) -> dict[str, Any] | None:
    """A complete-recovery claim needs a passage reporting equivalence with baseline/controls."""
    if not COMPLETE_RECOVERY_RE.search(claim_text) or NEGATION_NEAR_RE.search(COMPLETE_RECOVERY_RE.search(claim_text).group(0)):
        return None
    if re.search(r"\b(?:not|no|did not|cannot|does not|whether)\b[^.]{0,40}" + COMPLETE_RECOVERY_RE.pattern, claim_text, re.I):
        return None  # "did not completely restore" is a partial-recovery claim, not a complete one
    support = [s for p in cited_passages for s in _sentences(p) if BASELINE_EQUIVALENCE_RE.search(s)]
    if support:
        return None
    limited = [s for p in cited_passages + other_passages for s in _sentences(p) if PARTIAL_RE.search(s)]
    return {
        "issue": "complete_recovery_without_baseline_equivalence",
        "detail": "Improvement relative to the impaired state does not establish recovery to baseline; no cited "
                  "passage reports performance equal to baseline or controls.",
        "limiting_statements": [s[:300] for s in limited[:2]],
    }


def significance_part(claim_text: str) -> str | None:
    """For a claim that states a result as significant AND mentions a trend/non-significant p for it
    ("a 'significant decrease' (noting a trend at p = 0.11)"), return the significance wording alone;
    None when the claim is not mixed."""
    plain = strip_effect_sizes(claim_text)
    has_trend = bool(TREND_RE.search(plain) or any(_p_float(m.group(1), m.group(2))[1] >= 0.05 for m in P_VALUE_RE.finditer(plain)))
    without = re.sub(r"\([^)]*\)", " ", plain)
    without = " ".join(p for p in split_effects(without) if not TREND_RE.search(p))
    if has_trend and SIGNIFICANT_RE.search(without) and not NEGATION_NEAR_RE.search(without):
        return without
    return None


def is_attribution(claim_text: str) -> bool:
    return bool(ATTRIBUTION_RE.search(claim_text))
