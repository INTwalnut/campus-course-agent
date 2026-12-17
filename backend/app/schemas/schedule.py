from datetime import date, datetime

from pydantic import BaseModel, ConfigDict, Field

WEEKDAY_LABELS = {
    1: "周一",
    2: "周二",
    3: "周三",
    4: "周四",
    5: "周五",
    6: "周六",
    7: "周日",
}


class CourseClassCreateRequest(BaseModel):
    """管理员新增教学班（周次规则）。"""

    course_id: int
    teacher: str
    weekday: int
    start_period: int
    end_period: int
    start_week: int
    end_week: int
    location: str | None = None

    model_config = ConfigDict(str_strip_whitespace=True)


class CourseClassUpdateRequest(BaseModel):
    """管理员更新教学班（均为可选，只改传入字段）。"""

    course_id: int | None = None
    teacher: str | None = None
    weekday: int | None = None
    start_period: int | None = None
    end_period: int | None = None
    start_week: int | None = None
    end_week: int | None = None
    location: str | None = None

    model_config = ConfigDict(str_strip_whitespace=True)


class CourseClassResponse(BaseModel):
    """教学班返回：带出课程名称/代码、节次文案与选课人数。"""

    id: int
    course_id: int
    course_name: str
    course_code: str
    teacher: str
    weekday: int
    weekday_label: str
    start_period: int
    end_period: int
    period: str
    start_week: int
    end_week: int
    week_range: str
    location: str | None = None
    student_count: int = 0
    create_time: datetime | None = None


class StudentBrief(BaseModel):
    """教学班里的学生简要信息。"""

    id: int
    username: str
    name: str


class ClassStudentsUpdateRequest(BaseModel):
    """设置教学班学生名单（全量替换）。"""

    user_ids: list[int] = Field(default_factory=list)


class ScheduleItemResponse(BaseModel):
    """按周次规则展开后的课表项：某位学生在某个具体日期的一节课。"""

    id: int  # 教学班 ID；同一天同一教学班只会展开一条
    class_id: int
    user_id: int
    username: str
    user_name: str
    date: date
    weekday: int
    weekday_label: str
    week_no: int
    period: str
    start_period: int
    end_period: int
    course_id: int
    course_name: str
    teacher: str
    location: str | None = None


class ImportErrorRow(BaseModel):
    """Excel 导入中校验失败的行。"""

    row: int
    message: str


class ImportResultResponse(BaseModel):
    """Excel 课表导入结果：成功行数、新建教学班/选课数以及错误行明细。"""

    total_rows: int
    success_rows: int
    failed_rows: int
    created_classes: int
    created_enrollments: int
    errors: list[ImportErrorRow] = Field(default_factory=list)
