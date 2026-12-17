# ResearchMind

An AI-powered academic research workspace. Researchers organize projects, upload PDF papers, and get
structured extraction, semantic search, paper comparison, *potential* research gaps, research
questions and hypotheses, and evidence-backed reports. Every AI statement is traceable to a
cited passage (paper + page), and model interpretation is labelled separately from source evidence.

## Architecture

A modular monolith:

| Layer | Technology |
| --- | --- |
| Frontend | Next.js 14 (App Router), React 18, TypeScript, Tailwind, Supabase SSR auth |
| API | FastAPI, SQLAlchemy 2, Alembic, `pg8000` (pure-Python driver) |
| Data | Supabase Postgres (relational data, chunk text, **pgvector** embeddings, full-text index) |
| Files | Private Supabase Storage bucket `research-documents` (signed URLs only) |
| PDF | PyMuPDF: text, metadata, font-aware heading/section detection, page-preserving chunking |
| AI | Google Gemini via `google-genai` (chat `gemini-3.5-flash-lite`, embeddings `gemini-embedding-2` at 1536 dims), behind provider interfaces |
| OCR | Windows built-in OCR (Windows.Media.Ocr) for image-only pages; Tesseract if installed |

```
upload ─▶ Storage (private) ─▶ background job: extract ▶ clean ▶ sections ▶ chunks ─▶ Postgres
                                                              └▶ embeddings ─▶ pgvector
question ─▶ hybrid retrieval (pgvector cosine + Postgres full-text, fused by RRF, owner-scoped)
         ─▶ numbered evidence [S1..Sn] ─▶ LLM (JSON) ─▶ server-side citation validation ─▶ UI
```

Backend modules (`backend/app`):

- `api/` – thin routers: documents, projects, notes, tags, profile, intelligence (search, AI, reports).
- `services/pdf/` – extraction, cleaning, section detection, chunking (pure functions, unit-tested).
- `services/processing.py` – background job that stores sections/chunks and embeddings; failures are recorded, never shown as success.
- `services/vector_store.py` – `VectorStore` interface + `PgVectorStore`; a Qdrant implementation can be added without touching retrieval or prompts.
- `services/retrieval.py` – scope resolution (library / project / selected papers) and hybrid retrieval.
- `services/research.py` – prompts and grounding rules for ask, summarize, compare, gaps, questions/hypotheses and reports.
- `services/ai/providers.py` – the only module that talks to Gemini (timeouts, retries on 5xx only, error translation); swappable for fakes in tests.

### Key design decisions

- **pgvector instead of Qdrant.** The Qdrant client depends on `grpcio`, whose DLL is blocked by Windows Smart App Control on the development machine. pgvector (0.8, already available in Supabase) keeps vectors next to the chunk rows under the same RLS policies, with no extra service. Vectors are sent as text literals cast to `extensions.vector`, so no compiled Python package is needed. Index: HNSW (cosine), which needs no training step and suits this workload.
- **Hybrid retrieval.** Postgres full-text search runs alongside vector search and the results are fused with reciprocal rank fusion. Search therefore still works, in "keyword" mode, when no Gemini key is configured.
- **Papers are not duplicated across projects.** `project_documents` links a paper to any number of projects, and vector search scopes to a project by joining through it. Chunks are not copied per project.
- **Grounding is enforced on the server, not just in the prompt.** Citation markers that don't match a supplied passage are stripped, "source" claims without a valid citation are downgraded to "inference", empty retrieval never calls the model, and scope notes state which papers were considered. Research gaps are always framed as relative to the indexed papers.
- **Background processing uses FastAPI `BackgroundTasks`** (no Celery or Redis). This fits a single local process. The UI polls `processing_status`.

## Security model

- Supabase Auth issues tokens. FastAPI verifies each token with Supabase Auth, with a 60-second cache keyed by a hash of the token and one retry on transient errors.
- Every query runs as the Postgres `authenticated` role with `auth.uid()` set. The context is re-applied at the start of every transaction, so it survives commits. Queries also filter explicitly by owner.
- RLS is enabled on every table. Link tables, notes, chunks and reports can only reference rows the user owns.
- Supabase also exposes `public` through PostgREST, so direct writes are restricted: `documents.storage_path` and the owner can't be changed, and inserts must use the canonical `{uid}/{document}.pdf` path. The backend also checks that path before any service-role Storage access.
- Storage is private and downloads are 5-minute signed URLs. The service-role key, `DATABASE_URL` and `GEMINI_API_KEY` are backend-only.
- PDFs are untrusted: page and text caps, fixed error messages, and evidence text is escaped inside the prompt's source wrapper. AI endpoints are rate-limited per user (30 calls per 10 minutes).

