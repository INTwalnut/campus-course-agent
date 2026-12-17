from datetime import date, datetime, timedelta

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.common.exceptions import BusinessException
from app.common.response import PageResponse
from app.config import STUDY_PLAN_MAX_LENGTH
from app.models.course import Course
from app.models.plan_proposal import PlanProposal
from app.models.plan_task import PlanTask
from app.models.study_plan import StudyPlan
from app.models.user import User
from app.schemas.schedule import WEEKDAY_LABELS
from app.schemas.study_plan import (
    CourseStatsResponse,
    DayStatsResponse,
    PlanTaskResponse,
    StudyPlanCreateRequest,
    StudyPlanResponse,
    WeeklyStatsResponse,
)

# 待确认计划提案的状态
PROPOSAL_PENDING = "pending"
PROPOSAL_CONFIRMED = "confirmed"
PROPOSAL_CANCELLED = "cancelled"

# 结构化任务限制
MAX_PLAN_TASKS = 50
MAX_TASK_TITLE_LENGTH = 200
MAX_TASK_DURATION_MIN = 600
DEFAULT_TASK_DURATION_MIN = 30

# 计划正文最大长度（与前端输入框 maxlength 和 STUDY_PLAN_MAX_LENGTH 保持一致）


# ---------------------------------------------------------------- 结构化任务


def normalize_tasks(tasks) -> list[dict]:
    """校验并规范化任务草案，返回 [{date, course, title, duration_min}]。

    模型提案（MCP 传入 PlanTaskDraft）、提案 JSON 与手工保存接口共用同一套规则；
    返回的 date 统一为 ISO 字符串，便于以 JSON 原样存入 plan_proposals。
    """
    if not tasks:
        return []
    if len(tasks) > MAX_PLAN_TASKS:
        raise BusinessException(message=f"学习计划任务不能超过{MAX_PLAN_TASKS}项")

    normalized: list[dict] = []
    for index, item in enumerate(tasks, start=1):
        if hasattr(item, "model_dump"):
            data = item.model_dump()
        elif isinstance(item, dict):
            data = item
        else:
            raise BusinessException(message=f"第{index}项任务格式不正确")

        raw_date = data.get("date")
        if isinstance(raw_date, datetime):
            raw_date = raw_date.date()
        if isinstance(raw_date, str):
            try:
                task_date = date.fromisoformat(raw_date.strip())
            except ValueError:
                raise BusinessException(
                    message=f"第{index}项任务日期格式应为 YYYY-MM-DD"
                ) from None
        elif isinstance(raw_date, date):
            task_date = raw_date
        else:
            raise BusinessException(message=f"第{index}项任务缺少日期")

        title = str(data.get("title") or "").strip()
        if not title:
            raise BusinessException(message=f"第{index}项任务内容不能为空")
        if len(title) > MAX_TASK_TITLE_LENGTH:
            raise BusinessException(
                message=f"第{index}项任务内容不能超过{MAX_TASK_TITLE_LENGTH}字"
            )

        raw_duration = data.get("duration_min", DEFAULT_TASK_DURATION_MIN)
        if raw_duration is None:
            raw_duration = DEFAULT_TASK_DURATION_MIN
        if isinstance(raw_duration, bool):
            raise BusinessException(message=f"第{index}项任务时长应为整数（分钟）")
        if isinstance(raw_duration, float) and not raw_duration.is_integer():
            raise BusinessException(message=f"第{index}项任务时长应为整数（分钟）")
        try:
            duration = int(raw_duration)
        except (TypeError, ValueError):
            raise BusinessException(
                message=f"第{index}项任务时长应为整数（分钟）"
            ) from None
        if not (1 <= duration <= MAX_TASK_DURATION_MIN):
            raise BusinessException(
                message=f"第{index}项任务时长应在 1-{MAX_TASK_DURATION_MIN} 分钟之间"
            )

        course = data.get("course")
        course_text = str(course).strip() if course is not None else ""
        if len(course_text) > 100:
            raise BusinessException(message=f"第{index}项任务课程名称不能超过100字")

        normalized.append(
            {
                "date": task_date.isoformat(),
                "course": course_text or None,
                "title": title,
                "duration_min": duration,
            }
        )
    return normalized


