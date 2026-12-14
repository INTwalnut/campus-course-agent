from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy import String
from app.database import Base


class Course(Base):
    __tablename__ = "course"
    __table_args__ = {"comment": "课程信息表"}

    name: Mapped[str] = mapped_column(
        String(100), comment="课程名称", unique=True, nullable=False
    )
    code: Mapped[str] = mapped_column(
        String(50), comment="课程代码", unique=True, nullable=False
    )
    description: Mapped[str | None] = mapped_column(String(255), comment="课程描述")

    status: Mapped[int] = mapped_column(default=1, comment="状态：0-禁用，1-正常")
