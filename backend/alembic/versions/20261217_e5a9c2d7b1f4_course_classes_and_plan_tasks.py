"""P1-5：教学班/周次规则课表与结构化学习计划任务

Revision ID: e5a9c2d7b1f4
Revises: c3f1a8b2d4e5
Create Date: 2026-12-17 19:00:00.000000

说明：
- 新增 course_classes（教学班：课程/教师/星期/节次/起止周/地点）与
  student_course_classes（学生选课关系，唯一约束 user_id + class_id）；
- 新增 plan_tasks（学习计划任务项：日期/课程/时长/是否完成），
  联合索引 (user_id, task_date) 支撑本周完成率统计；
- plan_proposals 增加 tasks JSON 列保存模型给出的结构化任务草案；
- 旧 schedules 表按「课程 + 星期 + 节次 + 地点」归并为教学班并保留选课关系后删除
  （旧表没有教师与周次信息，教师记为“未指定教师”、周次记为第 1-20 周）；
  离线 SQL 模式无法读取旧数据，只生成结构变更语句。
在线执行时带存在性判断，对已由 create_all 建好新结构的库可以安全执行。
"""
import re
from datetime import date as date_type, datetime
from typing import Sequence, Union

from alembic import context, op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "e5a9c2d7b1f4"
down_revision: Union[str, Sequence[str], None] = "c3f1a8b2d4e5"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

LEGACY_TEACHER = "未指定教师"
LEGACY_START_WEEK = 1
LEGACY_END_WEEK = 20


def _create_course_classes_table() -> None:
    op.create_table(
        "course_classes",
        sa.Column(
            "id", sa.Integer(), autoincrement=True, nullable=False, comment="主键ID"
        ),
        sa.Column("course_id", sa.Integer(), nullable=False, comment="课程ID"),
        sa.Column(
            "teacher", sa.String(length=50), nullable=False, comment="任课教师"
        ),
        sa.Column(
            "weekday",
            sa.Integer(),
            nullable=False,
            comment="星期：1-7（周一至周日）",
        ),
        sa.Column(
            "start_period", sa.Integer(), nullable=False, comment="开始节次"
        ),
        sa.Column("end_period", sa.Integer(), nullable=False, comment="结束节次"),
        sa.Column(
            "start_week", sa.Integer(), nullable=False, comment="起始教学周"
        ),
        sa.Column("end_week", sa.Integer(), nullable=False, comment="结束教学周"),
        sa.Column(
            "location", sa.String(length=100), nullable=True, comment="上课地点"
        ),
        sa.Column("create_time", sa.DateTime(), nullable=False, comment="创建时间"),
        sa.Column("update_time", sa.DateTime(), nullable=False, comment="更新时间"),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(["course_id"], ["course.id"]),
        comment="教学班（周次规则）",
    )


def _create_student_course_classes_table() -> None:
    op.create_table(
        "student_course_classes",
        sa.Column(
            "id", sa.Integer(), autoincrement=True, nullable=False, comment="主键ID"
        ),
        sa.Column("user_id", sa.Integer(), nullable=False, comment="学生ID"),
        sa.Column("class_id", sa.Integer(), nullable=False, comment="教学班ID"),
        sa.Column("create_time", sa.DateTime(), nullable=False, comment="创建时间"),
        sa.Column("update_time", sa.DateTime(), nullable=False, comment="更新时间"),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
        sa.ForeignKeyConstraint(
            ["class_id"], ["course_classes.id"], ondelete="CASCADE"
        ),
        sa.UniqueConstraint(
            "user_id", "class_id", name="uq_student_course_class_user_class"
        ),
        comment="学生选课关系",
    )


