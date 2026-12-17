"""Create ResearchMind profiles and documents.

Revision ID: 0001_initial
Revises:
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0001_initial"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "profiles",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("display_name", sa.String(length=120), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["id"], ["auth.users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_table(
        "documents",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("owner_user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("filename", sa.String(length=255), nullable=False),
        sa.Column("storage_path", sa.String(length=512), nullable=False),
        sa.Column("file_size_bytes", sa.BigInteger(), nullable=False),
        sa.Column("mime_type", sa.String(length=100), nullable=False),
        sa.Column("uploaded_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("file_size_bytes > 0", name="ck_documents_positive_file_size"),
        sa.CheckConstraint("mime_type = 'application/pdf'", name="ck_documents_pdf_mime_type"),
        sa.ForeignKeyConstraint(["owner_user_id"], ["profiles.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("storage_path"),
    )
    op.create_index("ix_documents_owner_uploaded_at", "documents", ["owner_user_id", "uploaded_at"])

    op.execute("ALTER TABLE public.profiles ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE public.documents ENABLE ROW LEVEL SECURITY")
    op.execute("GRANT SELECT, UPDATE ON public.profiles TO authenticated")
    op.execute("GRANT SELECT, INSERT, DELETE ON public.documents TO authenticated")
    op.execute(
        """INSERT INTO storage.buckets (id, name, public, file_size_limit, allowed_mime_types)
        VALUES (
          'research-documents',
          'research-documents',
          FALSE,
          20971520,
          ARRAY['application/pdf']::text[]
        )
        ON CONFLICT (id) DO UPDATE
        SET public = FALSE,
            file_size_limit = 20971520,
            allowed_mime_types = ARRAY['application/pdf']::text[]"""
    )
    op.execute(
        """CREATE POLICY "profiles_select_own" ON public.profiles
        FOR SELECT USING (id = auth.uid())"""
    )
    op.execute(
        """CREATE POLICY "profiles_update_own" ON public.profiles
        FOR UPDATE USING (id = auth.uid()) WITH CHECK (id = auth.uid())"""
    )
    op.execute(
        """CREATE POLICY "documents_select_own" ON public.documents
        FOR SELECT USING (owner_user_id = auth.uid())"""
    )
    op.execute(
        """CREATE POLICY "documents_insert_own" ON public.documents
        FOR INSERT WITH CHECK (owner_user_id = auth.uid())"""
    )
    op.execute(
        """CREATE POLICY "documents_delete_own" ON public.documents
        FOR DELETE USING (owner_user_id = auth.uid())"""
    )
    op.execute(
        """CREATE FUNCTION public.handle_new_user()
        RETURNS trigger
        LANGUAGE plpgsql
        SECURITY DEFINER
        SET search_path = ''
        AS $$
        BEGIN
          INSERT INTO public.profiles (id, display_name)
          VALUES (
            NEW.id,
            NULLIF(NEW.raw_user_meta_data ->> 'display_name', '')
          );
          RETURN NEW;
        END;
        $$"""
    )
    op.execute(
        """CREATE TRIGGER on_auth_user_created
        AFTER INSERT ON auth.users
        FOR EACH ROW EXECUTE PROCEDURE public.handle_new_user()"""
    )


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS on_auth_user_created ON auth.users")
    op.execute("DROP FUNCTION IF EXISTS public.handle_new_user()")
    op.execute('DROP POLICY IF EXISTS "documents_delete_own" ON public.documents')
    op.execute('DROP POLICY IF EXISTS "documents_insert_own" ON public.documents')
    op.execute('DROP POLICY IF EXISTS "documents_select_own" ON public.documents')
    op.execute('DROP POLICY IF EXISTS "profiles_update_own" ON public.profiles')
    op.execute('DROP POLICY IF EXISTS "profiles_select_own" ON public.profiles')
    op.execute("REVOKE SELECT, UPDATE ON public.profiles FROM authenticated")
    op.execute("REVOKE SELECT, INSERT, DELETE ON public.documents FROM authenticated")
    op.drop_index("ix_documents_owner_uploaded_at", table_name="documents")
    op.drop_table("documents")
    op.drop_table("profiles")
