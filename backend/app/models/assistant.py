from datetime import datetime
from typing import Any

from sqlalchemy import JSON, Boolean, DateTime, ForeignKey, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, CreatedAtMixin, IdMixin, utcnow


class AssistantConversation(IdMixin, CreatedAtMixin, Base):
    """One Ask KATHAN chat: one user's, in one case. Only that user sees it; the audit log keeps every question regardless."""

    __tablename__ = "assistant_conversations"

    case_id: Mapped[str] = mapped_column(ForeignKey("cases.id", ondelete="CASCADE"), index=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    title: Mapped[str] = mapped_column(String(120))  # the first question, shortened
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class AssistantMessage(IdMixin, CreatedAtMixin, Base):
    """A question (role user) or an answer (role assistant) with the sources it cites."""

    __tablename__ = "assistant_messages"

    conversation_id: Mapped[str] = mapped_column(ForeignKey("assistant_conversations.id", ondelete="CASCADE"), index=True)
    role: Mapped[str] = mapped_column(String(12))  # user | assistant
    content: Mapped[str] = mapped_column(Text)
    sources: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)
    method: Mapped[str | None] = mapped_column(String(80))
    lookups: Mapped[list[str]] = mapped_column(JSON, default=list)
    warnings: Mapped[list[str]] = mapped_column(JSON, default=list)
    sent_to_ai: Mapped[bool] = mapped_column(Boolean, default=False)
