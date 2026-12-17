from datetime import date

from sqlalchemy import Boolean, Date, ForeignKey, Index, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class PlanTask(Base):
    """学习计划下的结构化任务项：可勾选完成，并支持按周统计完成率。"""

    __tablename__ = "plan_tasks"
    __table_args__ = (
        # 本周完成率按「用户 + 日期范围」查询，联合索引避免回表关联 study_plans
        Index("ix_plan_tasks_user_date", "user_id", "task_date"),
        {"comment": "学习计划任务项"},
    )

    plan_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("study_plans.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
        comment="所属学习计划ID",
    )
    # 冗余用户ID：任务归属与计划一致，统计时可以直接走 (user_id, task_date) 索引
    user_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("users.id"), nullable=False, comment="用户ID"
    )
    task_date: Mapped[date] = mapped_column(Date, nullable=False, comment="任务日期")
    course_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("course.id", ondelete="SET NULL"),
        nullable=True,
        comment="关联课程ID（可为空）",
    )
    title: Mapped[str] = mapped_column(String(255), nullable=False, comment="任务内容")
    duration_min: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, comment="预计时长（分钟）"
    )
    done: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, comment="是否完成"
    )
