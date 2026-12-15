from datetime import datetime
from uuid import UUID

from sqlalchemy import and_, func, or_, select, update
from sqlalchemy.orm import Session

from app.db.models import ChatMessage, Conversation, WorkspaceMember


class ChatRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def get_for_user(self, conversation_id: UUID, *, user_id: UUID) -> Conversation | None:
        """Only the user who started it, and only while they belong to its workspace."""
        return self._session.scalar(
            select(Conversation)
            .join(
                WorkspaceMember,
                and_(
                    WorkspaceMember.workspace_id == Conversation.workspace_id,
                    WorkspaceMember.user_id == Conversation.user_id,
                ),
            )
            .where(Conversation.id == conversation_id, Conversation.user_id == user_id)
        )

    def list_page(
        self,
        *,
        workspace_id: UUID,
        user_id: UUID,
        limit: int,
        after: tuple[datetime, UUID] | None = None,
    ) -> list[Conversation]:
        """Newest first, starting after the given (created_at, id) position."""
        query = select(Conversation).where(
            Conversation.workspace_id == workspace_id, Conversation.user_id == user_id
        )
        if after is not None:
            created_at, conversation_id = after
            query = query.where(
                or_(
                    Conversation.created_at < created_at,
                    and_(Conversation.created_at == created_at, Conversation.id > conversation_id),
                )
            )
        return list(
            self._session.scalars(
                query.order_by(Conversation.created_at.desc(), Conversation.id).limit(limit)
            )
        )

    def messages(self, conversation_id: UUID) -> list[ChatMessage]:
        return list(
            self._session.scalars(
                select(ChatMessage)
                .where(ChatMessage.conversation_id == conversation_id)
                .order_by(ChatMessage.created_at, ChatMessage.id)
            )
        )

    def add_conversation(
        self, *, workspace_id: UUID, user_id: UUID, title: str, document_ids: list[UUID] | None
    ) -> Conversation:
        conversation = Conversation(
            workspace_id=workspace_id, user_id=user_id, title=title, document_ids=document_ids
        )
        self._session.add(conversation)
        self._session.flush()
        return conversation

    def add_message(self, message: ChatMessage) -> ChatMessage:
        self._session.add(message)
        self._session.flush()
        self._session.refresh(message)  # created_at and the other defaults of the database
        self._session.execute(
            update(Conversation)
            .where(Conversation.id == message.conversation_id)
            .values(updated_at=func.clock_timestamp())
        )
        return message

    def delete(self, conversation: Conversation) -> None:
        self._session.delete(conversation)
        self._session.flush()
