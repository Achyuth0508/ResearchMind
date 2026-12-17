"""Research projects, project-document links, notes and tags.

Revision ID: 0002_research_management
Revises: 0001_initial
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0002_research_management"
down_revision = "0001_initial"
branch_labels = None
depends_on = None

UUID = postgresql.UUID(as_uuid=True)
NOW = sa.func.now()

OWNS_PROJECT = "EXISTS (SELECT 1 FROM public.research_projects p WHERE p.id = project_id AND p.owner_user_id = auth.uid())"
OWNS_DOCUMENT = "EXISTS (SELECT 1 FROM public.documents d WHERE d.id = document_id AND d.owner_user_id = auth.uid())"
OWNS_TAG = "EXISTS (SELECT 1 FROM public.tags t WHERE t.id = tag_id AND t.owner_user_id = auth.uid())"
OWN = "owner_user_id = auth.uid()"

# table -> (grants, {policy_suffix: (command, using, with_check)})
POLICIES: dict[str, tuple[str, dict[str, tuple[str, str | None, str | None]]]] = {
    "research_projects": (
        "SELECT, INSERT, UPDATE, DELETE",
        {
            "select_own": ("SELECT", OWN, None),
            "insert_own": ("INSERT", None, OWN),
            "update_own": ("UPDATE", OWN, OWN),
            "delete_own": ("DELETE", OWN, None),
        },
    ),
    "project_documents": (
        "SELECT, INSERT, DELETE",
        {
            "select_own": ("SELECT", OWN, None),
            "insert_own": ("INSERT", None, f"{OWN} AND {OWNS_PROJECT} AND {OWNS_DOCUMENT}"),
            "delete_own": ("DELETE", OWN, None),
        },
    ),
    "notes": (
        "SELECT, INSERT, UPDATE, DELETE",
        {
            "select_own": ("SELECT", OWN, None),
            "insert_own": (
                "INSERT",
                None,
                f"{OWN} AND (project_id IS NULL OR {OWNS_PROJECT}) AND (document_id IS NULL OR {OWNS_DOCUMENT})",
            ),
            "update_own": (
                "UPDATE",
                OWN,
                f"{OWN} AND (project_id IS NULL OR {OWNS_PROJECT}) AND (document_id IS NULL OR {OWNS_DOCUMENT})",
            ),
            "delete_own": ("DELETE", OWN, None),
        },
    ),
    "tags": (
        "SELECT, INSERT, DELETE",
        {
            "select_own": ("SELECT", OWN, None),
            "insert_own": ("INSERT", None, OWN),
            "delete_own": ("DELETE", OWN, None),
        },
    ),
    "document_tags": (
        "SELECT, INSERT, DELETE",
        {
            "select_own": ("SELECT", OWN, None),
            "insert_own": ("INSERT", None, f"{OWN} AND {OWNS_DOCUMENT} AND {OWNS_TAG}"),
            "delete_own": ("DELETE", OWN, None),
        },
    ),
}


def _owner() -> sa.Column:
    return sa.Column("owner_user_id", UUID, sa.ForeignKey("profiles.id", ondelete="CASCADE"), nullable=False)


def upgrade() -> None:
    op.create_table(
        "research_projects",
        sa.Column("id", UUID, primary_key=True),
        _owner(),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=NOW, nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=NOW, nullable=False),
        sa.CheckConstraint("char_length(btrim(name)) > 0", name="ck_research_projects_name_not_blank"),
    )
    op.create_index("ix_research_projects_owner_updated_at", "research_projects", ["owner_user_id", "updated_at"])

    op.create_table(
        "project_documents",
        sa.Column("project_id", UUID, sa.ForeignKey("research_projects.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("document_id", UUID, sa.ForeignKey("documents.id", ondelete="CASCADE"), primary_key=True),
        _owner(),
        sa.Column("added_at", sa.DateTime(timezone=True), server_default=NOW, nullable=False),
    )
    op.create_index("ix_project_documents_document_id", "project_documents", ["document_id"])

    op.create_table(
        "notes",
        sa.Column("id", UUID, primary_key=True),
        _owner(),
        sa.Column("project_id", UUID, sa.ForeignKey("research_projects.id", ondelete="CASCADE"), nullable=True),
        sa.Column("document_id", UUID, sa.ForeignKey("documents.id", ondelete="CASCADE"), nullable=True),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=NOW, nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=NOW, nullable=False),
        sa.CheckConstraint("char_length(btrim(content)) > 0", name="ck_notes_content_not_blank"),
    )
    op.create_index("ix_notes_owner_updated_at", "notes", ["owner_user_id", "updated_at"])
    op.create_index("ix_notes_project_id", "notes", ["project_id"])
    op.create_index("ix_notes_document_id", "notes", ["document_id"])

    op.create_table(
        "tags",
        sa.Column("id", UUID, primary_key=True),
        _owner(),
        sa.Column("name", sa.String(50), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=NOW, nullable=False),
        sa.UniqueConstraint("owner_user_id", "name", name="uq_tags_owner_name"),
        sa.CheckConstraint("char_length(btrim(name)) > 0", name="ck_tags_name_not_blank"),
    )

    op.create_table(
        "document_tags",
        sa.Column("document_id", UUID, sa.ForeignKey("documents.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("tag_id", UUID, sa.ForeignKey("tags.id", ondelete="CASCADE"), primary_key=True),
        _owner(),
    )
    op.create_index("ix_document_tags_tag_id", "document_tags", ["tag_id"])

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
    op.drop_table("document_tags")
    op.drop_table("tags")
    op.drop_table("notes")
    op.drop_table("project_documents")
    op.drop_table("research_projects")