## Prerequisites

- Python 3.11+, Node.js 20+
- The existing Supabase project (Auth, Postgres with the `vector` extension available, Storage)
- Optional: a Google Gemini API key (free tier) for AI features

## Configuration

Root `.env` (backend only; see `.env.example`): `SUPABASE_URL`, `SUPABASE_ANON_KEY`,
`SUPABASE_SERVICE_ROLE_KEY`, `DATABASE_URL`, optional `DATABASE_SSL_CA_CERT`, and optional AI settings:

```dotenv
GEMINI_API_KEY=                          # leave empty to run without AI
GEMINI_CHAT_MODEL=gemini-3.5-flash-lite  # or gemini-3.8-flash for higher quality (fewer free requests)
GEMINI_EMBEDDING_MODEL=gemini-embedding-2
EMBEDDING_DIMENSIONS=1536                # must match document_chunks.embedding
```

Chunking (`CHUNK_*`), OCR (`OCR_*`), timeout and retry settings are listed in `.env.example`.

`frontend/.env.local`: `NEXT_PUBLIC_SUPABASE_URL`, `NEXT_PUBLIC_SUPABASE_ANON_KEY`,
`NEXT_PUBLIC_API_URL=http://localhost:8000`. Never put service-role, database or Gemini keys in `NEXT_PUBLIC_*` variables.

### Activating AI (Gemini)

