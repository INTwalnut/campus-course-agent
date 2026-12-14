from sqlalchemy import ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class StudyPlan(Base):
    __tablename__ = "study_plans"
    __table_args__ = {"comment": "学习计划"}

    user_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("users.id"), nullable=False, comment="用户ID"
    )
    content: Mapped[str] = mapped_column(Text, nullable=False, comment="计划内容")
    # 只有 Agent 工具保存时写入：同一轮对话最多落一条，
    # 页面上手工保存的计划这一列为空，不受限制
    turn_id: Mapped[str | None] = mapped_column(
        String(32), nullable=True, index=True, comment="Agent 轮次ID（手工保存为空）"
    )
