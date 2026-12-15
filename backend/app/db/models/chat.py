from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, String, Text, Uuid, func
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.models.base import Base, UuidPk

# Times use clock_timestamp(), not now(): now() is the start of the transaction, so rows
# written in one transaction would get the same time and their order would be lost.


class Conversation(Base):
    """Questions of one user in one workspace. Only that user sees it."""

    __tablename__ = "conversations"

    id: Mapped[UuidPk]
    workspace_id: Mapped[UUID] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"))
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    title: Mapped[str] = mapped_column(String(200))
    # The documents to search, fixed when the conversation starts. None: the whole workspace.
    document_ids: Mapped[list[UUID] | None] = mapped_column(ARRAY(Uuid))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.clock_timestamp()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.clock_timestamp()
    )


# Serves "newest conversations of this user in this workspace", with keyset pagination.
Index(
    "ix_conversations_listing",
    Conversation.workspace_id,
    Conversation.user_id,
    Conversation.created_at.desc(),
    Conversation.id,
)


class ChatMessage(Base):
    """A question, or the answer to it. An answer keeps what it was made from."""

    __tablename__ = "messages"
    __table_args__ = (
        CheckConstraint("role IN ('user', 'assistant')", name="role"),
        CheckConstraint("status IN ('complete', 'failed', 'stopped')", name="status"),
    )

    id: Mapped[UuidPk]
    conversation_id: Mapped[UUID] = mapped_column(
        ForeignKey("conversations.id", ondelete="CASCADE")
    )
    role: Mapped[str] = mapped_column(String(20))
    # failed: the model could not answer. stopped: the user left before the answer was done.
    status: Mapped[str] = mapped_column(String(20), server_default="complete")
    content: Mapped[str] = mapped_column(Text)
    # Answers only. False: the model said that the sources do not answer the question.
    found: Mapped[bool | None]
    citations: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, server_default="[]")
    # What the search gave the model (the retrieval trace), without the chunk texts.
    sources: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, server_default="[]")
    # Tokens, times and why the model stopped. None if the model was not asked.
    usage: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    model_id: Mapped[str | None] = mapped_column(String(40))
    prompt_version: Mapped[str | None] = mapped_column(String(40))
    prompt_sha256: Mapped[str | None] = mapped_column(String(64))
    error_code: Mapped[str | None] = mapped_column(String(40))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.clock_timestamp()
    )


Index("ix_messages_conversation", ChatMessage.conversation_id, ChatMessage.created_at)
