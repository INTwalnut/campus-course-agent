from sqlalchemy import ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class PlanProposal(Base):
    """Agent 生成的学习计划提案（待用户确认）。

    模型只有提案权：工具调用只写这张表，用户点击「确认保存」后
    才由后端接口写入 study_plans；同一轮对话最多一条提案。
    """

    __tablename__ = "plan_proposals"
    __table_args__ = (
        UniqueConstraint("user_id", "turn_id", name="uq_plan_proposals_user_turn"),
        {"comment": "待确认的学习计划提案"},
    )

    user_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("users.id"), nullable=False, comment="用户ID"
    )
    # 与透传给 MCP 的 X-Chat-Turn-Id 相同，用于同轮去重与回查对话
    turn_id: Mapped[str] = mapped_column(
        String(32), nullable=False, comment="生成该提案的对话轮次ID"
    )
    content: Mapped[str] = mapped_column(Text, nullable=False, comment="计划正文")
    status: Mapped[str] = mapped_column(
        String(16),
        nullable=False,
        default="pending",
        comment="状态：pending / confirmed / cancelled",
    )
    plan_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("study_plans.id", ondelete="SET NULL"),
        nullable=True,
        comment="确认后生成的学习计划ID",
    )
