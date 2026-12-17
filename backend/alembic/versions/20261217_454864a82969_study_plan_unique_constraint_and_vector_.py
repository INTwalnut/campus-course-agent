"""P0-3：学习计划唯一约束与向量待清理任务

Revision ID: 454864a82969
Revises:
Create Date: 2026-12-17 15:13:27.414456

说明：项目此前通过 Base.metadata.create_all / sql/backend.sql 建表，
本迁移是接入 Alembic 后的第一份增量脚本，只包含本次结构变更；
在线执行时带存在性判断，对已由 create_all 建好新结构的库可以安全执行。
"""
from typing import Sequence, Union

from alembic import context, op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "454864a82969"
down_revision: Union[str, Sequence[str], None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _create_cleanup_tasks_table() -> None:
    op.create_table(
        "vector_cleanup_tasks",
        sa.Column(
            "id",
            sa.Integer(),
            autoincrement=True,
            nullable=False,
            comment="主键ID",
        ),
        sa.Column("doc_id", sa.Integer(), nullable=False, comment="待清理的文档ID"),
        sa.Column(
            "original_name",
            sa.String(length=255),
            nullable=False,
            comment="原始文件名（便于排查）",
        ),
        sa.Column("attempts", sa.Integer(), nullable=False, comment="已尝试清理次数"),
        sa.Column(
            "last_error",
            sa.String(length=500),
            nullable=True,
            comment="最近一次失败原因",
        ),
        sa.Column("create_time", sa.DateTime(), nullable=False, comment="创建时间"),
        sa.Column("update_time", sa.DateTime(), nullable=False, comment="更新时间"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("doc_id"),
        comment="向量待清理任务",
    )


def upgrade() -> None:
    """Upgrade schema."""
    if context.is_offline_mode():
        # 离线模式无法反射数据库，按“旧结构升级到新结构”直接输出 SQL
        with op.batch_alter_table("study_plans") as batch_op:
            batch_op.create_unique_constraint(
                "uq_study_plans_user_turn", ["user_id", "turn_id"]
            )
        op.drop_index("ix_study_plans_turn_id", table_name="study_plans")
        _create_cleanup_tasks_table()
        return

    bind = op.get_bind()
    inspector = sa.inspect(bind)

    # 1) study_plans：同一用户同一轮对话最多一条。
    #    MySQL / SQLite 的唯一约束都允许多个 NULL，手工保存的计划（turn_id 为空）不受限。
    unique_names = {
        item["name"] for item in inspector.get_unique_constraints("study_plans")
    }
    if "uq_study_plans_user_turn" not in unique_names:
        with op.batch_alter_table("study_plans") as batch_op:
            batch_op.create_unique_constraint(
                "uq_study_plans_user_turn", ["user_id", "turn_id"]
            )

    # 旧的单列索引被联合唯一约束覆盖（查询条件同时带 user_id 与 turn_id）
    index_names = {item["name"] for item in inspector.get_indexes("study_plans")}
    if "ix_study_plans_turn_id" in index_names:
        op.drop_index("ix_study_plans_turn_id", table_name="study_plans")

    # 2) 向量待清理任务表：删除文档时向量库不可用，登记 doc_id 供稍后重试补偿
    if not inspector.has_table("vector_cleanup_tasks"):
        _create_cleanup_tasks_table()


def downgrade() -> None:
    """Downgrade schema."""
    if context.is_offline_mode():
        op.drop_table("vector_cleanup_tasks")
        op.create_index("user_id", "study_plans", ["user_id"], unique=False)
        with op.batch_alter_table("study_plans") as batch_op:
            batch_op.drop_constraint("uq_study_plans_user_turn", type_="unique")
        op.create_index(
            "ix_study_plans_turn_id", "study_plans", ["turn_id"], unique=False
        )
        return

    bind = op.get_bind()
    inspector = sa.inspect(bind)

    if inspector.has_table("vector_cleanup_tasks"):
        op.drop_table("vector_cleanup_tasks")

    unique_names = {
        item["name"] for item in inspector.get_unique_constraints("study_plans")
    }
    index_names = {item["name"] for item in inspector.get_indexes("study_plans")}
    if "uq_study_plans_user_turn" in unique_names:
        # 外键 user_id 需要可用索引：MySQL 建联合唯一索引后可能不再保留单独的单列索引，
        # 删除唯一约束前先补回 user_id 索引，否则会报 1553（needed in a foreign key constraint）
        if "user_id" not in index_names:
            op.create_index("user_id", "study_plans", ["user_id"], unique=False)
        with op.batch_alter_table("study_plans") as batch_op:
            batch_op.drop_constraint("uq_study_plans_user_turn", type_="unique")

    if "ix_study_plans_turn_id" not in index_names:
        op.create_index(
            "ix_study_plans_turn_id", "study_plans", ["turn_id"], unique=False
        )
