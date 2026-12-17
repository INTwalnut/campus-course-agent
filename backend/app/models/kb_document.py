from sqlalchemy import Boolean, ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base


class KbDocument(Base):
    """知识库文档：保存原文件信息，并记录是否已写入共享向量库。

    course_id 为空表示通用资料（如实验规范、学生手册），检索指定课程时也会保留；
    绑定课程的文档在入库时会写入向量元数据，供检索时按课程缩小范围。
    """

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
    course_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey(
            "course.id", name="fk_kb_documents_course_id", ondelete="SET NULL"
        ),
        nullable=True,
        comment="关联课程ID（为空表示通用资料）",
    )

    course = relationship("Course", lazy="joined")

    @property
    def course_name(self) -> str | None:
        """所属课程名称，列表展示用；未绑定课程时为 None。"""
        return self.course.name if self.course else None
