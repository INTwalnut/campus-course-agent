from datetime import date, datetime

from pydantic import BaseModel, ConfigDict, Field


class PlanTaskDraft(BaseModel):
    """学习计划中的结构化任务项（模型输出与提案存储共用）。"""

    date: date
    course: str | None = None
    title: str
    duration_min: int = 30


class PlanTaskResponse(BaseModel):
    """落库后的学习计划任务项。"""

    id: int
    plan_id: int
    task_date: date
    course_id: int | None = None
    course_name: str | None = None
    title: str
    duration_min: int = 0
    done: bool = False


class StudyPlanCreateRequest(BaseModel):
    """保存学习计划：正文必填，任务清单可选。"""

    content: str
    tasks: list[PlanTaskDraft] | None = None

    model_config = ConfigDict(str_strip_whitespace=True)


class StudyPlanResponse(BaseModel):
    """学习计划返回：附带结构化任务与完成情况。"""

    id: int
    content: str
    create_time: datetime | None = None
    tasks: list[PlanTaskResponse] = Field(default_factory=list)

    model_config = ConfigDict(from_attributes=True)


class PlanProposalResponse(BaseModel):
    """待确认的学习计划提案。"""

    id: int
    status: str
    content: str
    tasks: list[PlanTaskDraft] | None = None
    plan_id: int | None = None
    create_time: datetime | None = None

    model_config = ConfigDict(from_attributes=True)


class TaskDoneRequest(BaseModel):
    """勾选/取消勾选学习计划任务。"""

    done: bool


class DayStatsResponse(BaseModel):
    """本周某一天的任务完成情况。"""

    date: date
    weekday_label: str
    total: int
    done: int
    completion_rate: float


class CourseStatsResponse(BaseModel):
    """本周按课程汇总的任务完成情况。"""

    course_id: int | None = None
    course_name: str
    total: int
    done: int


class WeeklyStatsResponse(BaseModel):
    """本周学习任务完成率统计。"""

    week_start: date
    week_end: date
    total: int
    done: int
    completion_rate: float
    total_minutes: int
    done_minutes: int
    by_day: list[DayStatsResponse] = Field(default_factory=list)
    by_course: list[CourseStatsResponse] = Field(default_factory=list)
