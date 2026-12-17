from sqlalchemy import ForeignKey, Integer, JSON, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class ChatTurn(Base):
    """一轮对话的追踪记录：问题、回答、工具、耗时、token 与最终状态。"""

    __tablename__ = "chat_turns"
    __table_args__ = {"comment": "对话轮次追踪"}

    user_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("users.id"), nullable=False, index=True, comment="用户ID"
    )
    conversation_id: Mapped[str] = mapped_column(
        String(64), nullable=False, index=True, comment="会话ID"
    )
    # 与透传给 MCP 的 X-Chat-Turn-Id 相同，便于把一轮对话与学习计划落库对应起来
    turn_id: Mapped[str] = mapped_column(
        String(32), nullable=False, index=True, comment="轮次ID"
    )
    question: Mapped[str] = mapped_column(Text, nullable=False, comment="用户问题")
    answer: Mapped[str | None] = mapped_column(
        Text, nullable=True, comment="最终回答（失败时为空）"
    )
    tools_called: Mapped[list | None] = mapped_column(
        JSON, nullable=True, comment="本轮调用的工具名（去重，按首次出现顺序）"
    )
    latency_ms: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, comment="整轮耗时（毫秒）"
    )
    prompt_tokens: Mapped[int | None] = mapped_column(
        Integer, nullable=True, comment="提示词 token 数"
    )
    completion_tokens: Mapped[int | None] = mapped_column(
        Integer, nullable=True, comment="生成 token 数"
    )
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default="success", index=True, comment="状态：success / error"
    )
    error_message: Mapped[str | None] = mapped_column(
        String(500), nullable=True, comment="失败原因"
    )
    guard_flags: Mapped[str | None] = mapped_column(
        String(255), nullable=True, comment="安全校验标记（逗号分隔，如未在资料中出现的课程/日期）"
    )
