"""Experiments consume verified evidence only; results link to verified claims; owner isolation."""
from __future__ import annotations

import pytest

from app.services.ai.providers import set_providers
from tests.test_intelligence import FakeChat, build_topic_paper, process
from tests.test_verification import Verifier

PLAN = {
    "answer_markdown": (
        "## Research objective\nInterpretation: test whether sleep improves performance.\n"
        "## Motivating evidence\nOur results show that sleep strongly predicts performance [S1]. "
        "Sleep raises IQ by 30% [S1]."
    ),
    "evidence_sufficient": True,
}


@pytest.fixture
def setup(client_for, db_session, make_user):
    alice, bob = make_user(), make_user()
    set_providers(chat=FakeChat(response=PLAN), verifier=Verifier())
    doc = process(db_session, alice, build_topic_paper("Sleep and Memory", "sleep"))
    client = client_for(alice)
    project = client.post("/api/projects", json={"name": "Sleep study"}).json()["id"]
    client.post(f"/api/projects/{project}/documents", json={"document_id": str(doc)})
    yield client, client_for(bob), project
    set_providers()


def test_plan_uses_only_verified_claims_as_motivating_evidence(setup):
    client, _, project = setup
    response = client.post(f"/api/projects/{project}/experiments", json={"hypothesis": "More sleep improves recall"})
    assert response.status_code == 201, response.text
    body = response.json()
    experiment, answer = body["experiment"], body["answer"]
    statuses = {c["text"]: c["status"] for c in answer["claims"]}
    assert statuses["Sleep raises IQ by 30% [S1]."] == "unsupported"
    claims = [e["claim"] for e in experiment["motivating_evidence"]]
    assert claims == ["Our results show that sleep strongly predicts performance [S1]."]
    source = experiment["motivating_evidence"][0]["sources"][0]
    assert source["document_title"] == "Sleep and Memory" and source["page_start"] >= 1 and source["chunk_id"]
    # The rejected claim stays visibly marked in the stored plan, never presented as verified.
    assert "30%" in experiment["plan_markdown"] and experiment["answer_id"] == answer["answer_id"]
    assert client.get(f"/api/answers/{answer['answer_id']}").status_code == 200


def test_results_link_only_verified_claims_and_are_isolated(setup):
    client, bob, project = setup
    body = client.post(f"/api/projects/{project}/experiments", json={}).json()
    experiment = body["experiment"]["id"]
    claims = {c["status"]: c for c in client.get(f"/api/answers/{body['answer']['answer_id']}").json()["claims"]}
    good, bad = claims["supported"]["id"], claims["unsupported"]["id"]

    rejected = client.post(f"/api/experiments/{experiment}/results", json={"result": "x", "supporting_claim_ids": [bad]})
    assert rejected.status_code == 422
    saved = client.post(f"/api/experiments/{experiment}/results", json={
        "result": "Recall rose 8% after the sleep condition.", "condition": "8h sleep",
        "measurements": {"recall_delta": 0.08}, "interpretation": "Consistent with prior work.",
        "supporting_claim_ids": [good],
    })
    assert saved.status_code == 201, saved.text
    assert saved.json()["supporting_evidence"][0]["status"] == "supported"

    detail = client.get(f"/api/experiments/{experiment}").json()
    assert len(detail["results"]) == 1
    assert client.patch(f"/api/experiments/{experiment}", json={"status": "running"}).json()["status"] == "running"
    assert client.patch(f"/api/experiments/{experiment}", json={"status": "bogus"}).status_code == 422

    # Bob: no access to Alice's experiment, project, or claims.
    assert bob.get(f"/api/experiments/{experiment}").status_code == 404
    assert bob.get(f"/api/projects/{project}/experiments").status_code == 404
    assert bob.post(f"/api/experiments/{experiment}/results", json={"result": "x"}).status_code == 404
    assert bob.delete(f"/api/experiments/{experiment}").status_code == 404
    bob_project = bob.post("/api/projects", json={"name": "Bob"}).json()["id"]
    assert bob.post(f"/api/projects/{bob_project}/experiments", json={}).status_code == 409  # no papers

    assert client.delete(f"/api/experiments/{experiment}").status_code == 204
    assert client.get(f"/api/projects/{project}/experiments").json() == []


def test_experiment_endpoints_require_auth():
    import uuid

    from fastapi.testclient import TestClient

    from app.main import app

    client = TestClient(app)
    some = uuid.uuid4()
    assert client.get(f"/api/experiments/{some}").status_code == 401
    assert client.post(f"/api/projects/{some}/experiments", json={}).status_code == 401