def _create_tasks(db: Session, plan: StudyPlan, tasks: list[dict]) -> None:
    """把规范化的任务草案写入 plan_tasks（课程名按名称精确匹配课程）。"""
    if not tasks:
        return
    course_names = {task["course"] for task in tasks if task["course"]}
    course_ids: dict[str, int] = {}
    if course_names:
        rows = db.query(Course.id, Course.name).filter(Course.name.in_(course_names)).all()
        course_ids = {name: course_id for course_id, name in rows}
    for task in tasks:
        db.add(
            PlanTask(
                plan_id=plan.id,
                user_id=plan.user_id,
                task_date=date.fromisoformat(task["date"]),
                course_id=course_ids.get(task["course"]) if task["course"] else None,
                title=task["title"],
                duration_min=task["duration_min"],
                done=False,
            )
        )


def _task_responses(
    db: Session, plan_ids: list[int]
) -> dict[int, list[PlanTaskResponse]]:
    """批量读取计划的任务项，按计划 ID 分组（避免列表页 N+1 查询）。"""
    if not plan_ids:
        return {}
    rows = (
        db.query(PlanTask, Course.name)
        .outerjoin(Course, Course.id == PlanTask.course_id)
        .filter(PlanTask.plan_id.in_(plan_ids))
        .order_by(PlanTask.task_date.asc(), PlanTask.id.asc())
        .all()
    )
    grouped: dict[int, list[PlanTaskResponse]] = {}
    for task, course_name in rows:
        grouped.setdefault(task.plan_id, []).append(
            PlanTaskResponse(
                id=task.id,
                plan_id=task.plan_id,
                task_date=task.task_date,
                course_id=task.course_id,
                course_name=course_name,
                title=task.title,
                duration_min=task.duration_min,
                done=task.done,
            )
        )
    return grouped


def _plan_response(db: Session, plan: StudyPlan) -> StudyPlanResponse:
    tasks = _task_responses(db, [plan.id]).get(plan.id, [])
    return StudyPlanResponse(
        id=plan.id,
        content=plan.content,
        create_time=plan.create_time,
        tasks=tasks,
    )


def plan_response(db: Session, plan: StudyPlan) -> StudyPlanResponse:
    """读取计划及其任务项，组装成接口返回对象（确认保存接口使用）。"""
    return _plan_response(db, plan)


# ---------------------------------------------------------------- 学习计划


