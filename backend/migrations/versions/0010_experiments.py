"""Experiments and experiment results, linked to verified answers for provenance.

Revision ID: 0010_experiments
Revises: 0009_research_mode

Additive: two new owner-scoped tables with RLS. An experiment belongs to one of the owner's
projects; its plan comes from a persisted, claim-verified answer (answer_id). Results are
researcher-entered records attached to the owner's own experiments.
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PGUUID

revision = "0010_experiments"
down_revision = "0009_research_mode"
branch_labels = None
depends_on = None

UUID = PGUUID(as_uuid=True)
NOW = sa.text("now()")
OWN = "owner_user_id = auth.uid()"
OWNS_PROJECT = (
    "EXISTS (SELECT 1 FROM public.research_projects p WHERE p.id = project_id AND p.owner_user_id = auth.uid())"
)
OWNS_ANSWER_OR_NULL = (
    "(answer_id IS NULL OR EXISTS (SELECT 1 FROM public.research_answers a "
    "WHERE a.id = answer_id AND a.owner_user_id = auth.uid()))"
)
OWNS_EXPERIMENT = (
    "EXISTS (SELECT 1 FROM public.experiments e WHERE e.id = experiment_id AND e.owner_user_id = auth.uid())"
)
STATUSES = "'planned', 'running', 'completed', 'abandoned'"


def upgrade() -> None:
    op.create_table(
        "experiments",
        sa.Column("id", UUID, primary_key=True),
        sa.Column("owner_user_id", UUID, sa.ForeignKey("profiles.id", ondelete="CASCADE"), nullable=False),
        sa.Column("project_id", UUID, sa.ForeignKey("research_projects.id", ondelete="CASCADE"), nullable=False),
        sa.Column("answer_id", UUID, sa.ForeignKey("research_answers.id", ondelete="SET NULL"), nullable=True),
        sa.Column("title", sa.String(300), nullable=False),
        sa.Column("hypothesis", sa.Text(), nullable=True),
        sa.Column("plan_markdown", sa.Text(), nullable=False),
        sa.Column("motivating_evidence", JSONB, nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("status", sa.String(20), nullable=False, server_default="planned"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=NOW, nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=NOW, nullable=False),
        sa.CheckConstraint(f"status IN ({STATUSES})", name="ck_experiments_status"),
        sa.CheckConstraint("char_length(btrim(title)) > 0", name="ck_experiments_title_not_blank"),
    )
    op.create_index("ix_experiments_project", "experiments", ["project_id", "created_at"])
    op.create_table(
        "experiment_results",
        sa.Column("id", UUID, primary_key=True),
        sa.Column("owner_user_id", UUID, sa.ForeignKey("profiles.id", ondelete="CASCADE"), nullable=False),
        sa.Column("experiment_id", UUID, sa.ForeignKey("experiments.id", ondelete="CASCADE"), nullable=False),
        sa.Column("condition", sa.Text(), nullable=True),
        sa.Column("measurements", JSONB, nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("observation", sa.Text(), nullable=True),
        sa.Column("result", sa.Text(), nullable=False),
        sa.Column("interpretation", sa.Text(), nullable=True),
        sa.Column("limitations", sa.Text(), nullable=True),
        sa.Column("supporting_evidence", JSONB, nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("recorded_at", sa.DateTime(timezone=True), server_default=NOW, nullable=False),
        sa.CheckConstraint("char_length(btrim(result)) > 0", name="ck_experiment_results_result_not_blank"),
    )
    op.create_index("ix_experiment_results_experiment", "experiment_results", ["experiment_id", "recorded_at"])

    policies = {
        "experiments": {
            "select_own": ("SELECT", OWN, None),
            "insert_own": ("INSERT", None, f"{OWN} AND {OWNS_PROJECT} AND {OWNS_ANSWER_OR_NULL}"),
            "update_own": ("UPDATE", OWN, f"{OWN} AND {OWNS_PROJECT} AND {OWNS_ANSWER_OR_NULL}"),
            "delete_own": ("DELETE", OWN, None),
        },
        "experiment_results": {
            "select_own": ("SELECT", OWN, None),
            "insert_own": ("INSERT", None, f"{OWN} AND {OWNS_EXPERIMENT}"),
            "update_own": ("UPDATE", OWN, f"{OWN} AND {OWNS_EXPERIMENT}"),
            "delete_own": ("DELETE", OWN, None),
        },
    }
    updatable = {
        "experiments": "title, hypothesis, plan_markdown, status, updated_at",
        "experiment_results": "condition, measurements, observation, result, interpretation, limitations, supporting_evidence",
    }
    for table, table_policies in policies.items():
        op.execute(f"ALTER TABLE public.{table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"GRANT SELECT, INSERT, DELETE ON public.{table} TO authenticated")
        op.execute(f"GRANT UPDATE ({updatable[table]}) ON public.{table} TO authenticated")
        for suffix, (command, using, check) in table_policies.items():
            sql = f'CREATE POLICY "{table}_{suffix}" ON public.{table} FOR {command}'
            if using:
                sql += f" USING ({using})"
            if check:
                sql += f" WITH CHECK ({check})"
            op.execute(sql)


def downgrade() -> None:
    op.drop_table("experiment_results")
    op.drop_table("experiments")
