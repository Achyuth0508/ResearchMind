"""Research Mode: discover literature in external scholarly catalogues and import it.

Sources: OpenAlex (primary; works without a key on a shared budget) and Semantic Scholar
(optional; unauthenticated access is often rate-limited). Both are queried with the search text
only, never with user identifiers. Results are merged, de-duplicated by DOI / normalised title
and ranked by reciprocal-rank fusion across sources.

Import converges on the normal document pipeline: the open-access PDF when one can be fetched
safely (https, public host, size cap, %PDF- signature), otherwise a generated abstract-only
record. Abstract-only papers are labelled `external_abstract` end to end so they can never
support full-paper methodological claims (see verification.py).
"""
from __future__ import annotations

import ipaddress
import logging
import re
import socket
import unicodedata
from dataclasses import asdict, dataclass, field
from typing import Any
from urllib.parse import urljoin, urlparse

import httpx
import pymupdf

from app.core.config import get_settings

logger = logging.getLogger(__name__)
# httpx logs full request URLs at INFO; the OpenAlex key travels as a query parameter.
logging.getLogger("httpx").setLevel(logging.WARNING)

OPENALEX_URL = "https://api.openalex.org/works"
S2_URL = "https://api.semanticscholar.org/graph/v1/paper/search"
OPENALEX_FIELDS = (
    "id,doi,display_name,publication_year,authorships,open_access,best_oa_location,"
    "primary_location,cited_by_count,abstract_inverted_index,type"
)
S2_FIELDS = "title,abstract,year,authors,externalIds,openAccessPdf,url,citationCount,venue"


class ExternalSourceError(Exception):
    """User-safe failure talking to an external catalogue or fetching a PDF."""


@dataclass
class ExternalPaper:
    external_id: str
    source: str  # openalex | semantic_scholar
    title: str
    authors: list[str] = field(default_factory=list)
    year: int | None = None
    doi: str | None = None
    abstract: str | None = None
    venue: str | None = None
    url: str | None = None
    pdf_url: str | None = None
    is_open_access: bool = False
    cited_by_count: int | None = None
    found_in: list[str] = field(default_factory=list)
    score: float = 0.0

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


def safe_url(url: str | None, allow_http: bool = False) -> str | None:
    """Only absolute http(s) URLs are kept (never javascript:/data: links)."""
    if not url:
        return None
    parsed = urlparse(url.strip())
    if parsed.scheme not in (("https", "http") if allow_http else ("https",)) or not parsed.netloc:
        return None
    return url.strip()[:2000]


def normalise_doi(doi: str | None) -> str | None:
    if not doi:
        return None
    doi = doi.strip().lower()
    doi = re.sub(r"^(https?://(dx\.)?doi\.org/|doi:)", "", doi)
    return doi if doi.startswith("10.") else None


def normalise_title(title: str) -> str:
    return " ".join(re.sub(r"[^a-z0-9]+", " ", title.lower()).split())


def abstract_from_inverted_index(index: dict[str, list[int]] | None) -> str | None:
    if not index:
        return None
    positions: list[tuple[int, str]] = [(p, word) for word, ps in index.items() for p in ps]
    text = " ".join(word for _, word in sorted(positions))
    return text or None


def _parse_openalex(item: dict[str, Any]) -> ExternalPaper | None:
    title = (item.get("display_name") or "").strip()
    if not title:
        return None
    oa = item.get("open_access") or {}
    best = item.get("best_oa_location") or {}
    primary = item.get("primary_location") or {}
    source = (primary.get("source") or {}) if isinstance(primary.get("source"), dict) else {}
    doi = normalise_doi(item.get("doi"))
    return ExternalPaper(
        external_id=str(item.get("id", "")).rsplit("/", 1)[-1],
        source="openalex",
        title=title,
        authors=[a["author"]["display_name"] for a in item.get("authorships") or []
                 if isinstance(a.get("author"), dict) and a["author"].get("display_name")][:30],
        year=item.get("publication_year"),
        doi=doi,
        abstract=abstract_from_inverted_index(item.get("abstract_inverted_index")),
        venue=source.get("display_name"),
        url=(f"https://doi.org/{doi}" if doi else safe_url(primary.get("landing_page_url") or item.get("id"), True)),
        pdf_url=safe_url(best.get("pdf_url")),
        is_open_access=bool(oa.get("is_oa")),
        cited_by_count=item.get("cited_by_count"),
        found_in=["openalex"],
    )


def _parse_s2(item: dict[str, Any]) -> ExternalPaper | None:
    title = (item.get("title") or "").strip()
    if not title or not item.get("paperId"):
        return None
    ids = item.get("externalIds") or {}
    pdf = safe_url((item.get("openAccessPdf") or {}).get("url"))
    return ExternalPaper(
        external_id=f"S2:{item['paperId']}",
        source="semantic_scholar",
        title=title,
        authors=[a.get("name") for a in item.get("authors") or [] if a.get("name")][:30],
        year=item.get("year"),
        doi=normalise_doi(ids.get("DOI")),
        abstract=item.get("abstract"),
        venue=item.get("venue") or None,
        url=safe_url(item.get("url"), True),
        pdf_url=pdf,
        is_open_access=bool(pdf),
        cited_by_count=item.get("citationCount"),
        found_in=["semantic_scholar"],
    )


