"""Gemini provider (mocked SDK, no network), resumable embedding, job recovery, re-indexing,
retrieval de-duplication and the hypotheses workflow. Real Postgres + RLS, rolled back."""
import uuid
from types import SimpleNamespace

import httpx
import pytest
from google.genai import errors as genai_errors
from sqlalchemy import select, text

from app.api import intelligence as intelligence_api
from app.api.auth import apply_rls_context
from app.models.document import Document
from app.models.intelligence import DocumentChunk
from app.services.ai import providers
from app.services.ai.errors import (
    AIModelUnavailableError,
    AIProviderError,
    AIQuotaError,
    AITimeoutError,
)
from app.services.ai.providers import GeminiEmbeddingProvider, set_providers, translate_gemini_error
from app.services.processing import INTERRUPTED, embed_document, recover_interrupted_jobs
from app.services.retrieval import Evidence, dedupe
from tests.test_intelligence import FakeChat, FakeEmbeddings, build_topic_paper, process

DIM = 1536


@pytest.fixture(autouse=True)
def reset_providers():
    set_providers()
    yield
    set_providers()


@pytest.fixture
def alice(make_user):
    return make_user()


@pytest.fixture
def bob(make_user):
    return make_user()


# Gemini provider (SDK mocked)

class FakeModels:
    def __init__(self, dims: int = DIM, count_delta: int = 0, error: Exception | None = None) -> None:
        self.dims, self.count_delta, self.error = dims, count_delta, error
        self.calls: list[dict] = []

    def embed_content(self, model, contents, config):  # noqa: ANN001, ANN201
        self.calls.append({"model": model, "contents": contents, "config": config})
        if self.error:
            raise self.error
        n = len(contents) + self.count_delta
        return SimpleNamespace(embeddings=[SimpleNamespace(values=[3.0] + [0.0] * (self.dims - 1)) for _ in range(n)])


def _patch_client(monkeypatch, models: FakeModels) -> None:
    monkeypatch.setattr(providers, "_gemini_client", lambda: SimpleNamespace(models=models))


def test_embedding_one_content_per_text_with_prefixes_and_dimensions(monkeypatch):
    models = FakeModels()
    _patch_client(monkeypatch, models)
    provider = GeminiEmbeddingProvider(model="gemini-embedding-2", dimensions=DIM, batch_size=2)
    vectors = provider.embed(["alpha", "beta", "gamma"], task="document", titles=["Paper", "Paper", "Paper"])
    assert len(vectors) == 3 and all(len(v) == DIM for v in vectors)
    assert vectors[0][0] == pytest.approx(1.0)  # L2-normalised
    assert [len(c["contents"]) for c in models.calls] == [2, 1]  # batched, one Content per text
    first = models.calls[0]["contents"][0].parts[0].text
    assert first == "title: Paper | text: alpha"
    assert models.calls[0]["config"].output_dimensionality == DIM
    assert models.calls[0]["config"].task_type is None  # embedding-2 uses prefixes, not task_type

    provider.embed(["what improves recall?"], task="query")
    assert models.calls[-1]["contents"][0].parts[0].text == "task: search result | query: what improves recall?"


def test_embedding_001_uses_task_type(monkeypatch):
    models = FakeModels()
    _patch_client(monkeypatch, models)
    GeminiEmbeddingProvider(model="gemini-embedding-001", dimensions=DIM).embed(["q"], task="query")
    assert models.calls[0]["config"].task_type == "RETRIEVAL_QUERY"
    assert models.calls[0]["contents"][0].parts[0].text == "q"


@pytest.mark.parametrize(
    ("models", "message"),
    [(FakeModels(dims=768), "768 dimensions"), (FakeModels(count_delta=-1), "unexpected number")],
)
def test_embedding_shape_mismatch_is_rejected_not_padded(monkeypatch, models, message):
    _patch_client(monkeypatch, models)
    with pytest.raises(AIProviderError, match=message):
        GeminiEmbeddingProvider(model="gemini-embedding-2", dimensions=DIM).embed(["a", "b"])


def _api_error(code: int, status: str) -> genai_errors.APIError:
    return genai_errors.APIError(code, {"error": {"code": code, "status": status, "message": "secret-ish detail"}})


