import uuid
from datetime import datetime

from sqlalchemy import Column, DateTime, ForeignKey, String, Table, Uuid, func
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


# Reference-only stub of Supabase's auth.users so the ORM can resolve the profiles FK.
# Supabase owns this table; migrations never create or alter it (see migrations/env.py).
auth_users = Table("users", Base.metadata, Column("id", Uuid(as_uuid=True), primary_key=True), schema="auth")


class Profile(Base):
    __tablename__ = "profiles"

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("auth.users.id", ondelete="CASCADE"),
        primary_key=True,
    )
    display_name: Mapped[str | None] = mapped_column(String(120), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
