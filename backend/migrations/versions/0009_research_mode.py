"""Research Mode: provenance of papers imported from external scholarly catalogues.

Revision ID: 0009_research_mode
Revises: 0008_knowledge_graph

Additive only. Imported papers are ordinary documents (a stored PDF: the open-access full text,
or a generated abstract-only record) so every existing ownership, RLS and Storage rule applies.
"""
import sqlalchemy as sa
from alembic import op

revision = "0009_research_mode"
down_revision = "0008_knowledge_graph"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("documents", sa.Column("external_source", sa.String(30), nullable=True))
    op.add_column("documents", sa.Column("external_id", sa.String(255), nullable=True))
    op.add_column("documents", sa.Column("external_url", sa.Text(), nullable=True))
    op.add_column("documents", sa.Column("full_text_url", sa.Text(), nullable=True))
    op.create_check_constraint(
        "ck_documents_external_source", "documents",
        "external_source IS NULL OR external_source IN ('openalex', 'semantic_scholar')",
    )
    op.create_index(
        "uq_documents_owner_external_id", "documents", ["owner_user_id", "external_id"],
        unique=True, postgresql_where=sa.text("external_id IS NOT NULL"),
    )
    op.create_index(
        "ix_documents_owner_doi", "documents", ["owner_user_id", sa.text("lower(doi)")],
        postgresql_where=sa.text("doi IS NOT NULL"),
    )


def downgrade() -> None:
    op.drop_index("ix_documents_owner_doi", table_name="documents")
    op.drop_index("uq_documents_owner_external_id", table_name="documents")
    op.drop_constraint("ck_documents_external_source", "documents", type_="check")
    for column in ("full_text_url", "external_url", "external_id", "external_source"):
        op.drop_column("documents", column)
