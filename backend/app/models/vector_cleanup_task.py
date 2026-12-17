from sqlalchemy import Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class VectorCleanupTask(Base):
    """向量待清理任务。

    删除文档时若向量库不可用，文档记录与磁盘文件先保留（ingested 置为 False），
    并在这里登记一条 doc_id 待清理记录；管理员稍后重试删除成功后任务随之删除。
    """

    __tablename__ = "vector_cleanup_tasks"
    __table_args__ = {"comment": "向量待清理任务"}

    doc_id: Mapped[int] = mapped_column(
        Integer, nullable=False, unique=True, comment="待清理的文档ID"
    )
    original_name: Mapped[str] = mapped_column(
        String(255), nullable=False, comment="原始文件名（便于排查）"
    )
    attempts: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1, comment="已尝试清理次数"
    )
    last_error: Mapped[str | None] = mapped_column(
        String(500), nullable=True, comment="最近一次失败原因"
    )