1. Create a free key in Google AI Studio (https://aistudio.google.com/apikey).
2. Add it to the **root** `.env` as `GEMINI_API_KEY=...` (never in `frontend/.env.local`), then restart the API.
3. In **Documents**, click **Index papers** (or **Index for semantic search** on a paper). Existing
   passages are embedded without re-extracting the PDFs.

Without a key, everything except AI generation and semantic search works: upload, extraction,
OCR, chunking, storage, keyword search, projects, notes, tags and report editing.

**Free-tier limits.** Gemini's free tier is limited per project in requests per minute and per day
(see your limits in AI Studio; daily limits reset at midnight Pacific time). ResearchMind never
switches to a paid model or another provider. A quota error (HTTP 429) is shown as such and is not
retried automatically. Indexing commits each batch, so after a quota error **Retry indexing**
continues where it stopped. The app also limits each user to 30 AI requests per 10 minutes. On the
free tier, Google may use prompts to improve its products; don't index confidential papers there.

**Free fallback for answers.** Optionally set `FALLBACK_CHAT_API_KEY` (default endpoint: Groq's
free plan, model `openai/gpt-oss-20b`). If a Gemini answer fails because of quota, an outage or a
timeout, the same grounded prompt goes to the fallback, and citations are validated the same way.
Search embeddings don't fail over: vectors from different models can't be mixed. If Gemini embedding
is unavailable, search falls back to keyword mode.

**Changing the embedding model.** `gemini-embedding-001` and `gemini-embedding-2` vectors are not
compatible. After changing `GEMINI_EMBEDDING_MODEL`, click **Index papers** to re-embed. Only passages
indexed with a different model are re-embedded.

## Run locally (Windows / PowerShell)

Smart App Control on this machine blocks SQLAlchemy's compiled extension, so install SQLAlchemy as pure Python:

```powershell
py -m venv .venv
$env:DISABLE_SQLALCHEMY_CEXT = "1"
.\.venv\Scripts\python -m pip install --no-binary sqlalchemy "sqlalchemy>=2.0,<3.0"
.\.venv\Scripts\python -m pip install -r backend\requirements-dev.txt

cd backend
..\.venv\Scripts\python -m alembic upgrade head
..\.venv\Scripts\python -m uvicorn app.main:app --reload     # http://localhost:8000/docs
```

```powershell
cd frontend
npm install
npm run dev:clean      # http://localhost:3000
```

`dev:clean` deletes `.next` before starting, because OneDrive sync corrupts it between runs (`readlink EINVAL`).

## Tests

| Suite | Command | Notes |
| --- | --- | --- |
| Backend unit + integration | `cd backend; ..\.venv\Scripts\python -m pytest` | Integration tests use the dev database with real RLS. Each test runs in one transaction that is always rolled back. AI uses deterministic fake providers. |
| Frontend static | `cd frontend; npm run lint; npm run typecheck` | |
| End-to-end (browser) | `cd frontend; npx playwright install chromium; npm run test:e2e` | Starts both servers and creates two confirmed throwaway users (`e2e-*@example.com`) through the Supabase admin API. Teardown deletes those users and their files. UI registration is skipped when the project requires email confirmation. |

## API overview

All `/api/*` endpoints require `Authorization: Bearer <Supabase access token>`. A missing resource and another user's resource both return `404`. Interactive docs: `/docs`.

| Area | Endpoints |
| --- | --- |
| Documents | `GET/POST /api/documents`, `GET /api/documents/{id}`, `GET /api/documents/{id}/sections/{sid}`, `POST /api/documents/{id}/process`, `POST /api/documents/{id}/embed`, `GET /api/documents/{id}/download`, `DELETE /api/documents/{id}`, `PUT /api/documents/{id}/tags` |
| Projects | `GET/POST /api/projects`, `GET/PATCH/DELETE /api/projects/{id}`, `POST /api/projects/{id}/documents`, `DELETE /api/projects/{id}/documents/{doc}` |
| Notes, tags, profile | `GET/POST /api/notes`, `PATCH/DELETE /api/notes/{id}`, `GET/POST /api/tags`, `DELETE /api/tags/{id}`, `GET/PATCH /api/profile` |
| Search & AI | `POST /api/search`, `GET /api/ai/status`, `POST /api/ai/{ask,summarize,compare,gaps,questions,hypotheses}`, `POST /api/ai/reindex` |
| Reports | `GET/POST /api/projects/{id}/reports`, `GET/PATCH/DELETE /api/reports/{id}` |
| Verified answers | `GET /api/answers`, `GET/DELETE /api/answers/{id}` (every AI answer is stored with its claim-level verification) |
| Knowledge graph | `GET/POST /api/documents/{id}/knowledge`, `GET /api/projects/{id}/knowledge` |
| Research Mode | `GET /api/literature/search?q=`, `POST /api/literature/import` |
| Experiments | `GET/POST /api/projects/{id}/experiments`, `GET/PATCH/DELETE /api/experiments/{id}`, `POST /api/experiments/{id}/results`, `DELETE /api/experiments/{id}/results/{rid}` |

## Database migrations

`0001` profiles and documents · `0002` projects, links, notes, tags · `0003` pgvector, sections, chunks
(HNSW and GIN indexes), reports · `0004` restricts direct document writes · `0005` backfills missing profiles · `0006` embedding errors, OCR page counts, processing start time, new report kinds · `0007` evidence verification (stored answers and claims, provenance, progress) · `0008` knowledge graph · `0009` Research Mode provenance · `0010` experiments and results. All migrations are additive and include RLS, grants and a downgrade.

## Deployment

See [DEPLOYMENT.md](DEPLOYMENT.md) for production builds, environment variables, migrations,
Supabase settings, OCR on Linux and the single-instance requirement for the backend.

## Known limitations

- OCR uses Windows' built-in engine (installed OCR languages only) or Tesseract if present; on other systems without Tesseract, scanned PDFs are reported as unsupported. OCR text can contain recognition errors.
- Section detection is heuristic (font size, bold, numbering and keywords), so unusual layouts may fall into "other" sections.
- Real-service validation, with its results and known failure cases, is in [EVALUATION_REPORT.md](EVALUATION_REPORT.md). The evaluation set is small: 7 papers on one topic.
- Claim verification combines deterministic checks (citations, numbers, quotes, clause-level negation, overstatement, abstract-only detail, and same-paper non-significance) with an advisory second model pass. It reduces hallucinated support but does not guarantee it.
- Links between papers (agree/contradict) are proposed by the model and checked against the recorded effect directions. Precision was high in evaluation, but recall is low.
- Research Mode: Semantic Scholar is usually rate-limited without `SEMANTIC_SCHOLAR_API_KEY`. Many publishers block automated PDF downloads, so those papers are imported as clearly labelled abstract-only records.

## Privacy: what leaves your machine

- **Google Gemini** (when `GEMINI_API_KEY` is set) receives extracted passages, abstracts and questions for embeddings, answers, verification and knowledge extraction. Uploaded PDF files themselves are never sent. On the free tier, Google may use this content to improve its products, so don't index confidential papers.
- **Groq** (when `FALLBACK_CHAT_API_KEY` is set) receives the same prompt only when Gemini fails for an answer.
- **OpenAlex / Semantic Scholar** receive only your search text and the catalogue ID of a paper you import, never your identity or documents.
- **Publisher sites** receive a download request when you import an open-access PDF.
