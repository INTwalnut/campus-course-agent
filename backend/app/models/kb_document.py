from sqlalchemy import Boolean, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class KbDocument(Base):
    """知识库文档：保存原文件信息，并记录是否已写入共享向量库。"""

    __tablename__ = "kb_documents"
    __table_args__ = {"comment": "知识库文档"}

    original_name: Mapped[str] = mapped_column(
        String(255), nullable=False, unique=True, comment="原始文件名"
    )
    disk_name: Mapped[str] = mapped_column(
        String(255), nullable=False, comment="磁盘文件名"
    )
    rel_path: Mapped[str] = mapped_column(
        String(512), nullable=False, comment="相对 data/kb 的路径"
    )
    size: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, comment="文件大小（字节）"
    )
    ext: Mapped[str] = mapped_column(
        String(20), nullable=False, comment="文件后缀，小写含点"
    )
    ingested: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, comment="是否已写入共享向量库"
    )
