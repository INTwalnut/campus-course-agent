from sqlalchemy import ForeignKey, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class Message(Base):
    """会话中的一条消息：用户提问或助手回答。"""

    __tablename__ = "messages"
    __table_args__ = (
        # 按会话读取消息并按主键排序，联合索引避免回表排序
        Index("ix_messages_conversation_id_id", "conversation_id", "id"),
        {"comment": "对话消息"},
    )

    conversation_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("conversations.id", ondelete="CASCADE"),
        nullable=False,
        comment="会话ID",
    )
    role: Mapped[str] = mapped_column(
        String(16), nullable=False, comment="角色：user / assistant"
    )
    content: Mapped[str] = mapped_column(Text, nullable=False, comment="消息内容")
    # 与 chat_turns.turn_id 相同，便于把一条消息对应到某一轮追踪记录
    turn_id: Mapped[str | None] = mapped_column(
        String(32), nullable=True, comment="对应的对话轮次ID"
    )
