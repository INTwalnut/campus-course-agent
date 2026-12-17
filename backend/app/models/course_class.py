from sqlalchemy import ForeignKey, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class CourseClass(Base):
    """教学班：一门课在一段周次内固定时间与地点的授课安排。

    与逐日排课不同，这里只存周次规则（星期几、第几节、第几周到第几周），
    查询时按目标日期换算教学周再展开成具体日期的课程。
    """

    __tablename__ = "course_classes"
    __table_args__ = {"comment": "教学班（周次规则）"}

    course_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("course.id"), nullable=False, comment="课程ID"
    )
    teacher: Mapped[str] = mapped_column(
        String(50), nullable=False, comment="任课教师"
    )
    weekday: Mapped[int] = mapped_column(
        Integer, nullable=False, comment="星期：1-7（周一至周日）"
    )
    start_period: Mapped[int] = mapped_column(
        Integer, nullable=False, comment="开始节次"
    )
    end_period: Mapped[int] = mapped_column(
        Integer, nullable=False, comment="结束节次"
    )
    start_week: Mapped[int] = mapped_column(
        Integer, nullable=False, comment="起始教学周"
    )
    end_week: Mapped[int] = mapped_column(
        Integer, nullable=False, comment="结束教学周"
    )
    location: Mapped[str | None] = mapped_column(
        String(100), nullable=True, comment="上课地点"
    )


class StudentCourseClass(Base):
    """学生选课关系：学生与教学班的多对多关联。"""

    __tablename__ = "student_course_classes"
    __table_args__ = (
        UniqueConstraint(
            "user_id", "class_id", name="uq_student_course_class_user_class"
        ),
        {"comment": "学生选课关系"},
    )

    user_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("users.id"), nullable=False, comment="学生ID"
    )
    class_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("course_classes.id", ondelete="CASCADE"),
        nullable=False,
        comment="教学班ID",
    )