def _client() -> httpx.Client:
    timeout = get_settings().research_mode_timeout_seconds
    return httpx.Client(timeout=timeout, headers={"User-Agent": "ResearchMind/1.0 (research-mode)"},
                        follow_redirects=False, trust_env=False)


def search_openalex(query: str, limit: int) -> list[ExternalPaper]:
    settings = get_settings()
    params: dict[str, Any] = {"search": query, "per_page": limit, "select": OPENALEX_FIELDS}
    if settings.openalex_api_key:
        params["api_key"] = settings.openalex_api_key
    with _client() as client:
        response = client.get(OPENALEX_URL, params=params)
    if response.status_code == 429:
        raise ExternalSourceError("OpenAlex rate limit reached. Try again later or add OPENALEX_API_KEY.")
    if response.status_code >= 400:
        raise ExternalSourceError("OpenAlex search failed.")
    return [p for p in (_parse_openalex(i) for i in response.json().get("results") or []) if p]


def search_semantic_scholar(query: str, limit: int) -> list[ExternalPaper]:
    settings = get_settings()
    headers = {"x-api-key": settings.semantic_scholar_api_key} if settings.semantic_scholar_api_key else {}
    with _client() as client:
        response = client.get(S2_URL, params={"query": query, "limit": limit, "fields": S2_FIELDS}, headers=headers)
    if response.status_code == 429:
        raise ExternalSourceError("Semantic Scholar rate limit reached (no API key configured).")
    if response.status_code >= 400:
        raise ExternalSourceError("Semantic Scholar search failed.")
    return [p for p in (_parse_s2(i) for i in response.json().get("data") or []) if p]


def fetch_work(source: str, external_id: str) -> ExternalPaper:
    """Server-side copy of a catalogue record: imports never trust client-supplied metadata."""
    settings = get_settings()
    if source == "openalex" and re.fullmatch(r"W\d{1,15}", external_id):
        params: dict[str, Any] = {"select": OPENALEX_FIELDS}
        if settings.openalex_api_key:
            params["api_key"] = settings.openalex_api_key
        with _client() as client:
            response = client.get(f"{OPENALEX_URL}/{external_id}", params=params)
        parse = _parse_openalex
    elif source == "semantic_scholar" and re.fullmatch(r"S2:[0-9a-f]{40}", external_id):
        headers = {"x-api-key": settings.semantic_scholar_api_key} if settings.semantic_scholar_api_key else {}
        with _client() as client:
            response = client.get(f"https://api.semanticscholar.org/graph/v1/paper/{external_id[3:]}",
                                  params={"fields": S2_FIELDS + ",paperId"}, headers=headers)
        parse = _parse_s2
    else:
        raise ExternalSourceError("Unknown catalogue record.")
    if response.status_code == 404:
        raise ExternalSourceError("The catalogue record was not found.")
    if response.status_code == 429:
        raise ExternalSourceError("The literature catalogue is rate-limiting requests. Try again later.")
    if response.status_code >= 400:
        raise ExternalSourceError("The literature catalogue could not be reached.")
    paper = parse(response.json())
    if paper is None:
        raise ExternalSourceError("The catalogue record has no usable metadata.")
    return paper


def merge_results(lists: list[list[ExternalPaper]], k: int = 60) -> list[ExternalPaper]:
    """De-duplicate by DOI, then normalised title; rank by reciprocal-rank fusion; fill gaps."""
    merged: list[ExternalPaper] = []
    by_key: dict[str, ExternalPaper] = {}
    for results in lists:
        for rank, paper in enumerate(results):
            keys = [k_ for k_ in (f"doi:{paper.doi}" if paper.doi else None, f"t:{normalise_title(paper.title)}") if k_]
            existing = next((by_key[key] for key in keys if key in by_key), None)
            if existing is None:
                paper.score = 1.0 / (k + rank + 1)
                merged.append(paper)
                existing = paper
            else:
                existing.score += 1.0 / (k + rank + 1)
                existing.found_in = sorted(set(existing.found_in) | set(paper.found_in))
                for attr in ("doi", "abstract", "venue", "year", "pdf_url", "cited_by_count"):
                    if not getattr(existing, attr) and getattr(paper, attr):
                        setattr(existing, attr, getattr(paper, attr))
                existing.is_open_access = existing.is_open_access or paper.is_open_access
                if not existing.authors:
                    existing.authors = paper.authors
            for key in keys:
                by_key[key] = existing
    return sorted(merged, key=lambda p: p.score, reverse=True)


