"""Processing reliability: embedding errors, OCR tracking, job start time; new report kinds.

Revision ID: 0006_processing_reliability
Revises: 0005_backfill_profiles

Additive: new nullable columns; the reports.kind check is replaced by a superset of the old one.
"""
from alembic import op
import sqlalchemy as sa

revision = "0006_processing_reliability"
down_revision = "0005_backfill_profiles"
branch_labels = None
depends_on = None

NEW_COLUMNS = ("embedding_error", "ocr_page_count", "processing_started_at")
OLD_KINDS = "'literature_review','comparison','gap_analysis','questions_hypotheses','experiment_plan','summary'"
NEW_KINDS = OLD_KINDS + ",'research_questions','hypotheses'"


def upgrade() -> None:
    op.add_column("documents", sa.Column("embedding_error", sa.Text(), nullable=True))
    op.add_column("documents", sa.Column("ocr_page_count", sa.Integer(), nullable=True))
    op.add_column("documents", sa.Column("processing_started_at", sa.DateTime(timezone=True), nullable=True))
    op.execute(f"GRANT UPDATE ({', '.join(NEW_COLUMNS)}) ON public.documents TO authenticated")
    op.drop_constraint("ck_reports_kind", "reports")
    op.create_check_constraint("ck_reports_kind", "reports", f"kind IN ({NEW_KINDS})")


def downgrade() -> None:
    op.drop_constraint("ck_reports_kind", "reports")
    op.create_check_constraint("ck_reports_kind", "reports", f"kind IN ({OLD_KINDS})")
    op.execute(f"REVOKE UPDATE ({', '.join(NEW_COLUMNS)}) ON public.documents FROM authenticated")
    for column in reversed(NEW_COLUMNS):
        op.drop_column("documents", column)
