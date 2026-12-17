"""P1-2：会话与消息表

Revision ID: d1beeb0986a8
Revises: 1df63f439dd5
Create Date: 2026-12-17 16:50:55.657708

说明：conversations 保存会话标题、更早轮次的摘要与最近活跃时间；
messages 保存会话内的逐条消息（用户提问与助手回答），历史消息改由服务端读取。
在线执行时带存在性判断，对已由 create_all 建好新结构的库可以安全执行。
"""
from typing import Sequence, Union

from alembic import context, op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "d1beeb0986a8"
down_revision: Union[str, Sequence[str], None] = "1df63f439dd5"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _create_conversations_table() -> None:
    op.create_table(
        "conversations",
        sa.Column(
            "id",
            sa.Integer(),
            autoincrement=True,
            nullable=False,
            comment="主键ID",
        ),
        sa.Column("user_id", sa.Integer(), nullable=False, comment="用户ID"),
        sa.Column(
            "title",
            sa.String(length=64),
            nullable=False,
            comment="会话标题（取首条问题截断）",
        ),
        sa.Column("summary", sa.Text(), nullable=True, comment="更早轮次的摘要"),
        sa.Column(
            "summarized_message_id",
            sa.Integer(),
            nullable=False,
            comment="摘要已覆盖到的消息ID（含）",
        ),
        sa.Column(
            "last_active_time", sa.DateTime(), nullable=False, comment="最近活跃时间"
        ),
        sa.Column("create_time", sa.DateTime(), nullable=False, comment="创建时间"),
        sa.Column("update_time", sa.DateTime(), nullable=False, comment="更新时间"),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
        comment="对话会话",
    )
    op.create_index(
        "ix_conversations_user_active",
        "conversations",
        ["user_id", "last_active_time"],
        unique=False,
    )


def _create_messages_table() -> None:
    op.create_table(
        "messages",
        sa.Column(
            "id",
            sa.Integer(),
            autoincrement=True,
            nullable=False,
            comment="主键ID",
        ),
        sa.Column("conversation_id", sa.Integer(), nullable=False, comment="会话ID"),
        sa.Column(
            "role", sa.String(length=16), nullable=False, comment="角色：user / assistant"
        ),
        sa.Column("content", sa.Text(), nullable=False, comment="消息内容"),
        sa.Column(
            "turn_id", sa.String(length=32), nullable=True, comment="对应的对话轮次ID"
        ),
        sa.Column("create_time", sa.DateTime(), nullable=False, comment="创建时间"),
        sa.Column("update_time", sa.DateTime(), nullable=False, comment="更新时间"),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(
            ["conversation_id"], ["conversations.id"], ondelete="CASCADE"
        ),
        comment="对话消息",
    )
    op.create_index(
        "ix_messages_conversation_id_id",
        "messages",
        ["conversation_id", "id"],
        unique=False,
    )


def upgrade() -> None:
    """Upgrade schema."""
    if context.is_offline_mode():
        _create_conversations_table()
        _create_messages_table()
        return

    inspector = sa.inspect(op.get_bind())
    if not inspector.has_table("conversations"):
        _create_conversations_table()
    if not inspector.has_table("messages"):
        _create_messages_table()


def downgrade() -> None:
    """Downgrade schema."""
    if context.is_offline_mode():
        op.drop_table("messages")
        op.drop_table("conversations")
        return

    inspector = sa.inspect(op.get_bind())
    if inspector.has_table("messages"):
        op.drop_table("messages")
    if inspector.has_table("conversations"):
        op.drop_table("conversations")
