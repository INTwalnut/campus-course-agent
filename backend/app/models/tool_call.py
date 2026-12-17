from sqlalchemy import Boolean, ForeignKey, Integer, JSON, String
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class ToolCall(Base):
    """一轮对话里的单次工具调用：参数、是否成功、耗时与失败原因。"""

    __tablename__ = "tool_calls"
    __table_args__ = {"comment": "工具调用追踪"}

    chat_turn_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("chat_turns.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
        comment="所属对话轮次ID",
    )
    seq: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, comment="本轮内的调用序号（从 0 开始）"
    )
    tool_name: Mapped[str] = mapped_column(
        String(64), nullable=False, comment="工具名称"
    )
    args: Mapped[dict | None] = mapped_column(
        JSON, nullable=True, comment="调用参数"
    )
    ok: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, comment="工具是否返回成功"
    )
    latency_ms: Mapped[int | None] = mapped_column(
        Integer, nullable=True, comment="工具调用耗时（毫秒，非流式为空）"
    )
    error_message: Mapped[str | None] = mapped_column(
        String(500), nullable=True, comment="工具失败信息"
    )
