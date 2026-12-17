"""P1-3：待确认学习计划提案与安全校验标记

Revision ID: b7c4e9a1f2d3
Revises: d1beeb0986a8
Create Date: 2026-12-17 17:30:00.000000

说明：
- plan_proposals 保存 Agent 生成的学习计划提案（待用户确认），模型只有提案权，
  用户确认后由后端接口写入 study_plans；同一用户同一轮次最多一条提案；
- chat_turns.guard_flags 记录输出事实校验命中的课程名/日期，便于事后统计。
在线执行时带存在性判断，对已由 create_all 建好新结构的库可以安全执行。
"""
from typing import Sequence, Union

from alembic import context, op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "b7c4e9a1f2d3"
down_revision: Union[str, Sequence[str], None] = "d1beeb0986a8"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _create_plan_proposals_table() -> None:
    op.create_table(
        "plan_proposals",
        sa.Column(
            "id",
            sa.Integer(),
            autoincrement=True,
            nullable=False,
            comment="主键ID",
        ),
        sa.Column("user_id", sa.Integer(), nullable=False, comment="用户ID"),
        sa.Column(
            "turn_id",
            sa.String(length=32),
            nullable=False,
            comment="生成该提案的对话轮次ID",
        ),
        sa.Column("content", sa.Text(), nullable=False, comment="计划正文"),
        sa.Column(
            "status",
            sa.String(length=16),
            nullable=False,
            comment="状态：pending / confirmed / cancelled",
        ),
        sa.Column(
            "plan_id",
            sa.Integer(),
            nullable=True,
            comment="确认后生成的学习计划ID",
        ),
        sa.Column("create_time", sa.DateTime(), nullable=False, comment="创建时间"),
        sa.Column("update_time", sa.DateTime(), nullable=False, comment="更新时间"),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
        sa.ForeignKeyConstraint(
            ["plan_id"], ["study_plans.id"], ondelete="SET NULL"
        ),
        sa.UniqueConstraint(
            "user_id", "turn_id", name="uq_plan_proposals_user_turn"
        ),
        comment="待确认的学习计划提案",
    )


def upgrade() -> None:
    """Upgrade schema."""
    if context.is_offline_mode():
        _create_plan_proposals_table()
        op.add_column(
            "chat_turns",
            sa.Column(
                "guard_flags",
                sa.String(length=255),
                nullable=True,
                comment="安全校验标记（逗号分隔，如未在资料中出现的课程/日期）",
            ),
        )
        return

    inspector = sa.inspect(op.get_bind())
    if not inspector.has_table("plan_proposals"):
        _create_plan_proposals_table()
    columns = {column["name"] for column in inspector.get_columns("chat_turns")}
    if "guard_flags" not in columns:
        op.add_column(
            "chat_turns",
            sa.Column(
                "guard_flags",
                sa.String(length=255),
                nullable=True,
                comment="安全校验标记（逗号分隔，如未在资料中出现的课程/日期）",
            ),
        )


def downgrade() -> None:
    """Downgrade schema."""
    if context.is_offline_mode():
        op.drop_column("chat_turns", "guard_flags")
        op.drop_table("plan_proposals")
        return

    inspector = sa.inspect(op.get_bind())
    columns = {column["name"] for column in inspector.get_columns("chat_turns")}
    if "guard_flags" in columns:
        op.drop_column("chat_turns", "guard_flags")
    if inspector.has_table("plan_proposals"):
        op.drop_table("plan_proposals")
