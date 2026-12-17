"""Integration tests for profiles, projects, notes and tags against real Postgres + RLS (rolled back)."""
import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.api.auth import AuthenticatedUser


def add_document(db_session, user: AuthenticatedUser, filename: str = "paper.pdf") -> str:
    """Insert library metadata directly (Storage is not exercised here)."""
    db_session.execute(text("RESET ROLE"))
    document_id = uuid.uuid4()
    db_session.execute(
        text(
            "INSERT INTO public.documents (id, owner_user_id, filename, storage_path, file_size_bytes, mime_type) "
            "VALUES (:id, :owner, :name, :path, 1234, 'application/pdf')"
        ),
        {"id": document_id, "owner": user.id, "name": filename, "path": f"{user.id}/{document_id}.pdf"},
    )
    return str(document_id)


@pytest.fixture
def alice(make_user):
    return make_user()


@pytest.fixture
def bob(make_user):
    return make_user()


def test_profile_read_and_update(client_for, alice):
    client = client_for(alice)
    response = client.get("/api/profile")
    assert response.status_code == 200
    assert response.json()["email"] == alice.email

    updated = client.patch("/api/profile", json={"display_name": "  Dr. Alice  "})
    assert updated.status_code == 200
    assert updated.json()["display_name"] == "Dr. Alice"


def test_project_lifecycle_and_paper_reuse(client_for, db_session, alice):
    client = client_for(alice)
    paper = add_document(db_session, alice)

    first = client.post("/api/projects", json={"name": "Sleep & memory", "description": "Lit review"})
    second = client.post("/api/projects", json={"name": "Thesis chapter 2"})
    assert first.status_code == second.status_code == 201
    first_id, second_id = first.json()["id"], second.json()["id"]

    # The same paper can belong to several projects without duplication.
    for project_id in (first_id, second_id):
        linked = client.post(f"/api/projects/{project_id}/documents", json={"document_id": paper})
        assert linked.status_code == 201
        assert [d["id"] for d in linked.json()["documents"]] == [paper]
    duplicate = client.post(f"/api/projects/{first_id}/documents", json={"document_id": paper})
    assert duplicate.status_code == 409

    listing = client.get("/api/projects").json()
    assert {p["id"]: p["document_count"] for p in listing} == {first_id: 1, second_id: 1}

    renamed = client.patch(f"/api/projects/{first_id}", json={"name": "Sleep and memory"})
    assert renamed.status_code == 200 and renamed.json()["name"] == "Sleep and memory"

    assert client.delete(f"/api/projects/{first_id}/documents/{paper}").status_code == 204
    assert client.delete(f"/api/projects/{first_id}/documents/{paper}").status_code == 404

    # Deleting a project keeps the paper in the library and in other projects.
    assert client.delete(f"/api/projects/{second_id}").status_code == 204
    library = db_session.execute(text("SELECT count(*) FROM public.documents WHERE id = :id"), {"id": paper})
    assert library.scalar() == 1


@pytest.mark.parametrize("payload", [{"name": ""}, {"name": "   "}, {"name": "x" * 201}, {}])
def test_project_validation(client_for, alice, payload):
    assert client_for(alice).post("/api/projects", json=payload).status_code == 422


def test_notes_for_projects_and_papers(client_for, db_session, alice):
    client = client_for(alice)
    paper = add_document(db_session, alice)
    project_id = client.post("/api/projects", json={"name": "P"}).json()["id"]

    project_note = client.post("/api/notes", json={"content": "Scope: adults", "project_id": project_id})
    paper_note = client.post("/api/notes", json={"content": "Small sample (n=12)", "document_id": paper})
    assert project_note.status_code == paper_note.status_code == 201

    assert [n["content"] for n in client.get(f"/api/notes?project_id={project_id}").json()] == ["Scope: adults"]
    assert [n["content"] for n in client.get(f"/api/notes?document_id={paper}").json()] == ["Small sample (n=12)"]

    note_id = paper_note.json()["id"]
    edited = client.patch(f"/api/notes/{note_id}", json={"content": "Small sample (n=12), no control"})
    assert edited.status_code == 200 and edited.json()["content"].endswith("no control")
    assert client.patch(f"/api/notes/{note_id}", json={"content": "   "}).status_code == 422
    assert client.delete(f"/api/notes/{note_id}").status_code == 204
    assert client.get(f"/api/notes?document_id={paper}").json() == []


