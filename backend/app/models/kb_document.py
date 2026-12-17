from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base


class KbDocument(Base):
    """知识库文档：保存原文件信息，并记录异步入库的状态机。

    入库状态：pending（已落库待领取）→ parsing（解析切块）→ embedding（写向量）
    → ready / failed。ingested 是给旧页面/脚本看的镜像字段，仅当 status=ready 时为 True。
    worker_token + locked_until 构成任务租约：worker 领取任务时写入令牌，
    后续状态推进都带令牌做条件更新，超时未续约的任务可被扫描回收，旧 worker 不会覆盖新结果。
    course_id 为空表示通用资料（如实验规范、学生手册），检索指定课程时也会保留。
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
    status: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default="pending",
        server_default="pending",
        comment="入库状态：pending/parsing/embedding/ready/failed",
    )
    progress: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
        server_default="0",
        comment="入库进度（0-100）",
    )
    error_message: Mapped[str | None] = mapped_column(
        String(500), nullable=True, comment="入库失败原因"
    )
    attempts: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
        server_default="0",
        comment="已尝试入库次数",
    )
    worker_token: Mapped[str | None] = mapped_column(
        String(64), nullable=True, comment="当前领取任务的 worker 令牌"
    )
    locked_until: Mapped[datetime | None] = mapped_column(
        DateTime, nullable=True, comment="任务租约到期时间"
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
