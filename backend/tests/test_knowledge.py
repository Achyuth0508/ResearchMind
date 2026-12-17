"""Knowledge graph: quote-verified relations, cross-paper links, isolation and API access."""
from __future__ import annotations

import uuid
from typing import Any

import pytest
from sqlalchemy import select, text

from app.api.auth import apply_rls_context
from app.models.document import Document
from app.models.knowledge import KGEntity, KGRelation
from app.services.ai.providers import set_providers
from app.services.knowledge import extract_document_knowledge, graph_context_chunks, link_findings_across_papers
import pymupdf

from app.services.pdf.extraction import extract_pdf
from tests.test_intelligence import FakeChat, build_topic_paper, process


def kg_response(topic: str, direction: str, quote: str | None = None) -> dict[str, Any]:
    real = quote or f"Our results show that {topic} strongly predicts performance"
    return {
        "entities": [
            {"key": "e1", "type": "finding", "name": f"{topic} strongly predicts performance", "direction": direction},
            {"key": "e2", "type": "variable", "name": "performance"},
            {"key": "e3", "type": "limitation", "name": "Small student sample"},
        ],
        "relations": [
            {"source": "PAPER", "type": "reports_finding", "target": "e1", "evidence": "S1", "quote": real},
            {"source": "e1", "type": "finding_about_variable", "target": "e2", "evidence": "S1", "quote": real},
            # Fabricated quote: must be rejected, so e3 is never created.
            {"source": "PAPER", "type": "has_limitation", "target": "e3", "evidence": "S1",
             "quote": "the authors admit the effect disappeared in adults"},
            {"source": "PAPER", "type": "invented_relation", "target": "e2", "evidence": "S1", "quote": real},
        ],
    }


class RoutedChat(FakeChat):
    """Returns a findings payload whose quote occurs in whichever passage is labelled S1."""

    def __init__(self, topic: str, direction: str) -> None:
        super().__init__()
        self.topic, self.direction = topic, direction

    def complete_json(self, system: str, user: str, max_tokens: int = 3000, schema: dict | None = None) -> dict[str, Any]:
        self.prompts.append(user)
        s1 = user.split('id="S1"', 1)[1].split("</source>", 1)[0] if 'id="S1"' in user else ""
        words = " ".join(s1.split(">", 1)[-1].split()[:8])
        return kg_response(self.topic, self.direction, quote=words or None)


@pytest.fixture
def alice(make_user):
    return make_user()


@pytest.fixture
def bob(make_user):
    return make_user()


def _doc(db_session, user, document_id: uuid.UUID) -> Document:
    apply_rls_context(db_session, user)
    return db_session.scalar(select(Document).where(Document.id == document_id))


def test_only_quote_verified_relations_are_stored(db_session, alice):
    document_id = process(db_session, alice, build_topic_paper("Sleep and Memory", "sleep"))
    document = _doc(db_session, alice, document_id)
    stats = extract_document_knowledge(db_session, document, provider=RoutedChat("sleep", "increase"))
    assert stats["rejected_relations"] == 2  # fabricated quote + unknown relation type
    types = {e.entity_type for e in db_session.scalars(select(KGEntity).where(KGEntity.document_id == document_id))}
    assert {"paper", "finding", "variable"} <= types and "limitation" not in types
    relations = list(db_session.scalars(select(KGRelation).where(KGRelation.document_id == document_id,
                                                                  KGRelation.method == "llm-verified")))
    assert len(relations) == 2
    assert all(r.chunk_id and r.page_start and r.evidence_quote for r in relations)


def test_reextraction_replaces_rather_than_duplicates(db_session, alice):
    document_id = process(db_session, alice, build_topic_paper("Sleep and Memory", "sleep"))
    document = _doc(db_session, alice, document_id)
    for _ in range(2):
        extract_document_knowledge(db_session, document, provider=RoutedChat("sleep", "increase"))
    findings = db_session.scalars(select(KGEntity).where(KGEntity.document_id == document_id,
                                                         KGEntity.entity_type == "finding")).all()
    assert len(findings) == 1


def test_cross_paper_contradiction_and_graph_retrieval(db_session, alice):
    a = process(db_session, alice, build_topic_paper("Sleep and Memory", "sleep"), "a.pdf")
    b = process(db_session, alice, build_topic_paper("Sleep and Recall", "sleep"), "b.pdf")
    extract_document_knowledge(db_session, _doc(db_session, alice, a), provider=RoutedChat("sleep", "increase"))
    extract_document_knowledge(db_session, _doc(db_session, alice, b), provider=RoutedChat("sleep", "decrease"))
    assert link_findings_across_papers(db_session, alice.id) == 1
    edge = db_session.scalar(select(KGRelation).where(KGRelation.method == "heuristic",
                                                       KGRelation.owner_user_id == alice.id))
    assert edge.relation_type == "contradicts" and sorted(edge.attributes["directions"]) == ["decrease", "increase"]
    hits = graph_context_chunks(db_session, alice.id, "does sleep predict performance", [a, b])
    assert hits, "graph stage should return passages grounding matching relations"


def test_knowledge_api_is_owner_scoped(client_for, db_session, alice, bob):
    document_id = process(db_session, alice, build_topic_paper("Sleep and Memory", "sleep"))
    extract_document_knowledge(db_session, _doc(db_session, alice, document_id), provider=RoutedChat("sleep", "increase"))
    db_session.info.pop("rls_user_id", None)
    db_session.execute(text("RESET ROLE"))
    graph = client_for(alice).get(f"/api/documents/{document_id}/knowledge").json()
    assert any(e["type"] == "finding" for e in graph["entities"])
    assert all(r["quote"] for r in graph["relations"] if r["method"] == "llm-verified")
    assert client_for(bob).get(f"/api/documents/{document_id}/knowledge").status_code == 404
    assert client_for(bob).post(f"/api/documents/{document_id}/knowledge").status_code in (404, 503)
    assert client_for(alice).post(f"/api/documents/{document_id}/knowledge").status_code == 503  # no AI key in tests