def test_tags_assign_filter_and_duplicates(client_for, db_session, alice):
    client = client_for(alice)
    paper = add_document(db_session, alice)
    ml = client.post("/api/tags", json={"name": "machine learning"}).json()
    rct = client.post("/api/tags", json={"name": "RCT"}).json()
    assert client.post("/api/tags", json={"name": "RCT"}).status_code == 409

    assigned = client.put(f"/api/documents/{paper}/tags", json={"tag_ids": [ml["id"], rct["id"]]})
    assert assigned.status_code == 200
    assert [t["name"] for t in assigned.json()] == ["RCT", "machine learning"]

    db_session.expire_all()
    documents = client.get("/api/documents").json()
    assert {t["name"] for t in documents[0]["tags"]} == {"RCT", "machine learning"}

    assert client.put(f"/api/documents/{paper}/tags", json={"tag_ids": []}).json() == []


def test_cross_user_isolation(client_for, db_session, alice, bob):
    alice_client, bob_client = client_for(alice), client_for(bob)
    alice_paper = add_document(db_session, alice)
    bob_paper = add_document(db_session, bob)
    project_id = alice_client.post("/api/projects", json={"name": "Private"}).json()["id"]
    note_id = alice_client.post("/api/notes", json={"content": "secret", "project_id": project_id}).json()["id"]
    tag_id = alice_client.post("/api/tags", json={"name": "mine"}).json()["id"]

    # Bob can neither see nor touch Alice's resources: always 404, never 403.
    assert bob_client.get("/api/projects").json() == []
    assert bob_client.get(f"/api/projects/{project_id}").status_code == 404
    assert bob_client.patch(f"/api/projects/{project_id}", json={"name": "x"}).status_code == 404
    assert bob_client.delete(f"/api/projects/{project_id}").status_code == 404
    assert bob_client.get(f"/api/notes?project_id={project_id}").json() == []
    assert bob_client.patch(f"/api/notes/{note_id}", json={"content": "x"}).status_code == 404
    assert bob_client.delete(f"/api/notes/{note_id}").status_code == 404
    assert bob_client.get("/api/tags").json() == []
    assert bob_client.delete(f"/api/tags/{tag_id}").status_code == 404

    # Bob cannot attach his note/tag/paper to Alice's objects, nor Alice's paper to his project.
    assert bob_client.post("/api/notes", json={"content": "x", "project_id": project_id}).status_code == 404
    assert bob_client.post("/api/notes", json={"content": "x", "document_id": alice_paper}).status_code == 404
    assert bob_client.put(f"/api/documents/{bob_paper}/tags", json={"tag_ids": [tag_id]}).status_code == 404
    assert bob_client.put(f"/api/documents/{alice_paper}/tags", json={"tag_ids": []}).status_code == 404
    bob_project = bob_client.post("/api/projects", json={"name": "Bob's"}).json()["id"]
    assert (
        bob_client.post(f"/api/projects/{bob_project}/documents", json={"document_id": alice_paper}).status_code
        == 404
    )
    assert (
        alice_client.post(f"/api/projects/{project_id}/documents", json={"document_id": bob_paper}).status_code
        == 404
    )


def test_rls_blocks_direct_cross_user_writes(db_session, alice, bob):
    """Defense in depth: even raw SQL as the `authenticated` role cannot link another user's paper."""
    alice_paper = add_document(db_session, alice)
    project_id = uuid.uuid4()
    db_session.execute(text("SET LOCAL ROLE authenticated"))
    db_session.execute(text("SELECT set_config('request.jwt.claim.sub', :id, true)"), {"id": str(bob.id)})
    db_session.execute(
        text("INSERT INTO public.research_projects (id, owner_user_id, name) VALUES (:id, :owner, 'Bob')"),
        {"id": project_id, "owner": bob.id},
    )
    assert db_session.execute(text("SELECT count(*) FROM public.documents")).scalar() == 0  # Alice's is invisible

    savepoint = db_session.begin_nested()
    with pytest.raises(DBAPIError):
        db_session.execute(
            text(
                "INSERT INTO public.project_documents (project_id, document_id, owner_user_id) "
                "VALUES (:p, :d, :owner)"
            ),
            {"p": project_id, "d": alice_paper, "owner": bob.id},
        )
    savepoint.rollback()

    savepoint = db_session.begin_nested()
    with pytest.raises(DBAPIError):
        db_session.execute(
            text("INSERT INTO public.research_projects (id, owner_user_id, name) VALUES (:id, :owner, 'spoof')"),
            {"id": uuid.uuid4(), "owner": alice.id},
        )
    savepoint.rollback()


def test_new_endpoints_require_authentication():
    from fastapi.testclient import TestClient

    from app.main import app

    client = TestClient(app)
    for method, path in [
        ("get", "/api/profile"),
        ("get", "/api/projects"),
        ("post", "/api/projects"),
        ("get", "/api/notes"),
        ("get", "/api/tags"),
        ("put", f"/api/documents/{uuid.uuid4()}/tags"),
    ]:
        assert getattr(client, method)(path).status_code == 401, path
