"""P1-1：对话轮次与工具调用追踪表

Revision ID: 1df63f439dd5
Revises: 454864a82969
Create Date: 2026-12-17 15:59:51.109000

说明：chat_turns 记录每轮问答的问题、回答、工具名、耗时、token 与状态；
tool_calls 记录本轮每次工具调用的参数、是否成功与耗时，供评测与排查使用。
在线执行时带存在性判断，对已由 create_all 建好新结构的库可以安全执行。
"""
from typing import Sequence, Union

from alembic import context, op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "1df63f439dd5"
down_revision: Union[str, Sequence[str], None] = "454864a82969"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _create_chat_turns_table() -> None:
    op.create_table(
        "chat_turns",
        sa.Column(
            "id",
            sa.Integer(),
            autoincrement=True,
            nullable=False,
            comment="主键ID",
        ),
        sa.Column("user_id", sa.Integer(), nullable=False, comment="用户ID"),
        sa.Column(
            "conversation_id", sa.String(length=64), nullable=False, comment="会话ID"
        ),
        sa.Column("turn_id", sa.String(length=32), nullable=False, comment="轮次ID"),
        sa.Column("question", sa.Text(), nullable=False, comment="用户问题"),
        sa.Column(
            "answer", sa.Text(), nullable=True, comment="最终回答（失败时为空）"
        ),
        sa.Column(
            "tools_called",
            sa.JSON(),
            nullable=True,
            comment="本轮调用的工具名（去重，按首次出现顺序）",
        ),
        sa.Column(
            "latency_ms", sa.Integer(), nullable=False, comment="整轮耗时（毫秒）"
        ),
        sa.Column(
            "prompt_tokens", sa.Integer(), nullable=True, comment="提示词 token 数"
        ),
        sa.Column(
            "completion_tokens", sa.Integer(), nullable=True, comment="生成 token 数"
        ),
        sa.Column(
            "status",
            sa.String(length=20),
            nullable=False,
            comment="状态：success / error",
        ),
        sa.Column(
            "error_message", sa.String(length=500), nullable=True, comment="失败原因"
        ),
        sa.Column("create_time", sa.DateTime(), nullable=False, comment="创建时间"),
        sa.Column("update_time", sa.DateTime(), nullable=False, comment="更新时间"),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
        comment="对话轮次追踪",
    )
    op.create_index("ix_chat_turns_user_id", "chat_turns", ["user_id"], unique=False)
    op.create_index(
        "ix_chat_turns_conversation_id",
        "chat_turns",
        ["conversation_id"],
        unique=False,
    )
    op.create_index("ix_chat_turns_turn_id", "chat_turns", ["turn_id"], unique=False)
    op.create_index("ix_chat_turns_status", "chat_turns", ["status"], unique=False)


def _create_tool_calls_table() -> None:
    op.create_table(
        "tool_calls",
        sa.Column(
            "id",
            sa.Integer(),
            autoincrement=True,
            nullable=False,
            comment="主键ID",
        ),
        sa.Column(
            "chat_turn_id", sa.Integer(), nullable=False, comment="所属对话轮次ID"
        ),
        sa.Column(
            "seq", sa.Integer(), nullable=False, comment="本轮内的调用序号（从 0 开始）"
        ),
        sa.Column(
            "tool_name", sa.String(length=64), nullable=False, comment="工具名称"
        ),
        sa.Column("args", sa.JSON(), nullable=True, comment="调用参数"),
        sa.Column("ok", sa.Boolean(), nullable=False, comment="工具是否返回成功"),
        sa.Column(
            "latency_ms",
            sa.Integer(),
            nullable=True,
            comment="工具调用耗时（毫秒，非流式为空）",
        ),
        sa.Column(
            "error_message", sa.String(length=500), nullable=True, comment="工具失败信息"
        ),
        sa.Column("create_time", sa.DateTime(), nullable=False, comment="创建时间"),
        sa.Column("update_time", sa.DateTime(), nullable=False, comment="更新时间"),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(
            ["chat_turn_id"], ["chat_turns.id"], ondelete="CASCADE"
        ),
        comment="工具调用追踪",
    )
    op.create_index(
        "ix_tool_calls_chat_turn_id", "tool_calls", ["chat_turn_id"], unique=False
    )


def upgrade() -> None:
    """Upgrade schema."""
    if context.is_offline_mode():
        _create_chat_turns_table()
        _create_tool_calls_table()
        return

    inspector = sa.inspect(op.get_bind())
    if not inspector.has_table("chat_turns"):
        _create_chat_turns_table()
    if not inspector.has_table("tool_calls"):
        _create_tool_calls_table()


def downgrade() -> None:
    """Downgrade schema."""
    if context.is_offline_mode():
        op.drop_table("tool_calls")
        op.drop_table("chat_turns")
        return

    inspector = sa.inspect(op.get_bind())
    if inspector.has_table("tool_calls"):
        op.drop_table("tool_calls")
    if inspector.has_table("chat_turns"):
        op.drop_table("chat_turns")