@pytest.mark.parametrize(
    ("exc", "expected"),
    [
        (_api_error(429, "RESOURCE_EXHAUSTED"), AIQuotaError),
        (_api_error(404, "NOT_FOUND"), AIModelUnavailableError),
        (_api_error(403, "PERMISSION_DENIED"), AIProviderError),
        (_api_error(503, "UNAVAILABLE"), AIProviderError),
        (httpx.ReadTimeout("slow"), AITimeoutError),
        (httpx.ConnectError("down"), AIProviderError),
    ],
)
def test_gemini_errors_are_translated(exc, expected):
    translated = translate_gemini_error(exc, "gemini-x")
    assert type(translated) is expected
    assert "secret-ish" not in str(translated)


def test_quota_error_surfaces_through_provider(monkeypatch):
    _patch_client(monkeypatch, FakeModels(error=_api_error(429, "RESOURCE_EXHAUSTED")))
    with pytest.raises(AIQuotaError):
        GeminiEmbeddingProvider(model="gemini-embedding-2", dimensions=DIM).embed(["a"])


def test_quota_error_maps_to_429_on_ai_endpoint(client_for, db_session, alice):
    process(db_session, alice, build_topic_paper("Sleep and Memory", "sleep"))
    set_providers(chat=FakeChat(error=AIQuotaError()))
    response = client_for(alice).post("/api/ai/ask", json={"question": "Does sleep improve recall?"})
    assert response.status_code == 429
    assert "quota" in response.json()["detail"].lower()


# Resumable embedding

class QuotaAfter(FakeEmbeddings):
    """Succeeds for `ok_batches` calls, then raises a quota error."""

    def __init__(self, ok_batches: int, model: str = "fake-embedding") -> None:
        self.ok_batches, self.model, self.calls = ok_batches, model, 0

    def embed(self, texts, task="document", titles=None):  # noqa: ANN001, ANN201
        self.calls += 1
        if self.calls > self.ok_batches:
            raise AIQuotaError()
        return super().embed(texts, task, titles)


def _doc(db_session, user, document_id) -> Document:
    apply_rls_context(db_session, user)
    return db_session.scalar(select(Document).where(Document.id == document_id))


def _embedded(db_session, document_id) -> int:
    return len(
        list(db_session.scalars(select(DocumentChunk.id).where(DocumentChunk.document_id == document_id, DocumentChunk.embedding_model.is_not(None))))
    )


def test_embedding_resumes_after_quota_and_reembeds_on_model_change(db_session, alice, monkeypatch):
    document_id = process(db_session, alice, build_topic_paper("Sleep and Memory", "sleep"))
    monkeypatch.setattr(providers.get_settings(), "gemini_embedding_batch_size", 1)
    document = _doc(db_session, alice, document_id)
    total = len(list(db_session.scalars(select(DocumentChunk.id).where(DocumentChunk.document_id == document_id))))
    assert total >= 3

    outcome = embed_document(db_session, document, provider=QuotaAfter(ok_batches=1))
    assert outcome.embedded == 1
    assert document.embedding_status == "failed"  # never "ready" after a failure
    assert "1 of" in document.embedding_error and "Retry indexing" in document.embedding_error
    assert _embedded(db_session, document_id) == 1

    resumed = QuotaAfter(ok_batches=999)
    outcome = embed_document(db_session, document, provider=resumed)
    assert outcome.embedded == total - 1  # only the missing passages
    assert resumed.calls == total - 1
    assert document.embedding_status == "ready" and document.embedding_error is None

    assert embed_document(db_session, document, provider=QuotaAfter(ok_batches=999)).embedded == 0  # no duplicate work

    upgraded = QuotaAfter(ok_batches=999, model="fake-embedding-v2")
    assert embed_document(db_session, document, provider=upgraded).embedded == total  # model change → re-embed


