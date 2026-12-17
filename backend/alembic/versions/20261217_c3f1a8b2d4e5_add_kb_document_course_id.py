"""P1-4：知识库文档关联课程

Revision ID: c3f1a8b2d4e5
Revises: b7c4e9a1f2d3
Create Date: 2026-12-17 18:30:00.000000

说明：
- kb_documents 增加 course_id（可空，外键指向 course.id，删除课程时置空），
  为空表示通用资料；入库时写入向量元数据，检索可按课程缩小范围；
- 在线执行时带存在性判断，对已由 create_all 建好新结构的库可以安全执行。
"""
from typing import Sequence, Union

from alembic import context, op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "c3f1a8b2d4e5"
down_revision: Union[str, Sequence[str], None] = "b7c4e9a1f2d3"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

FK_NAME = "fk_kb_documents_course_id"


def _add_course_column() -> None:
    op.add_column(
        "kb_documents",
        sa.Column(
            "course_id",
            sa.Integer(),
            nullable=True,
            comment="关联课程ID（为空表示通用资料）",
        ),
    )


def upgrade() -> None:
    """Upgrade schema."""
    if context.is_offline_mode():
        _add_course_column()
        op.create_foreign_key(
            FK_NAME,
            "kb_documents",
            "course",
            ["course_id"],
            ["id"],
            ondelete="SET NULL",
        )
        return

    inspector = sa.inspect(op.get_bind())
    columns = {column["name"] for column in inspector.get_columns("kb_documents")}
    if "course_id" not in columns:
        _add_course_column()

    inspector = sa.inspect(op.get_bind())
    foreign_keys = inspector.get_foreign_keys("kb_documents")
    has_course_fk = any(
        fk.get("constrained_columns") == ["course_id"] for fk in foreign_keys
    )
    if not has_course_fk:
        op.create_foreign_key(
            FK_NAME,
            "kb_documents",
            "course",
            ["course_id"],
            ["id"],
            ondelete="SET NULL",
        )


def downgrade() -> None:
    """Downgrade schema."""
    if context.is_offline_mode():
        op.drop_constraint(FK_NAME, "kb_documents", type_="foreignkey")
        op.drop_column("kb_documents", "course_id")
        return

    inspector = sa.inspect(op.get_bind())
    foreign_keys = inspector.get_foreign_keys("kb_documents")
    for fk in foreign_keys:
        if fk.get("constrained_columns") == ["course_id"]:
            op.drop_constraint(fk["name"], "kb_documents", type_="foreignkey")
            break

    inspector = sa.inspect(op.get_bind())
    columns = {column["name"] for column in inspector.get_columns("kb_documents")}
    if "course_id" in columns:
        op.drop_column("kb_documents", "course_id")