def test_document_exposes_pipeline_progress_fields(client_for, db_session, alice):
    document_id = process(db_session, alice, build_topic_paper("Sleep and Memory", "sleep"))
    detail = client_for(alice).get(f"/api/documents/{document_id}").json()
    assert detail["source_type"] == "upload" and detail["processing_stage"] is None
    assert detail["knowledge_status"] == "disabled"
    assert isinstance(detail["extraction_quality"], dict)


def test_byline_authors_are_inferred_without_affiliations():
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 80), "Sleep and Memory in Adolescents", fontsize=18, fontname="hebo")
    page.insert_text((72, 110), "Jane A. Smith1, Rahul Mehta2 and Li Wei1*", fontsize=11)
    page.insert_text((72, 128), "1 Department of Psychology, University of Somewhere", fontsize=9)
    page.insert_text((72, 160), "Abstract", fontsize=12, fontname="hebo")
    page.insert_text((72, 178), "We study sleep and memory in a cohort of adolescents.", fontsize=11)
    extracted = extract_pdf(doc.tobytes())
    assert extracted.metadata.authors == "Jane A. Smith, Rahul Mehta, Li Wei"


def test_knowledge_endpoints_require_auth():
    from fastapi.testclient import TestClient

    from app.main import app

    client = TestClient(app)
    some = uuid.uuid4()
    assert client.get(f"/api/documents/{some}/knowledge").status_code == 401
    assert client.get(f"/api/projects/{some}/knowledge").status_code == 401
    assert client.post(f"/api/documents/{some}/knowledge").status_code == 401


@pytest.mark.parametrize("name,quote,proposed,expected", [
    ("N2 amplitude decreased after TSD", "Although the N2 amplitude decreased, the difference did not reach statistical significance", "decrease", "no_effect"),
    ("Reaction time longer after TSD", "with a trend to increase [F(1,13) = 2.563, P = 0.133] but without significant differences", "increase", "no_effect"),
    ("P2 amplitude increased", "a significant increase was observed in the amplitude of P2", "increase", "increase"),
    ("Partial deprivation did not change filtering", "Partial sleep deprivation also generally did not change filtering efficiency.", "decrease", "no_effect"),
    ("x", "y", "sideways", "none"),
])
def test_null_results_never_get_an_effect_direction(name, quote, proposed, expected):
    from app.services.knowledge import finding_direction

    assert finding_direction(proposed, name, quote) == expected


def test_abstract_record_normalises_ligatures():
    from app.services.external import ExternalPaper, abstract_record_pdf

    data = abstract_record_pdf(ExternalPaper(external_id="W1", source="openalex", title="Signi\ufb01cant ef\ufb00ects",
                                             abstract="A signi\ufb01cant reduction in tonic alertness."))
    text = " ".join(p.get_text() for p in pymupdf.open(stream=data, filetype="pdf"))
    assert "significant reduction" in text and "?" not in text


class LinkChat(FakeChat):
    """Proposes: one valid agreement, one 'conflict' contradicted by recorded directions, one same-paper pair."""

    def __init__(self, pairs):
        super().__init__()
        self.pairs = pairs

    def complete_json(self, system, user, max_tokens=3000, schema=None):
        self.prompts.append(user)
        return {"pairs": self.pairs}


def test_model_proposed_links_are_checked_against_directions(db_session, alice):
    a = process(db_session, alice, build_topic_paper("Sleep and Memory", "sleep"), "a.pdf")
    b = process(db_session, alice, build_topic_paper("Sleep and Recall", "sleep"), "b.pdf")
    extract_document_knowledge(db_session, _doc(db_session, alice, a), provider=RoutedChat("sleep", "decrease"))
    extract_document_knowledge(db_session, _doc(db_session, alice, b), provider=RoutedChat("sleep", "decrease"))
    proposals = [
        {"a": "F1", "b": "F2", "relation": "conflict", "outcome": "performance", "reason": "x"},  # same direction → rejected
        {"a": "F1", "b": "F1", "relation": "agree"},  # self/same paper → rejected
        {"a": "F9", "b": "F2", "relation": "agree"},  # unknown label → rejected
    ]
    assert link_findings_across_papers(db_session, alice.id, provider=LinkChat(proposals)) == 0
    proposals[0]["relation"] = "agree"
    assert link_findings_across_papers(db_session, alice.id, provider=LinkChat(proposals)) == 1
    edge = db_session.scalar(select(KGRelation).where(KGRelation.method == "llm-checked", KGRelation.owner_user_id == alice.id))
    assert edge.relation_type == "agrees_with" and edge.attributes["direction_check"] == "passed"
    assert edge.attributes["outcome"] == "performance"


@pytest.mark.parametrize("relation,da,db,expected", [
    ("agree", "decrease", "decrease", True), ("agree", "increase", "decrease", False),
    ("conflict", "decrease", "no_effect", True), ("conflict", "no_effect", "no_effect", False),
    ("agree", "none", "decrease", None),
])
def test_direction_consistency(relation, da, db, expected):
    from app.services.knowledge import directions_consistent

    assert directions_consistent(relation, da, db) is expected
