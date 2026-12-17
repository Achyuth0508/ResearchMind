"""Evidence provenance, processing progress, persisted research answers and claim verification.

Revision ID: 0007_evidence_verification
Revises: 0006_processing_reliability

Additive only: new defaulted/nullable columns and new tables (RLS, grants, downgrade included).
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0007_evidence_verification"
down_revision = "0006_processing_reliability"
branch_labels = None
depends_on = None

UUID = postgresql.UUID(as_uuid=True)
JSONB = postgresql.JSONB()
NOW = sa.func.now()
OWN = "owner_user_id = auth.uid()"
OWNS_ANSWER = "EXISTS (SELECT 1 FROM public.research_answers a WHERE a.id = answer_id AND a.owner_user_id = auth.uid())"
OWNS_PROJECT_OR_NULL = (
    "(project_id IS NULL OR EXISTS (SELECT 1 FROM public.research_projects p "
    "WHERE p.id = project_id AND p.owner_user_id = auth.uid()))"
)
PROGRESS_COLUMNS = ("processing_stage", "embedding_done", "embedding_total", "extraction_quality")
SOURCE_TYPES = "'upload','external_full_text','external_abstract'"
CLAIM_STATUSES = "'supported','partially_supported','unsupported','contradicted','uncertain','not_applicable'"


def upgrade() -> None:
    op.add_column("documents", sa.Column("source_type", sa.String(30), nullable=False, server_default="upload"))
    op.create_check_constraint("ck_documents_source_type", "documents", f"source_type IN ({SOURCE_TYPES})")
    op.add_column("documents", sa.Column("processing_stage", sa.String(30), nullable=True))
    op.add_column("documents", sa.Column("embedding_done", sa.Integer(), nullable=True))
    op.add_column("documents", sa.Column("embedding_total", sa.Integer(), nullable=True))
    op.add_column("documents", sa.Column("extraction_quality", JSONB, nullable=True))
    op.execute(f"GRANT UPDATE ({', '.join(PROGRESS_COLUMNS)}) ON public.documents TO authenticated")

    op.add_column(
        "document_chunks", sa.Column("extraction_method", sa.String(12), nullable=False, server_default="text")
    )
    op.create_check_constraint(
        "ck_document_chunks_extraction_method", "document_chunks", "extraction_method IN ('text','ocr','abstract')"
    )

    op.create_table(
        "research_answers",
        sa.Column("id", UUID, primary_key=True),
        sa.Column("owner_user_id", UUID, sa.ForeignKey("profiles.id", ondelete="CASCADE"), nullable=False),
        sa.Column("project_id", UUID, sa.ForeignKey("research_projects.id", ondelete="SET NULL"), nullable=True),
        sa.Column("kind", sa.String(40), nullable=False),
        sa.Column("query", sa.Text(), nullable=False),
        sa.Column("answer_markdown", sa.Text(), nullable=False),
        sa.Column("evidence_sufficient", sa.Boolean(), nullable=False),
        sa.Column("scope_note", sa.Text(), nullable=False),
        sa.Column("provider_model", sa.String(120), nullable=True),
        sa.Column("fallback_used", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("verifier_model", sa.String(120), nullable=True),
        sa.Column("evidence", JSONB, nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("excluded", JSONB, nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("limitations", JSONB, nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("verification_summary", JSONB, nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("contradictions", JSONB, nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=NOW, nullable=False),
    )
    op.create_index("ix_research_answers_owner_created", "research_answers", ["owner_user_id", "created_at"])
    op.create_index("ix_research_answers_project", "research_answers", ["project_id", "created_at"])

    op.create_table(
        "answer_claims",
        sa.Column("id", UUID, primary_key=True),
        sa.Column("answer_id", UUID, sa.ForeignKey("research_answers.id", ondelete="CASCADE"), nullable=False),
        sa.Column("owner_user_id", UUID, sa.ForeignKey("profiles.id", ondelete="CASCADE"), nullable=False),
        sa.Column("ordinal", sa.Integer(), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("claim_type", sa.String(20), nullable=False),
        sa.Column("citations", JSONB, nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("status", sa.String(24), nullable=False),
        sa.Column("checks", JSONB, nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("method", sa.String(30), nullable=False),
        sa.CheckConstraint(f"status IN ({CLAIM_STATUSES})", name="ck_answer_claims_status"),
    )
    op.create_index("ix_answer_claims_answer", "answer_claims", ["answer_id", "ordinal"])

    op.add_column(
        "reports",
        sa.Column("answer_id", UUID, sa.ForeignKey("research_answers.id", ondelete="SET NULL"), nullable=True),
    )

    policies = {
        "research_answers": (
            "SELECT, INSERT, DELETE",
            {
                "select_own": ("SELECT", OWN, None),
                "insert_own": ("INSERT", None, f"{OWN} AND {OWNS_PROJECT_OR_NULL}"),
                "delete_own": ("DELETE", OWN, None),
            },
        ),
        "answer_claims": (
            "SELECT, INSERT",
            {
                "select_own": ("SELECT", OWN, None),
                "insert_own": ("INSERT", None, f"{OWN} AND {OWNS_ANSWER}"),
            },
        ),
    }
    for table, (grants, table_policies) in policies.items():
        op.execute(f"ALTER TABLE public.{table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"GRANT {grants} ON public.{table} TO authenticated")
        for suffix, (command, using, check) in table_policies.items():
            sql = f'CREATE POLICY "{table}_{suffix}" ON public.{table} FOR {command}'
            if using:
                sql += f" USING ({using})"
            if check:
                sql += f" WITH CHECK ({check})"
            op.execute(sql)


def downgrade() -> None:
    op.drop_column("reports", "answer_id")
    op.drop_table("answer_claims")
    op.drop_table("research_answers")
    op.drop_constraint("ck_document_chunks_extraction_method", "document_chunks")
    op.drop_column("document_chunks", "extraction_method")
    op.execute(f"REVOKE UPDATE ({', '.join(PROGRESS_COLUMNS)}) ON public.documents FROM authenticated")
    for column in reversed(PROGRESS_COLUMNS):
        op.drop_column("documents", column)
    op.drop_constraint("ck_documents_source_type", "documents")
    op.drop_column("documents", "source_type")
