from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class Conversation(Base):
    """一次会话：保存标题、更早轮次的摘要与最近活跃时间，消息见 messages 表。"""

    __tablename__ = "conversations"
    __table_args__ = (
        # 会话列表按「当前用户 + 最近活跃时间倒序」查询，联合索引同时覆盖过滤与排序
        Index("ix_conversations_user_active", "user_id", "last_active_time"),
        {"comment": "对话会话"},
    )

    user_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("users.id"), nullable=False, comment="用户ID"
    )
    title: Mapped[str] = mapped_column(
        String(64), nullable=False, default="新会话", comment="会话标题（取首条问题截断）"
    )
    # 超出最近窗口的旧消息压缩成摘要存在这里，摘要覆盖到 summarized_message_id 为止
    summary: Mapped[str | None] = mapped_column(
        Text, nullable=True, comment="更早轮次的摘要"
    )
    summarized_message_id: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, comment="摘要已覆盖到的消息ID（含）"
    )
    last_active_time: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=datetime.now, comment="最近活跃时间"
    )