def _create_plan_tasks_table() -> None:
    op.create_table(
        "plan_tasks",
        sa.Column(
            "id", sa.Integer(), autoincrement=True, nullable=False, comment="主键ID"
        ),
        sa.Column(
            "plan_id", sa.Integer(), nullable=False, comment="所属学习计划ID"
        ),
        sa.Column("user_id", sa.Integer(), nullable=False, comment="用户ID"),
        sa.Column("task_date", sa.Date(), nullable=False, comment="任务日期"),
        sa.Column(
            "course_id",
            sa.Integer(),
            nullable=True,
            comment="关联课程ID（可为空）",
        ),
        sa.Column(
            "title", sa.String(length=255), nullable=False, comment="任务内容"
        ),
        sa.Column(
            "duration_min",
            sa.Integer(),
            nullable=False,
            comment="预计时长（分钟）",
        ),
        sa.Column("done", sa.Boolean(), nullable=False, comment="是否完成"),
        sa.Column("create_time", sa.DateTime(), nullable=False, comment="创建时间"),
        sa.Column("update_time", sa.DateTime(), nullable=False, comment="更新时间"),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(["plan_id"], ["study_plans.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
        sa.ForeignKeyConstraint(["course_id"], ["course.id"], ondelete="SET NULL"),
        comment="学习计划任务项",
    )
    op.create_index("ix_plan_tasks_plan_id", "plan_tasks", ["plan_id"])
    op.create_index(
        "ix_plan_tasks_user_date", "plan_tasks", ["user_id", "task_date"]
    )


def _add_tasks_column() -> None:
    op.add_column(
        "plan_proposals",
        sa.Column(
            "tasks",
            sa.JSON(),
            nullable=True,
            comment="结构化任务草案（日期/课程/时长/内容）",
        ),
    )


def _create_legacy_schedules_table() -> None:
    op.create_table(
        "schedules",
        sa.Column(
            "id", sa.Integer(), autoincrement=True, nullable=False, comment="主键ID"
        ),
        sa.Column("user_id", sa.Integer(), nullable=False, comment="学生ID"),
        sa.Column("class_date", sa.Date(), nullable=False, comment="上课日期"),
        sa.Column(
            "period", sa.String(length=50), nullable=False, comment="节次"
        ),
        sa.Column("course_id", sa.Integer(), nullable=False, comment="课程ID"),
        sa.Column(
            "location", sa.String(length=100), nullable=True, comment="地点"
        ),
        sa.Column("create_time", sa.DateTime(), nullable=False, comment="创建时间"),
        sa.Column("update_time", sa.DateTime(), nullable=False, comment="更新时间"),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
        sa.ForeignKeyConstraint(["course_id"], ["course.id"]),
        comment="课表信息",
    )


def _parse_period(period: str) -> tuple[int, int]:
    numbers = [int(item) for item in re.findall(r"\d+", period or "")]
    if not numbers:
        return 1, 1
    if len(numbers) == 1:
        return numbers[0], numbers[0]
    return numbers[0], numbers[1]


def _weekday_of(value) -> int:
    if hasattr(value, "isoweekday"):
        return value.isoweekday()
    return date_type.fromisoformat(str(value)[:10]).isoweekday()


def _migrate_legacy_schedules(bind) -> None:
    """把旧 schedules 的逐日记录归并为教学班 + 选课关系，保留学生原有课表。"""
    rows = bind.execute(
        sa.text(
            "SELECT user_id, class_date, period, course_id, location FROM schedules"
        )
    ).mappings().all()
    if not rows:
        return
    now = datetime.now()
    class_cache: dict[tuple, int] = {}
    for row in rows:
        weekday = _weekday_of(row["class_date"])
        start_period, end_period = _parse_period(row["period"])
        location = (row["location"] or "").strip() or "未指定地点"
        key = (
            row["course_id"],
            weekday,
            start_period,
            end_period,
            location,
        )
        class_id = class_cache.get(key)
        if class_id is None:
            class_id = bind.execute(
                sa.text(
                    "SELECT id FROM course_classes WHERE course_id = :course_id "
                    "AND teacher = :teacher AND weekday = :weekday "
                    "AND start_period = :start_period AND end_period = :end_period "
                    "AND start_week = :start_week AND end_week = :end_week "
                    "AND location = :location"
                ),
                {
                    "course_id": row["course_id"],
                    "teacher": LEGACY_TEACHER,
                    "weekday": weekday,
                    "start_period": start_period,
                    "end_period": end_period,
                    "start_week": LEGACY_START_WEEK,
                    "end_week": LEGACY_END_WEEK,
                    "location": location,
                },
            ).scalar()
            if class_id is None:
                bind.execute(
                    sa.text(
                        "INSERT INTO course_classes (course_id, teacher, weekday, "
                        "start_period, end_period, start_week, end_week, location, "
                        "create_time, update_time) VALUES (:course_id, :teacher, "
                        ":weekday, :start_period, :end_period, :start_week, "
                        ":end_week, :location, :create_time, :update_time)"
                    ),
                    {
                        "course_id": row["course_id"],
                        "teacher": LEGACY_TEACHER,
                        "weekday": weekday,
                        "start_period": start_period,
                        "end_period": end_period,
                        "start_week": LEGACY_START_WEEK,
                        "end_week": LEGACY_END_WEEK,
                        "location": location,
                        "create_time": now,
                        "update_time": now,
                    },
                )
                class_id = bind.execute(
                    sa.text(
                        "SELECT id FROM course_classes WHERE course_id = :course_id "
                        "AND teacher = :teacher AND weekday = :weekday "
                        "AND start_period = :start_period "
                        "AND end_period = :end_period "
                        "AND start_week = :start_week AND end_week = :end_week "
                        "AND location = :location"
                    ),
                    {
                        "course_id": row["course_id"],
                        "teacher": LEGACY_TEACHER,
                        "weekday": weekday,
                        "start_period": start_period,
                        "end_period": end_period,
                        "start_week": LEGACY_START_WEEK,
                        "end_week": LEGACY_END_WEEK,
                        "location": location,
                    },
                ).scalar()
            class_cache[key] = class_id

        exists = bind.execute(
            sa.text(
                "SELECT id FROM student_course_classes "
                "WHERE user_id = :user_id AND class_id = :class_id"
            ),
            {"user_id": row["user_id"], "class_id": class_id},
        ).scalar()
        if exists is None:
            bind.execute(
                sa.text(
                    "INSERT INTO student_course_classes (user_id, class_id, "
                    "create_time, update_time) VALUES (:user_id, :class_id, "
                    ":create_time, :update_time)"
                ),
                {
                    "user_id": row["user_id"],
                    "class_id": class_id,
                    "create_time": now,
                    "update_time": now,
                },
            )


def upgrade() -> None:
    """Upgrade schema."""
    if context.is_offline_mode():
        _create_course_classes_table()
        _create_student_course_classes_table()
        _create_plan_tasks_table()
        _add_tasks_column()
        op.drop_table("schedules")
        return

    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if not inspector.has_table("course_classes"):
        _create_course_classes_table()
    if not inspector.has_table("student_course_classes"):
        _create_student_course_classes_table()
    if not inspector.has_table("plan_tasks"):
        _create_plan_tasks_table()

    inspector = sa.inspect(bind)
    columns = {column["name"] for column in inspector.get_columns("plan_proposals")}
    if "tasks" not in columns:
        _add_tasks_column()

    inspector = sa.inspect(bind)
    if inspector.has_table("schedules"):
        _migrate_legacy_schedules(bind)
        op.drop_table("schedules")


def downgrade() -> None:
    """Downgrade schema."""
    if context.is_offline_mode():
        op.drop_index("ix_plan_tasks_plan_id", table_name="plan_tasks")
        op.drop_index("ix_plan_tasks_user_date", table_name="plan_tasks")
        op.drop_table("plan_tasks")
        op.drop_column("plan_proposals", "tasks")
        op.drop_table("student_course_classes")
        op.drop_table("course_classes")
        _create_legacy_schedules_table()
        return

    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if inspector.has_table("plan_tasks"):
        op.drop_table("plan_tasks")
    inspector = sa.inspect(bind)
    proposal_columns = {
        column["name"] for column in inspector.get_columns("plan_proposals")
    }
    if "tasks" in proposal_columns:
        op.drop_column("plan_proposals", "tasks")
    if inspector.has_table("student_course_classes"):
        op.drop_table("student_course_classes")
    if inspector.has_table("course_classes"):
        op.drop_table("course_classes")
    if not inspector.has_table("schedules"):
        _create_legacy_schedules_table()
