# Deploying ResearchMind

ResearchMind has two deployable parts plus a managed Supabase project:

| Part | What it is | Runs as |
|---|---|---|
| `frontend/` | Next.js 14 app | `npm run build` then `npm run start` (Node 18.17+) |
| `backend/` | FastAPI API, background PDF processing | `uvicorn app.main:app` (Python 3.11+) |
| Supabase | Postgres + pgvector, Auth, private Storage | managed (already in use) |

Everything is configured through environment variables; nothing in the code is tied to one machine.

## 1. Backend

**Install**

```bash
cd backend
pip install -r requirements.txt          # production (tests: requirements-dev.txt)
```

**Environment variables** — see `.env.example` for the full list. Required:

| Variable | Notes |
|---|---|
| `SUPABASE_URL`, `SUPABASE_ANON_KEY` | Supabase project |
| `SUPABASE_SERVICE_ROLE_KEY` | secret, backend only |
| `DATABASE_URL` | Postgres connection string (secret) |
| `CORS_ORIGINS` | the frontend's public origin, e.g. `https://researchmind.example.com` (comma-separate several) |

Optional: `GEMINI_API_KEY` (AI features), `FALLBACK_CHAT_API_KEY` (backup answers),
`OPENALEX_API_KEY`, `SEMANTIC_SCHOLAR_API_KEY`, `OCR_ENGINE`, `MAX_CONCURRENT_JOBS`.
Without an AI key the app still runs; AI screens show a "not configured" message.

**Migrate the database** (once per release, before starting the new version)

```bash
cd backend
python -m alembic upgrade head
```

**Start**

```bash
cd backend
uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000} --proxy-headers --forwarded-allow-ips="*"
```

Health check: `GET /health` → `{"status": "ok"}`.

**Run exactly one backend instance (one process, no `--workers`).** PDF processing runs as
background tasks inside the API process, and on startup the API resets papers left in
`processing` by a previous shutdown. A second instance would reset the first one's running jobs,
and the per-user AI rate limit is kept in memory. Scaling beyond one instance needs a shared job
queue and rate limiter first.

**OCR for scanned PDFs on Linux.** Windows OCR is used locally; on Linux install Tesseract:

```bash
apt-get install -y tesseract-ocr tesseract-ocr-eng
```

and set `OCR_ENGINE=tesseract` (and `TESSDATA_PREFIX` if Tesseract's data directory is not
found automatically). Without an OCR engine, scanned pages are reported as unreadable instead of
being processed; text-based PDFs are unaffected.

## 2. Frontend

**Environment variables** — see `frontend/.env.example`. They are embedded at **build time**, so
set them before `npm run build`:

| Variable | Value |
|---|---|
| `NEXT_PUBLIC_SUPABASE_URL` | Supabase project URL |
| `NEXT_PUBLIC_SUPABASE_ANON_KEY` | Supabase anon (public) key |
| `NEXT_PUBLIC_API_URL` | the backend's public URL, e.g. `https://api.researchmind.example.com` |

Never put the service-role key, database URL or AI keys in frontend variables.

```bash
cd frontend
npm ci
npm run build
npm run start            # serves on $PORT (default 3000)
```

## 3. Supabase settings

In the Supabase dashboard → **Authentication → URL Configuration**:

- **Site URL:** the frontend's public URL.
- **Redirect URLs:** add `https://<your-frontend>/auth/callback`.

The `research-documents` Storage bucket must stay **private**; all migrations (tables, RLS
policies, grants) are applied by `alembic upgrade head`.

## 4. Release checklist

- [ ] Backend tests pass: `pip install -r requirements-dev.txt && python -m pytest`
- [ ] Frontend checks pass: `npm run lint && npm run typecheck && npm test && npm run build`
- [ ] `alembic upgrade head` ran against the production database
- [ ] `CORS_ORIGINS` and `NEXT_PUBLIC_API_URL` point at the real public URLs (HTTPS)
- [ ] Supabase Site URL and redirect URL updated
- [ ] One backend instance only; `GET /health` returns ok
- [ ] Secrets are set in the host's secret store, not committed

## 5. Costs and limits

All external services are used on free tiers: Gemini (rate-limited per minute and per day),
Groq (rate-limited), Supabase free plan, OpenAlex and Semantic Scholar. None of them charges
unless billing is enabled or the plan is upgraded in that provider's console. When a free limit
is reached, the API returns a clear "quota exhausted" error (HTTP 429) instead of failing silently.
On Gemini's free tier, submitted text may be used by Google to improve its products, so do not
index confidential papers on a free key.