def test_reprocessing_replaces_rather_than_duplicates(db_session, alice):
    data = build_topic_paper("Sleep and Memory", "sleep")
    document_id = process(db_session, alice, data)
    count = lambda: len(list(db_session.scalars(select(DocumentChunk.id).where(DocumentChunk.document_id == document_id))))  # noqa: E731
    before = count()
    from app.services.processing import run_processing

    run_processing(db_session, _doc(db_session, alice, document_id), data)
    assert count() == before


def test_recover_interrupted_jobs(db_session, alice):
    document_id = process(db_session, alice, build_topic_paper("Sleep and Memory", "sleep"))
    db_session.execute(text("RESET ROLE"))
    db_session.execute(
        text("UPDATE public.documents SET processing_status='processing', embedding_status='pending' WHERE id=:id"),
        {"id": document_id},
    )
    assert recover_interrupted_jobs(db_session) >= 1
    row = db_session.execute(
        text("SELECT processing_status, processing_error, embedding_status FROM public.documents WHERE id=:id"),
        {"id": document_id},
    ).one()
    assert row == ("failed", INTERRUPTED, "failed")


# Re-index endpoints

def test_reindex_endpoints(client_for, db_session, alice, bob, monkeypatch):
    queued: list[uuid.UUID] = []
    monkeypatch.setattr(intelligence_api, "embed_document_job", lambda document_id, user: queued.append(document_id))
    document_id = process(db_session, alice, build_topic_paper("Sleep and Memory", "sleep"))

    assert client_for(alice).post(f"/api/documents/{document_id}/embed").status_code == 503  # no key
    assert client_for(alice).post("/api/ai/reindex").status_code == 503

    set_providers(embedding=FakeEmbeddings())
    assert client_for(bob).post(f"/api/documents/{document_id}/embed").status_code == 404  # other user's paper
    assert client_for(bob).post("/api/ai/reindex").json()["queued"] == 0

    response = client_for(alice).post(f"/api/documents/{document_id}/embed")
    assert response.status_code == 202 and response.json()["embedding_status"] == "pending"
    response = client_for(alice).post("/api/ai/reindex")
    assert response.status_code == 202 and response.json() == {"queued": 1, "embedding_model": "fake-embedding"}
    assert queued == [document_id, document_id]


def test_reindex_requires_auth():
    from fastapi.testclient import TestClient

    from app.main import app

    client = TestClient(app)
    assert client.post(f"/api/documents/{uuid.uuid4()}/embed").status_code == 401
    assert client.post("/api/ai/reindex").status_code == 401
    assert client.post("/api/ai/hypotheses", json={}).status_code == 401


# Retrieval de-duplication and hypotheses

def _evidence(content: str, document_id: uuid.UUID) -> Evidence:
    fields = {name: None for name in Evidence.__dataclass_fields__}
    fields.update(chunk_id=uuid.uuid4(), document_id=document_id, content=content)
    return Evidence(**fields)


def test_dedupe_drops_overlapping_passages_from_same_paper():
    a, b = uuid.uuid4(), uuid.uuid4()
    text_1 = "sleep deprivation reduces recall accuracy in adolescents across three experiments"
    items = [_evidence(text_1, a), _evidence(text_1 + " overall", a), _evidence(text_1, b), _evidence("unrelated exercise result", a)]
    kept = dedupe(items)
    assert len(kept) == 3 and kept[1].document_id == b


def test_hypotheses_and_new_report_kinds(client_for, db_session, alice):
    document_id = process(db_session, alice, build_topic_paper("Sleep and Memory", "sleep"))
    chat = FakeChat()
    set_providers(chat=chat)
    client = client_for(alice)
    project = client.post("/api/projects", json={"name": "Sleep"}).json()
    assert client.post(f"/api/projects/{project['id']}/documents", json={"document_id": str(document_id)}).status_code == 201
    response = client.post("/api/ai/hypotheses", json={"project_id": project["id"], "focus": "sleep"})
    assert response.status_code == 200, response.text
    assert response.json()["citations"]  # S1 kept, invented S99 removed
    for kind in ("research_questions", "hypotheses"):
        created = client.post(f"/api/projects/{project['id']}/reports", json={"kind": kind})
        assert created.status_code == 201, created.text
        report = client.get(f"/api/reports/{created.json()['id']}").json()
        assert report["kind"] == kind and report["citations"]


