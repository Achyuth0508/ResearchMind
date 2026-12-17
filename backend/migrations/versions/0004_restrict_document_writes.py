"""Restrict direct writes to documents (Supabase exposes `public` through PostgREST).

Revision ID: 0004_restrict_document_writes
Revises: 0003_pdf_intelligence_and_ai

- UPDATE is limited to processing/metadata columns, so storage_path/owner cannot be rewritten.
- INSERT/UPDATE policies require storage_path to live under the owner's own folder, closing a
  path where a user could register another user's Storage object as their own document.
"""
from alembic import op

revision = "0004_restrict_document_writes"
down_revision = "0003_pdf_intelligence_and_ai"
branch_labels = None
depends_on = None

UPDATABLE = (
    "title, authors, publication_year, doi, abstract, page_count, processing_status, "
    "processing_error, embedding_status, extraction_version, processed_at"
)
OWN_PATH = "owner_user_id = auth.uid() AND storage_path = (auth.uid()::text || '/' || id::text || '.pdf')"


def upgrade() -> None:
    op.execute("REVOKE UPDATE ON public.documents FROM authenticated")
    op.execute(f"GRANT UPDATE ({UPDATABLE}) ON public.documents TO authenticated")
    op.execute('DROP POLICY IF EXISTS "documents_insert_own" ON public.documents')
    op.execute(f'CREATE POLICY "documents_insert_own" ON public.documents FOR INSERT WITH CHECK ({OWN_PATH})')
    op.execute('DROP POLICY IF EXISTS "documents_update_own" ON public.documents')
    op.execute(
        'CREATE POLICY "documents_update_own" ON public.documents '
        f"FOR UPDATE USING (owner_user_id = auth.uid()) WITH CHECK ({OWN_PATH})"
    )


def downgrade() -> None:
    op.execute('DROP POLICY IF EXISTS "documents_update_own" ON public.documents')
    op.execute(
        'CREATE POLICY "documents_update_own" ON public.documents '
        "FOR UPDATE USING (owner_user_id = auth.uid()) WITH CHECK (owner_user_id = auth.uid())"
    )
    op.execute('DROP POLICY IF EXISTS "documents_insert_own" ON public.documents')
    op.execute(
        'CREATE POLICY "documents_insert_own" ON public.documents FOR INSERT WITH CHECK (owner_user_id = auth.uid())'
    )
    op.execute(f"REVOKE UPDATE ({UPDATABLE}) ON public.documents FROM authenticated")
    op.execute("GRANT UPDATE ON public.documents TO authenticated")