def search_literature(query: str, limit: int = 15) -> tuple[list[ExternalPaper], list[str]]:
    """Returns (ranked papers, user-safe notes about sources that failed)."""
    lists: list[list[ExternalPaper]] = []
    notes: list[str] = []
    for name, fn in (("OpenAlex", search_openalex), ("Semantic Scholar", search_semantic_scholar)):
        try:
            lists.append(fn(query, limit))
        except ExternalSourceError as exc:
            notes.append(str(exc))
        except (httpx.HTTPError, ValueError):
            logger.warning("%s search failed.", name)
            notes.append(f"{name} is unavailable right now.")
    if not lists:
        raise ExternalSourceError(" ".join(notes) or "No literature source is available.")
    return merge_results(lists)[:limit], notes


# Safe open-access PDF download

def _resolve_public(url: str) -> tuple[str, str, int]:
    """(hostname, pinned public IP, port) for an https URL, or ExternalSourceError.
    Every resolved address must be public; the connection then goes to that exact IP so a second
    DNS answer (rebinding) can never redirect it to an internal address."""
    parsed = urlparse(url)
    if parsed.scheme != "https" or not parsed.hostname:
        raise ExternalSourceError("The open-access link is not a public https address.")
    port = parsed.port or 443
    if port != 443:
        raise ExternalSourceError("The open-access link uses a non-standard port.")
    try:
        ipaddress.ip_address(parsed.hostname)
        raise ExternalSourceError("The open-access link must use a host name, not an IP address.")
    except ValueError:
        pass
    try:
        infos = socket.getaddrinfo(parsed.hostname, port, proto=socket.IPPROTO_TCP)
    except OSError as exc:
        raise ExternalSourceError("The open-access host could not be resolved.") from exc
    addresses = [ipaddress.ip_address(info[4][0]) for info in infos]
    if not addresses or not all(ip.is_global for ip in addresses):
        raise ExternalSourceError("The open-access link is not a public https address.")
    return parsed.hostname, str(addresses[0]), port


def _public_host(url: str) -> bool:
    try:
        _resolve_public(url)
        return True
    except ExternalSourceError:
        return False


def fetch_open_access_pdf(url: str, max_bytes: int, max_redirects: int = 4) -> bytes:
    """Download a PDF over https from public hosts only. Each hop is resolved once, checked, and the
    TCP connection is made to that pinned IP (TLS still verifies the certificate for the host name)."""
    current = url
    with _client() as client:
        for _ in range(max_redirects + 1):
            host, ip, _port = _resolve_public(current)
            parsed = urlparse(current)
            literal = f"[{ip}]" if ":" in ip else ip
            pinned = parsed._replace(netloc=literal).geturl()
            request = client.build_request("GET", pinned, headers={"Accept": "application/pdf", "Host": host},
                                           extensions={"sni_hostname": host})
            response = client.send(request, stream=True)
            try:
                if response.status_code in (301, 302, 303, 307, 308) and response.headers.get("location"):
                    current = urljoin(current, response.headers["location"])
                    continue
                if response.status_code >= 400:
                    raise ExternalSourceError("The open-access PDF could not be downloaded.")
                data = bytearray()
                for chunk in response.iter_bytes():
                    data.extend(chunk)
                    if len(data) > max_bytes:
                        raise ExternalSourceError("The open-access PDF exceeds the upload size limit.")
                if not bytes(data[:1024]).lstrip().startswith(b"%PDF-"):
                    raise ExternalSourceError("The open-access link did not return a PDF (often a publisher landing page).")
                return bytes(data)
            finally:
                response.close()
    raise ExternalSourceError("Too many redirects while fetching the open-access PDF.")


# Abstract-only record

def _fit(page: "pymupdf.Page", rect: "pymupdf.Rect", text: str, size: float, font: str = "helv") -> None:
    """insert_textbox writes nothing on overflow, so shrink the font until the text fits.
    Text is NFKC-normalised first (ligatures such as \ufb01 are not in the base-14 fonts)."""
    text = unicodedata.normalize("NFKC", text)
    while size >= 6:
        if page.insert_textbox(rect, text, fontsize=size, fontname=font) >= 0:
            return
        size -= 0.5
    page.insert_textbox(rect, text[:3000], fontsize=6, fontname=font)


def abstract_record_pdf(paper: ExternalPaper) -> bytes:
    """A small PDF holding only catalogue metadata and the abstract, clearly marked as such."""
    doc = pymupdf.open()
    page = doc.new_page()
    _fit(page, pymupdf.Rect(60, 60, 535, 130), paper.title, 16, "hebo")
    meta = [
        ", ".join(paper.authors) if paper.authors else "Authors not listed",
        " | ".join(x for x in (str(paper.year) if paper.year else "", paper.venue or "", f"doi:{paper.doi}" if paper.doi else "") if x),
        f"Abstract-only record imported from {paper.source.replace('_', ' ').title()}. The full text was not available; "
        "methods, results and limitations of this paper are NOT included.",
    ]
    _fit(page, pymupdf.Rect(60, 136, 535, 230), "\n".join(meta), 9)
    page.insert_text((60, 252), "Abstract", fontsize=12, fontname="hebo")
    _fit(page, pymupdf.Rect(60, 262, 535, 800), paper.abstract or "No abstract available.", 10.5)
    return doc.tobytes()
