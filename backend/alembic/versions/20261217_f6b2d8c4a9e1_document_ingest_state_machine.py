"""P1-6：文档异步入库状态机字段

Revision ID: f6b2d8c4a9e1
Revises: e5a9c2d7b1f4
Create Date: 2026-12-17 20:30:00.000000

说明：
- kb_documents 增加入库状态机字段：status（pending/parsing/embedding/ready/failed）、
  progress（0-100）、error_message、attempts；
- 增加任务租约字段 worker_token 与 locked_until，用于并发领取与超时任务回收；
- 存量数据回填：ingested=1 → ready/100；ingested=0 → failed 并提示重新入库；
- 离线 SQL 模式无法读取存量数据，只生成结构变更语句。
在线执行时带存在性判断，对已由 create_all 或 sql/backend.sql 建好新结构的库可安全重复执行。
"""

from typing import Sequence, Union

from alembic import context, op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "f6b2d8c4a9e1"
down_revision: Union[str, Sequence[str], None] = "e5a9c2d7b1f4"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

COLUMNS = (
    "status",
    "progress",
    "error_message",
    "attempts",
    "worker_token",
    "locked_until",
)


def _add_column(name: str) -> None:
    if name == "status":
        op.add_column(
            "kb_documents",
            sa.Column(
                "status",
                sa.String(length=20),
                nullable=False,
                server_default=sa.text("'pending'"),
                comment="入库状态：pending/parsing/embedding/ready/failed",
            ),
        )
    elif name == "progress":
        op.add_column(
            "kb_documents",
            sa.Column(
                "progress",
                sa.Integer(),
                nullable=False,
                server_default=sa.text("0"),
                comment="入库进度（0-100）",
            ),
        )
    elif name == "error_message":
        op.add_column(
            "kb_documents",
            sa.Column(
                "error_message",
                sa.String(length=500),
                nullable=True,
                comment="入库失败原因",
            ),
        )
    elif name == "attempts":
        op.add_column(
            "kb_documents",
            sa.Column(
                "attempts",
                sa.Integer(),
                nullable=False,
                server_default=sa.text("0"),
                comment="已尝试入库次数",
            ),
        )
    elif name == "worker_token":
        op.add_column(
            "kb_documents",
            sa.Column(
                "worker_token",
                sa.String(length=64),
                nullable=True,
                comment="当前领取任务的 worker 令牌",
            ),
        )
    elif name == "locked_until":
        op.add_column(
            "kb_documents",
            sa.Column(
                "locked_until",
                sa.DateTime(),
                nullable=True,
                comment="任务租约到期时间",
            ),
        )


def _backfill(bind) -> None:
    """把存量文档映射到新状态机：已入库 → ready，未入库 → failed。"""
    bind.execute(
        sa.text(
            "UPDATE kb_documents SET status = 'ready', progress = 100, attempts = 1 "
            "WHERE ingested = 1 AND status = 'pending'"
        )
    )
    bind.execute(
        sa.text(
            "UPDATE kb_documents SET status = 'failed', "
            "error_message = '历史文档未完成入库，请重新入库' "
            "WHERE ingested = 0 AND status = 'pending'"
        )
    )


def upgrade() -> None:
    """Upgrade schema."""
    if context.is_offline_mode():
        for name in COLUMNS:
            _add_column(name)
        return

    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing = {column["name"] for column in inspector.get_columns("kb_documents")}
    added = [name for name in COLUMNS if name not in existing]
    for name in added:
        _add_column(name)
    if added:
        _backfill(bind)


def downgrade() -> None:
    """Downgrade schema."""
    if context.is_offline_mode():
        for name in reversed(COLUMNS):
            op.drop_column("kb_documents", name)
        return

    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing = {column["name"] for column in inspector.get_columns("kb_documents")}
    for name in reversed(COLUMNS):
        if name in existing:
            op.drop_column("kb_documents", name)
