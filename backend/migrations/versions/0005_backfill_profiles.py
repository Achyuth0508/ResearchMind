"""Backfill profiles for auth users created before the signup trigger existed.

Revision ID: 0005_backfill_profiles
Revises: 0004_restrict_document_writes

Additive and idempotent: inserts only missing rows; downgrade is a no-op (rows are user data).
"""
from alembic import op

revision = "0005_backfill_profiles"
down_revision = "0004_restrict_document_writes"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """INSERT INTO public.profiles (id, display_name)
        SELECT u.id, NULLIF(u.raw_user_meta_data ->> 'display_name', '')
        FROM auth.users u
        LEFT JOIN public.profiles p ON p.id = u.id
        WHERE p.id IS NULL
        ON CONFLICT (id) DO NOTHING"""
    )


def downgrade() -> None:
    pass