def list_page_plans(
    db: Session, current_user: User, page: int = 1, page_size: int = 10
) -> PageResponse:
    """查询学习计划分页列表，附带每条计划的任务清单与完成状态。"""
    query = db.query(StudyPlan).filter(StudyPlan.user_id == current_user.id)
    total = query.count()
    rows = (
        query.order_by(StudyPlan.id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
        .all()
    )
    grouped = _task_responses(db, [row.id for row in rows])
    return PageResponse(
        list=[
            StudyPlanResponse(
                id=row.id,
                content=row.content,
                create_time=row.create_time,
                tasks=grouped.get(row.id, []),
            )
            for row in rows
        ],
        total=total,
    )


def create_study_plan(
    db: Session, current_user: User, data: StudyPlanCreateRequest
) -> StudyPlanResponse:
    """创建学习计划（页面手工保存），可选附带结构化任务。"""
    if not data.content:
        raise BusinessException(message="请输入学习计划内容")
    if len(data.content) > STUDY_PLAN_MAX_LENGTH:
        raise BusinessException(message=f"计划内容不能超过{STUDY_PLAN_MAX_LENGTH}")
    tasks = normalize_tasks(data.tasks)
    row = StudyPlan(user_id=current_user.id, content=data.content)
    db.add(row)
    db.flush()
    _create_tasks(db, row, tasks)
    db.commit()
    db.refresh(row)
    return _plan_response(db, row)


def _find_plan_by_turn(db: Session, user_id: int, turn_id: str) -> StudyPlan | None:
    """按「用户 + 轮次」查已保存的计划。"""
    return (
        db.query(StudyPlan)
        .filter(StudyPlan.user_id == user_id, StudyPlan.turn_id == turn_id)
        .first()
    )


def _validate_content(content: str) -> str:
    """校验计划正文，返回去掉首尾空白后的文本。"""
    text = (content or "").strip()
    if not text:
        raise BusinessException(message="学习计划内容不能为空")
    if len(text) > STUDY_PLAN_MAX_LENGTH:
        raise BusinessException(message=f"计划内容不能超过{STUDY_PLAN_MAX_LENGTH}字")
    return text


def create_plan_for_turn(
    db: Session,
    user_id: int,
    content: str,
    turn_id: str,
    tasks: list | None = None,
) -> StudyPlan:
    """保存学习计划：同一轮对话最多落一条，并写入结构化任务。

    turn_id 由后端在每轮对话开始前生成并随工具请求传入。应用层先查一次
    给出友好提示；并发下两个请求可能同时通过检查，此时由 (user_id, turn_id)
    唯一约束兜底：后提交的事务会抛 IntegrityError，回滚后回查并按同样的
    业务结果返回，不会落两条，也不会把数据库异常抛成 500。
    """
    text = _validate_content(content)
    normalized_tasks = normalize_tasks(tasks)

    if _find_plan_by_turn(db, user_id, turn_id) is not None:
        raise BusinessException(message="本轮对话已保存过学习计划，请不要重复保存")

    row = StudyPlan(user_id=user_id, content=text, turn_id=turn_id)
    db.add(row)
    try:
        # 先 flush 拿到 plan.id，再写任务项；同一条事务里提交，失败一起回滚
        db.flush()
        _create_tasks(db, row, normalized_tasks)
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        # 唯一约束冲突说明另一个并发请求已经写入；回查确认后给出同一业务提示
        if _find_plan_by_turn(db, user_id, turn_id) is not None:
            raise BusinessException(
                message="本轮对话已保存过学习计划，请不要重复保存"
            ) from exc
        raise
    db.refresh(row)
    return row


# ---------------------------------------------------------------- 待确认计划提案


def _find_proposal_by_turn(
    db: Session, user_id: int, turn_id: str
) -> PlanProposal | None:
    """按「用户 + 轮次」查待确认提案。"""
    return (
        db.query(PlanProposal)
        .filter(PlanProposal.user_id == user_id, PlanProposal.turn_id == turn_id)
        .first()
    )


def propose_plan(
    db: Session,
    user_id: int,
    content: str,
    turn_id: str,
    tasks: list | None = None,
) -> PlanProposal:
    """MCP 工具生成待确认计划：只写 plan_proposals，不写 study_plans。

    模型只有提案权，用户确认后才会落库；同一轮对话最多一条提案，
    模型重复调用时返回同一条（唯一约束兜底并发）。
    """
    text = _validate_content(content)
    normalized_tasks = normalize_tasks(tasks)

    existing = _find_proposal_by_turn(db, user_id, turn_id)
    if existing is not None:
        # 同一轮重复调用返回已有提案；若首次没带任务、这次带了则补全任务草案
        if not existing.tasks and normalized_tasks:
            existing.tasks = normalized_tasks
            db.commit()
            db.refresh(existing)
        return existing

    row = PlanProposal(
        user_id=user_id,
        turn_id=turn_id,
        content=text,
        tasks=normalized_tasks or None,
        status=PROPOSAL_PENDING,
    )
    db.add(row)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        existing = _find_proposal_by_turn(db, user_id, turn_id)
        if existing is not None:
            return existing
        raise
    db.refresh(row)
    return row


def get_proposal_by_turn(
    db: Session, user_id: int, turn_id: str
) -> PlanProposal | None:
    """按轮次读取提案，供对话返回与消息列表关联使用。"""
    return _find_proposal_by_turn(db, user_id, turn_id)


def _get_proposal(db: Session, user_id: int, proposal_id: int) -> PlanProposal:
    """读取当前用户的提案；不存在或属于他人时统一报「不存在」。"""
    row = (
        db.query(PlanProposal)
        .filter(PlanProposal.id == proposal_id, PlanProposal.user_id == user_id)
        .first()
    )
    if row is None:
        raise BusinessException(message="待确认的学习计划不存在")
    return row


def confirm_proposal(db: Session, user_id: int, proposal_id: int) -> StudyPlan:
    """用户确认后落库：同一提案重复确认返回同一条计划，任务清单一并写入。"""
    proposal = _get_proposal(db, user_id, proposal_id)
    if proposal.status == PROPOSAL_CANCELLED:
        raise BusinessException(message="该计划已取消，无法保存")
    if proposal.status == PROPOSAL_CONFIRMED and proposal.plan_id is not None:
        plan = (
            db.query(StudyPlan)
            .filter(
                StudyPlan.id == proposal.plan_id, StudyPlan.user_id == user_id
            )
            .first()
        )
        if plan is not None:
            return plan

    plan = _find_plan_by_turn(db, user_id, proposal.turn_id)
    if plan is None:
        try:
            plan = create_plan_for_turn(
                db,
                user_id,
                proposal.content,
                proposal.turn_id,
                tasks=proposal.tasks,
            )
        except BusinessException:
            # 并发确认：另一个请求已经写入同轮计划，回查后按幂等处理
            plan = _find_plan_by_turn(db, user_id, proposal.turn_id)
            if plan is None:
                raise

    proposal.status = PROPOSAL_CONFIRMED
    proposal.plan_id = plan.id
    db.commit()
    db.refresh(plan)
    return plan


def cancel_proposal(db: Session, user_id: int, proposal_id: int) -> PlanProposal:
    """用户取消待确认计划：已保存的计划不能取消，重复取消保持幂等。"""
    proposal = _get_proposal(db, user_id, proposal_id)
    if proposal.status == PROPOSAL_CONFIRMED:
        raise BusinessException(message="该计划已保存，无法取消")
    if proposal.status == PROPOSAL_PENDING:
        proposal.status = PROPOSAL_CANCELLED
        db.commit()
        db.refresh(proposal)
    return proposal


# ---------------------------------------------------------------- 任务勾选与完成率


def set_task_done(
    db: Session, user_id: int, task_id: int, done: bool
) -> PlanTaskResponse:
    """勾选/取消勾选学习计划任务；只能改自己的任务。"""
    row = (
        db.query(PlanTask)
        .filter(PlanTask.id == task_id, PlanTask.user_id == user_id)
        .first()
    )
    if row is None:
        raise BusinessException(message="学习计划任务不存在")
    if row.done != done:
        row.done = done
        db.commit()
        db.refresh(row)
    course_name = None
    if row.course_id is not None:
        course = db.query(Course).filter(Course.id == row.course_id).first()
        course_name = course.name if course else None
    return PlanTaskResponse(
        id=row.id,
        plan_id=row.plan_id,
        task_date=row.task_date,
        course_id=row.course_id,
        course_name=course_name,
        title=row.title,
        duration_min=row.duration_min,
        done=row.done,
    )


def _completion_rate(done: int, total: int) -> float:
    return round(done / total * 100, 1) if total else 0.0


def weekly_stats(
    db: Session, user_id: int, target_date: date | None = None
) -> WeeklyStatsResponse:
    """本周（周一至周日）任务完成率统计：总量、按天与按课程分布。"""
    ref = target_date or date.today()
    monday = ref - timedelta(days=ref.isoweekday() - 1)
    sunday = monday + timedelta(days=6)

    rows = (
        db.query(PlanTask, Course.name)
        .outerjoin(Course, Course.id == PlanTask.course_id)
        .filter(
            PlanTask.user_id == user_id,
            PlanTask.task_date >= monday,
            PlanTask.task_date <= sunday,
        )
        .order_by(PlanTask.task_date.asc(), PlanTask.id.asc())
        .all()
    )

    total = 0
    done = 0
    total_minutes = 0
    done_minutes = 0
    day_buckets = {
        monday + timedelta(days=offset): {"total": 0, "done": 0} for offset in range(7)
    }
    course_buckets: dict[tuple[int | None, str], dict] = {}
    for task, course_name in rows:
        total += 1
        total_minutes += task.duration_min
        day_bucket = day_buckets[task.task_date]
        day_bucket["total"] += 1
        if task.done:
            done += 1
            done_minutes += task.duration_min
            day_bucket["done"] += 1
        key = (task.course_id, course_name or "未关联课程")
        bucket = course_buckets.setdefault(key, {"total": 0, "done": 0})
        bucket["total"] += 1
        if task.done:
            bucket["done"] += 1

    by_day = [
        DayStatsResponse(
            date=day,
            weekday_label=WEEKDAY_LABELS[day.isoweekday()],
            total=bucket["total"],
            done=bucket["done"],
            completion_rate=_completion_rate(bucket["done"], bucket["total"]),
        )
        for day, bucket in day_buckets.items()
    ]
    by_course = [
        CourseStatsResponse(
            course_id=course_id,
            course_name=course_name,
            total=bucket["total"],
            done=bucket["done"],
        )
        for (course_id, course_name), bucket in course_buckets.items()
    ]
    return WeeklyStatsResponse(
        week_start=monday,
        week_end=sunday,
        total=total,
        done=done,
        completion_rate=_completion_rate(done, total),
        total_minutes=total_minutes,
        done_minutes=done_minutes,
        by_day=by_day,
        by_course=by_course,
    )


def delete_study_plan(db: Session, current_user: User, plan_id: int) -> None:
    """删除本人的学习计划，连同其任务项一并删除。"""
    row = (
        db.query(StudyPlan)
        .filter(StudyPlan.id == plan_id, StudyPlan.user_id == current_user.id)
        .first()
    )
    if not row:
        raise BusinessException(message="学习计划不存在")
    db.query(PlanTask).filter(PlanTask.plan_id == row.id).delete(
        synchronize_session=False
    )
    db.delete(row)
    db.commit()