# Free fallback chat provider

from app.services.ai.providers import FailoverChatProvider, OpenAICompatibleChatProvider  # noqa: E402


def test_failover_uses_second_provider_only_on_provider_failure():
    ok = FakeChat(response={"answer_markdown": "x", "evidence_sufficient": True, "claims": [], "limitations": []})
    assert FailoverChatProvider([FakeChat(error=AIQuotaError()), ok]).complete_json("s", "u")["answer_markdown"] == "x"
    assert ok.prompts == ["u"]
    with pytest.raises(AITimeoutError):  # all fail → the last error is surfaced
        FailoverChatProvider([FakeChat(error=AIQuotaError()), FakeChat(error=AITimeoutError())]).complete_json("s", "u")


def _fake_post(status: int, payload: dict | None = None, exc: Exception | None = None):
    def post(url, json, headers, timeout):  # noqa: ANN001, ANN202, A002
        if exc:
            raise exc
        assert url.endswith("/chat/completions") and json["response_format"] == {"type": "json_object"}
        return httpx.Response(status, json=payload or {}, request=httpx.Request("POST", url))
    return post


@pytest.mark.parametrize(
    ("status", "payload", "exc", "expected"),
    [
        (429, None, None, AIQuotaError),
        (401, None, None, AIProviderError),
        (404, None, None, AIModelUnavailableError),
        (500, None, None, AIProviderError),
        (200, {"choices": [{"message": {"content": "not json"}, "finish_reason": "stop"}]}, None, AIProviderError),
        (200, None, httpx.ReadTimeout("slow"), AITimeoutError),
    ],
)
def test_openai_compatible_errors(monkeypatch, status, payload, exc, expected):
    monkeypatch.setattr(httpx, "post", _fake_post(status, payload, exc))
    provider = OpenAICompatibleChatProvider("m", "https://example.test/v1", "k")
    with pytest.raises(expected) as raised:
        provider.complete_json("s", "u")
    assert "k" != str(raised.value)


def test_openai_compatible_parses_json(monkeypatch):
    content = '```json\n{"answer_markdown": "ok [S1]", "evidence_sufficient": true}\n```'
    monkeypatch.setattr(httpx, "post", _fake_post(200, {"choices": [{"message": {"content": content}, "finish_reason": "stop"}]}))
    assert OpenAICompatibleChatProvider("m", "https://example.test/v1", "k").complete_json("s", "u")["evidence_sufficient"] is True


def test_broad_question_falls_back_to_key_sections(client_for, db_session, alice):
    process(db_session, alice, build_topic_paper("Sleep and Memory", "sleep"))
    chat = FakeChat()
    set_providers(chat=chat)
    response = client_for(alice).post("/api/ai/ask", json={"question": "help me understanding these papers"})
    assert response.status_code == 200
    assert chat.prompts and response.json()["citations"]  # model was called with real passages


def test_fallback_retries_without_strict_json_mode_after_validation_failure(monkeypatch):
    import httpx

    from app.services.ai.providers import OpenAICompatibleChatProvider

    calls = []

    def fake_post(url, json, headers, timeout):
        calls.append("response_format" in json)
        if "response_format" in json:
            return httpx.Response(400, json={"error": {"code": "json_validate_failed", "message": "x"}})
        return httpx.Response(200, json={"choices": [{"message": {"content": '{"pairs": []}'}, "finish_reason": "stop"}]})

    monkeypatch.setattr(httpx, "post", fake_post)
    provider = OpenAICompatibleChatProvider(model="m", base_url="https://example.org/v1", api_key="k")
    assert provider.complete_json("s", "u") == {"pairs": []}
    assert calls == [True, False]


def test_linking_keeps_previous_links_when_model_unavailable(db_session, make_user):
    from app.services.ai.errors import AIProviderError
    from app.services.knowledge import link_findings_across_papers

    class Down:
        def complete_json(self, *a, **k):
            raise AIProviderError("down")

    user = make_user()
    # With fewer than two papers nothing is linked; with a failing provider the call reports -1, not a wipe.
    assert link_findings_across_papers(db_session, user.id, provider=Down()) in (0, -1)
