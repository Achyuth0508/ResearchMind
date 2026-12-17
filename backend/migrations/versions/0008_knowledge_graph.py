"""Knowledge graph (PostgreSQL): academic entities and evidence-linked relationships.

Revision ID: 0008_knowledge_graph
Revises: 0007_evidence_verification

Additive only. Every relation keeps provenance (document, chunk, pages, verbatim quote, method).
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0008_knowledge_graph"
down_revision = "0007_evidence_verification"
branch_labels = None
depends_on = None

UUID = postgresql.UUID(as_uuid=True)
JSONB = postgresql.JSONB()
NOW = sa.func.now()
OWN = "owner_user_id = auth.uid()"
OWNS_DOCUMENT_OR_NULL = (
    "(document_id IS NULL OR EXISTS (SELECT 1 FROM public.documents d "
    "WHERE d.id = document_id AND d.owner_user_id = auth.uid()))"
)
ENTITY_TYPES = (
    "'paper','author','topic','research_question','hypothesis','method','dataset','variable',"
    "'condition','finding','limitation','gap'"
)
KNOWLEDGE_COLUMNS = ("knowledge_status", "knowledge_error")


def upgrade() -> None:
    op.add_column("documents", sa.Column("knowledge_status", sa.String(20), nullable=False, server_default="none"))
    op.add_column("documents", sa.Column("knowledge_error", sa.Text(), nullable=True))
    op.execute(f"GRANT UPDATE ({', '.join(KNOWLEDGE_COLUMNS)}) ON public.documents TO authenticated")

    op.create_table(
        "kg_entities",
        sa.Column("id", UUID, primary_key=True),
        sa.Column("owner_user_id", UUID, sa.ForeignKey("profiles.id", ondelete="CASCADE"), nullable=False),
        sa.Column("document_id", UUID, sa.ForeignKey("documents.id", ondelete="CASCADE"), nullable=True),
        sa.Column("entity_type", sa.String(30), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("normalized_name", sa.Text(), nullable=False),
        sa.Column("attributes", JSONB, nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=NOW, nullable=False),
        sa.CheckConstraint(f"entity_type IN ({ENTITY_TYPES})", name="ck_kg_entities_type"),
    )
    op.create_index("ix_kg_entities_owner_name", "kg_entities", ["owner_user_id", "normalized_name"])
    op.create_index("ix_kg_entities_document", "kg_entities", ["document_id", "entity_type"])

    op.create_table(
        "kg_relations",
        sa.Column("id", UUID, primary_key=True),
        sa.Column("owner_user_id", UUID, sa.ForeignKey("profiles.id", ondelete="CASCADE"), nullable=False),
        sa.Column("document_id", UUID, sa.ForeignKey("documents.id", ondelete="CASCADE"), nullable=True),
        sa.Column("source_entity_id", UUID, sa.ForeignKey("kg_entities.id", ondelete="CASCADE"), nullable=False),
        sa.Column("target_entity_id", UUID, sa.ForeignKey("kg_entities.id", ondelete="CASCADE"), nullable=False),
        sa.Column("relation_type", sa.String(40), nullable=False),
        sa.Column("chunk_id", UUID, sa.ForeignKey("document_chunks.id", ondelete="SET NULL"), nullable=True),
        sa.Column("page_start", sa.Integer(), nullable=True),
        sa.Column("page_end", sa.Integer(), nullable=True),
        sa.Column("evidence_quote", sa.Text(), nullable=True),
        sa.Column("method", sa.String(20), nullable=False),
        sa.Column("attributes", JSONB, nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=NOW, nullable=False),
    )
    op.create_index("ix_kg_relations_source", "kg_relations", ["source_entity_id"])
    op.create_index("ix_kg_relations_target", "kg_relations", ["target_entity_id"])
    op.create_index("ix_kg_relations_owner_type", "kg_relations", ["owner_user_id", "relation_type"])
    op.create_index("ix_kg_relations_document", "kg_relations", ["document_id"])

    for table in ("kg_entities", "kg_relations"):
        op.execute(f"ALTER TABLE public.{table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"GRANT SELECT, INSERT, DELETE ON public.{table} TO authenticated")
        op.execute(f'CREATE POLICY "{table}_select_own" ON public.{table} FOR SELECT USING ({OWN})')
        op.execute(
            f'CREATE POLICY "{table}_insert_own" ON public.{table} FOR INSERT '
            f"WITH CHECK ({OWN} AND {OWNS_DOCUMENT_OR_NULL})"
        )
        op.execute(f'CREATE POLICY "{table}_delete_own" ON public.{table} FOR DELETE USING ({OWN})')


def downgrade() -> None:
    op.drop_table("kg_relations")
    op.drop_table("kg_entities")
    op.execute(f"REVOKE UPDATE ({', '.join(KNOWLEDGE_COLUMNS)}) ON public.documents FROM authenticated")
    for column in reversed(KNOWLEDGE_COLUMNS):
        op.drop_column("documents", column)
