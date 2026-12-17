"""PDF intelligence (sections, chunks), pgvector embeddings and research reports.

Revision ID: 0003_pdf_intelligence_and_ai
Revises: 0002_research_management

Additive only: new nullable/defaulted columns on documents and new tables.
Vectors use Supabase's pgvector extension in the `extensions` schema.
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0003_pdf_intelligence_and_ai"
down_revision = "0002_research_management"
branch_labels = None
depends_on = None

UUID = postgresql.UUID(as_uuid=True)
NOW = sa.func.now()
EMBEDDING_DIMENSIONS = 1536

OWN = "owner_user_id = auth.uid()"
OWNS_DOCUMENT = "EXISTS (SELECT 1 FROM public.documents d WHERE d.id = document_id AND d.owner_user_id = auth.uid())"
OWNS_PROJECT = "EXISTS (SELECT 1 FROM public.research_projects p WHERE p.id = project_id AND p.owner_user_id = auth.uid())"

POLICIES: dict[str, tuple[str, dict[str, tuple[str, str | None, str | None]]]] = {
    "document_sections": (
        "SELECT, INSERT, DELETE",
        {
            "select_own": ("SELECT", OWN, None),
            "insert_own": ("INSERT", None, f"{OWN} AND {OWNS_DOCUMENT}"),
            "delete_own": ("DELETE", OWN, None),
        },
    ),
    "document_chunks": (
        "SELECT, INSERT, UPDATE, DELETE",
        {
            "select_own": ("SELECT", OWN, None),
            "insert_own": ("INSERT", None, f"{OWN} AND {OWNS_DOCUMENT}"),
            "update_own": ("UPDATE", OWN, f"{OWN} AND {OWNS_DOCUMENT}"),
            "delete_own": ("DELETE", OWN, None),
        },
    ),
    "reports": (
        "SELECT, INSERT, UPDATE, DELETE",
        {
            "select_own": ("SELECT", OWN, None),
            "insert_own": ("INSERT", None, f"{OWN} AND {OWNS_PROJECT}"),
            "update_own": ("UPDATE", OWN, f"{OWN} AND {OWNS_PROJECT}"),
            "delete_own": ("DELETE", OWN, None),
        },
    ),
}

DOCUMENT_COLUMNS = [
    sa.Column("title", sa.Text(), nullable=True),
    sa.Column("authors", sa.Text(), nullable=True),
    sa.Column("publication_year", sa.Integer(), nullable=True),
    sa.Column("doi", sa.String(255), nullable=True),
    sa.Column("abstract", sa.Text(), nullable=True),
    sa.Column("page_count", sa.Integer(), nullable=True),
    sa.Column("processing_status", sa.String(20), nullable=False, server_default="pending"),
    sa.Column("processing_error", sa.Text(), nullable=True),
    sa.Column("embedding_status", sa.String(20), nullable=False, server_default="none"),
    sa.Column("extraction_version", sa.Integer(), nullable=True),
    sa.Column("processed_at", sa.DateTime(timezone=True), nullable=True),
]


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS vector WITH SCHEMA extensions")

    for column in DOCUMENT_COLUMNS:
        op.add_column("documents", column)
    op.create_check_constraint(
        "ck_documents_processing_status",
        "documents",
        "processing_status IN ('pending','processing','ready','failed','unsupported')",
    )
    op.create_check_constraint(
        "ck_documents_embedding_status",
        "documents",
        "embedding_status IN ('none','pending','ready','failed','disabled')",
    )
    # The backend updates processing metadata for the verified owner.
    op.execute("GRANT UPDATE ON public.documents TO authenticated")
    op.execute(
        'CREATE POLICY "documents_update_own" ON public.documents '
        f"FOR UPDATE USING ({OWN}) WITH CHECK ({OWN})"
    )

    op.create_table(
        "document_sections",
        sa.Column("id", UUID, primary_key=True),
        sa.Column("document_id", UUID, sa.ForeignKey("documents.id", ondelete="CASCADE"), nullable=False),
        sa.Column("owner_user_id", UUID, sa.ForeignKey("profiles.id", ondelete="CASCADE"), nullable=False),
        sa.Column("ordinal", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(30), nullable=False),
        sa.Column("heading", sa.Text(), nullable=True),
        sa.Column("page_start", sa.Integer(), nullable=False),
        sa.Column("page_end", sa.Integer(), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.UniqueConstraint("document_id", "ordinal", name="uq_document_sections_document_ordinal"),
        sa.CheckConstraint("page_start >= 1 AND page_end >= page_start", name="ck_document_sections_pages"),
    )

    op.create_table(
        "document_chunks",
        sa.Column("id", UUID, primary_key=True),
        sa.Column("document_id", UUID, sa.ForeignKey("documents.id", ondelete="CASCADE"), nullable=False),
        sa.Column("owner_user_id", UUID, sa.ForeignKey("profiles.id", ondelete="CASCADE"), nullable=False),
        sa.Column("section_id", UUID, sa.ForeignKey("document_sections.id", ondelete="CASCADE"), nullable=True),
        sa.Column("ordinal", sa.Integer(), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("page_start", sa.Integer(), nullable=False),
        sa.Column("page_end", sa.Integer(), nullable=False),
        sa.Column("section_kind", sa.String(30), nullable=False),
        sa.Column("heading", sa.Text(), nullable=True),
        sa.Column("token_count", sa.Integer(), nullable=False),
        sa.Column("embedding_model", sa.String(100), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=NOW, nullable=False),
        sa.UniqueConstraint("document_id", "ordinal", name="uq_document_chunks_document_ordinal"),
        sa.CheckConstraint("page_start >= 1 AND page_end >= page_start", name="ck_document_chunks_pages"),
    )
    op.execute(f"ALTER TABLE public.document_chunks ADD COLUMN embedding extensions.vector({EMBEDDING_DIMENSIONS})")
    op.execute(
        "ALTER TABLE public.document_chunks ADD COLUMN search_vector tsvector "
        "GENERATED ALWAYS AS (to_tsvector('english', coalesce(heading, '') || ' ' || content)) STORED"
    )
    # Owner-first composite index: every retrieval query is scoped to one user.
    op.create_index("ix_document_chunks_owner_document", "document_chunks", ["owner_user_id", "document_id"])
    op.execute("CREATE INDEX ix_document_chunks_search_vector ON public.document_chunks USING gin (search_vector)")
    # HNSW (cosine) for approximate nearest neighbour; works well from small to ~millions of rows
    # without the training step IVFFlat needs.
    op.execute(
        "CREATE INDEX ix_document_chunks_embedding_hnsw ON public.document_chunks "
        "USING hnsw (embedding extensions.vector_cosine_ops)"
    )

    op.create_table(
        "reports",
        sa.Column("id", UUID, primary_key=True),
        sa.Column("owner_user_id", UUID, sa.ForeignKey("profiles.id", ondelete="CASCADE"), nullable=False),
        sa.Column("project_id", UUID, sa.ForeignKey("research_projects.id", ondelete="CASCADE"), nullable=False),
        sa.Column("kind", sa.String(40), nullable=False),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("citations", postgresql.JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=NOW, nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=NOW, nullable=False),
        sa.CheckConstraint(
            "kind IN ('literature_review','comparison','gap_analysis','questions_hypotheses','experiment_plan','summary')",
            name="ck_reports_kind",
        ),
    )
    op.create_index("ix_reports_project_updated", "reports", ["project_id", "updated_at"])

    for table, (grants, policies) in POLICIES.items():
        op.execute(f"ALTER TABLE public.{table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"GRANT {grants} ON public.{table} TO authenticated")
        for suffix, (command, using, check) in policies.items():
            sql = f'CREATE POLICY "{table}_{suffix}" ON public.{table} FOR {command}'
            if using:
                sql += f" USING ({using})"
            if check:
                sql += f" WITH CHECK ({check})"
            op.execute(sql)


def downgrade() -> None:
    for table, (grants, policies) in reversed(list(POLICIES.items())):
        for suffix in policies:
            op.execute(f'DROP POLICY IF EXISTS "{table}_{suffix}" ON public.{table}')
        op.execute(f"REVOKE {grants} ON public.{table} FROM authenticated")
    op.drop_table("reports")
    op.drop_table("document_chunks")
    op.drop_table("document_sections")
    op.execute('DROP POLICY IF EXISTS "documents_update_own" ON public.documents')
    op.execute("REVOKE UPDATE ON public.documents FROM authenticated")
    op.drop_constraint("ck_documents_embedding_status", "documents")
    op.drop_constraint("ck_documents_processing_status", "documents")
    for column in reversed(DOCUMENT_COLUMNS):
        op.drop_column("documents", column.name)
    # The vector extension is left installed (it may be used elsewhere in the project).
