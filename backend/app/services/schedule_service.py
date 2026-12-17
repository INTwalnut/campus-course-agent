"""课表业务：教学班（周次规则）管理、按周次展开查询与 Excel 课表导入。"""

import logging
from datetime import date, timedelta
from io import BytesIO

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Font
from openpyxl.utils import get_column_letter
from sqlalchemy.orm import Session

from app.common.exceptions import BusinessException
from app.common.response import PageResponse
from app.config import MAX_PERIOD, MAX_WEEK, settings
from app.models.course import Course
from app.models.course_class import CourseClass, StudentCourseClass
from app.models.user import User
from app.schemas.schedule import (
    WEEKDAY_LABELS,
    CourseClassCreateRequest,
    CourseClassResponse,
    CourseClassUpdateRequest,
    ImportErrorRow,
    ImportResultResponse,
    ScheduleItemResponse,
    StudentBrief,
)

logger = logging.getLogger(__name__)

MAX_IMPORT_ROWS = 1000
MAX_IMPORT_FILE_SIZE = 5 * 1024 * 1024
_CLASS_FIELDS = (
    "course_id",
    "teacher",
    "weekday",
    "start_period",
    "end_period",
    "start_week",
    "end_week",
    "location",
)


# ---------------------------------------------------------------- 周次与日期换算


def semester_start_date(reference: date | None = None) -> date:
    """学期第 1 周所在周的周一。

    优先读配置 SEMESTER_START_DATE（可以是第 1 周任意一天，按所在周周一计算）；
    未配置时取最近一个 9 月 1 日所在周的周一，避免 1 月查询时算到当年 9 月。
    """
    raw = (settings.SEMESTER_START_DATE or "").strip()
    if raw:
        try:
            configured = date.fromisoformat(raw)
        except ValueError as exc:
            raise BusinessException(
                message="SEMESTER_START_DATE 配置格式应为 YYYY-MM-DD"
            ) from exc
        return configured - timedelta(days=configured.isoweekday() - 1)

    ref = reference or date.today()
    sep1 = date(ref.year, 9, 1)
    start = sep1 - timedelta(days=sep1.isoweekday() - 1)
    if ref < start:
        sep1 = date(ref.year - 1, 9, 1)
        start = sep1 - timedelta(days=sep1.isoweekday() - 1)
    return start


def week_no_of(target: date, reference: date | None = None) -> int:
    """日期对应的教学周（第 1 周从学期开始周的周一开始）。"""
    start = semester_start_date(reference or target)
    return (target - start).days // 7 + 1


def week_date_range(week_no: int, reference: date | None = None) -> tuple[date, date]:
    """某一教学周的起止日期（周一至周日）。"""
    start = semester_start_date(reference) + timedelta(weeks=week_no - 1)
    return start, start + timedelta(days=6)


def resolve_schedule_range(
    class_date: date | None,
    week: int | None,
    reference: date | None = None,
) -> tuple[date, date]:
    """把查询条件换算成要展开的日期区间：指定日期 / 指定周 / 默认当前周。"""
    if class_date is not None:
        return class_date, class_date
    if week is not None:
        if not (1 <= week <= MAX_WEEK):
            raise BusinessException(message=f"周次应在 1-{MAX_WEEK} 之间")
        return week_date_range(week, reference)
    current_week = week_no_of(reference or date.today(), reference)
    return week_date_range(current_week, reference)


def format_period(start_period: int, end_period: int) -> str:
    """节次文案：第1-2节（单节为第3节）。"""
    if start_period == end_period:
        return f"第{start_period}节"
    return f"第{start_period}-{end_period}节"


def format_week_range(start_week: int, end_week: int) -> str:
    if start_week == end_week:
        return f"第{start_week}周"
    return f"第{start_week}-{end_week}周"


# ---------------------------------------------------------------- 教学班 CRUD


def _validate_class_fields(
    teacher: str,
    weekday: int,
    start_period: int,
    end_period: int,
    start_week: int,
    end_week: int,
    location: str | None,
) -> None:
    if not teacher:
        raise BusinessException(message="请输入任课教师")
    if len(teacher) > 50:
        raise BusinessException(message="任课教师不能超过50个字")
    if not (1 <= weekday <= 7):
        raise BusinessException(message="星期应为 1-7（周一到周日）")
    if not (1 <= start_period <= MAX_PERIOD and 1 <= end_period <= MAX_PERIOD):
        raise BusinessException(message=f"节次应在 1-{MAX_PERIOD} 之间")
    if start_period > end_period:
        raise BusinessException(message="开始节次不能晚于结束节次")
    if not (1 <= start_week <= MAX_WEEK and 1 <= end_week <= MAX_WEEK):
        raise BusinessException(message=f"周次应在 1-{MAX_WEEK} 之间")
    if start_week > end_week:
        raise BusinessException(message="起始周不能晚于结束周")
    if location and len(location) > 100:
        raise BusinessException(message="上课地点不能超过100个字")


def _get_course(db: Session, course_id: int) -> Course:
    course = db.query(Course).filter(Course.id == course_id).first()
    if course is None:
        raise BusinessException(message="课程不存在")
    return course


def _get_class(db: Session, class_id: int) -> CourseClass:
    row = db.query(CourseClass).filter(CourseClass.id == class_id).first()
    if row is None:
        raise BusinessException(message="教学班不存在")
    return row


def _find_duplicate_class(
    db: Session,
    *,
    course_id: int,
    teacher: str,
    weekday: int,
    start_period: int,
    end_period: int,
    start_week: int,
    end_week: int,
    location: str | None,
    exclude_id: int | None = None,
) -> CourseClass | None:
    query = db.query(CourseClass).filter(
        CourseClass.course_id == course_id,
        CourseClass.teacher == teacher,
        CourseClass.weekday == weekday,
        CourseClass.start_period == start_period,
        CourseClass.end_period == end_period,
        CourseClass.start_week == start_week,
        CourseClass.end_week == end_week,
    )
    if location is None:
        query = query.filter(CourseClass.location.is_(None))
    else:
        query = query.filter(CourseClass.location == location)
    if exclude_id is not None:
        query = query.filter(CourseClass.id != exclude_id)
    return query.first()


def _class_response(
    row: CourseClass,
    course_name: str,
    course_code: str,
    student_count: int = 0,
) -> CourseClassResponse:
    return CourseClassResponse(
        id=row.id,
        course_id=row.course_id,
        course_name=course_name,
        course_code=course_code,
        teacher=row.teacher,
        weekday=row.weekday,
        weekday_label=WEEKDAY_LABELS[row.weekday],
        start_period=row.start_period,
        end_period=row.end_period,
        period=format_period(row.start_period, row.end_period),
        start_week=row.start_week,
        end_week=row.end_week,
        week_range=format_week_range(row.start_week, row.end_week),
        location=row.location,
        student_count=student_count,
        create_time=row.create_time,
    )


def list_classes(
    db: Session,
    course_id: int | None = None,
    weekday: int | None = None,
    teacher: str | None = None,
) -> list[CourseClassResponse]:
    """教学班列表（带课程信息与选课人数），供管理页筛选展示。"""
    query = db.query(CourseClass, Course.name, Course.code).join(
        Course, CourseClass.course_id == Course.id
    )
    if course_id is not None:
        query = query.filter(CourseClass.course_id == course_id)
    if weekday is not None:
        query = query.filter(CourseClass.weekday == weekday)
    if teacher and teacher.strip():
        query = query.filter(CourseClass.teacher.ilike(f"%{teacher.strip()}%"))
    rows = query.order_by(
        CourseClass.weekday, CourseClass.start_period, CourseClass.id
    ).all()
    class_ids = [row.id for row, _, _ in rows]
    counts: dict[int, int] = {}
    if class_ids:
        count_rows = (
            db.query(StudentCourseClass.class_id, StudentCourseClass.user_id)
            .filter(StudentCourseClass.class_id.in_(class_ids))
            .all()
        )
        for class_id, _ in count_rows:
            counts[class_id] = counts.get(class_id, 0) + 1
    return [
        _class_response(row, course_name, course_code, counts.get(row.id, 0))
        for row, course_name, course_code in rows
    ]


def create_class(db: Session, data: CourseClassCreateRequest) -> CourseClassResponse:
    """新增教学班：校验课程、时间与周次范围，并拦截重复的教学班。"""
    teacher = (data.teacher or "").strip()
    location = (data.location or "").strip() or None
    _validate_class_fields(
        teacher,
        data.weekday,
        data.start_period,
        data.end_period,
        data.start_week,
        data.end_week,
        location,
    )
    course = _get_course(db, data.course_id)
    duplicate = _find_duplicate_class(
        db,
        course_id=course.id,
        teacher=teacher,
        weekday=data.weekday,
        start_period=data.start_period,
        end_period=data.end_period,
        start_week=data.start_week,
        end_week=data.end_week,
        location=location,
    )
    if duplicate is not None:
        raise BusinessException(message="相同的教学班已存在")

    row = CourseClass(
        course_id=course.id,
        teacher=teacher,
        weekday=data.weekday,
        start_period=data.start_period,
        end_period=data.end_period,
        start_week=data.start_week,
        end_week=data.end_week,
        location=location,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return _class_response(row, course.name, course.code, 0)


def update_class(
    db: Session, class_id: int, data: CourseClassUpdateRequest
) -> CourseClassResponse:
    """更新教学班：只改传入字段，合并后整体重新校验。"""
    row = _get_class(db, class_id)
    payload = {
        key: value
        for key, value in data.model_dump(exclude_unset=True).items()
        if value is not None or key == "location"
    }
    if "teacher" in payload:
        payload["teacher"] = payload["teacher"].strip()
    if "location" in payload:
        payload["location"] = (payload["location"] or "").strip() or None

    merged = {
        "course_id": payload.get("course_id", row.course_id),
        "teacher": payload.get("teacher", row.teacher),
        "weekday": payload.get("weekday", row.weekday),
        "start_period": payload.get("start_period", row.start_period),
        "end_period": payload.get("end_period", row.end_period),
        "start_week": payload.get("start_week", row.start_week),
        "end_week": payload.get("end_week", row.end_week),
        "location": payload.get("location", row.location),
    }
    _validate_class_fields(
        merged["teacher"],
        merged["weekday"],
        merged["start_period"],
        merged["end_period"],
        merged["start_week"],
        merged["end_week"],
        merged["location"],
    )
    course = _get_course(db, merged["course_id"])
    duplicate = _find_duplicate_class(
        db, exclude_id=class_id, **merged
    )
    if duplicate is not None:
        raise BusinessException(message="相同的教学班已存在")

    for field in _CLASS_FIELDS:
        setattr(row, field, merged[field])
    db.commit()
    db.refresh(row)
    student_count = (
        db.query(StudentCourseClass)
        .filter(StudentCourseClass.class_id == row.id)
        .count()
    )
    return _class_response(row, course.name, course.code, student_count)


def delete_class(db: Session, class_id: int) -> None:
    """删除教学班，同时清理选课关系。"""
    row = _get_class(db, class_id)
    db.query(StudentCourseClass).filter(
        StudentCourseClass.class_id == class_id
    ).delete(synchronize_session=False)
    db.delete(row)
    db.commit()


# ---------------------------------------------------------------- 教学班学生


def list_class_students(db: Session, class_id: int) -> list[StudentBrief]:
    _get_class(db, class_id)
    rows = (
        db.query(User)
        .join(StudentCourseClass, StudentCourseClass.user_id == User.id)
        .filter(StudentCourseClass.class_id == class_id)
        .order_by(User.id.asc())
        .all()
    )
    return [StudentBrief(id=u.id, username=u.username, name=u.name) for u in rows]


def set_class_students(
    db: Session, class_id: int, user_ids: list[int]
) -> list[StudentBrief]:
    """全量设置教学班学生名单：只允许学生账号，重复 ID 自动去重。"""
    _get_class(db, class_id)
    ids = list(dict.fromkeys(user_ids or []))
    if ids:
        users = db.query(User).filter(User.id.in_(ids)).all()
        found = {user.id: user for user in users}
        missing = [uid for uid in ids if uid not in found]
        if missing:
            raise BusinessException(message=f"用户不存在：{missing[0]}")
        if any(user.role != "student" for user in users):
            raise BusinessException(message="只能将学生加入教学班")

    existing = {
        row.user_id: row
        for row in db.query(StudentCourseClass)
        .filter(StudentCourseClass.class_id == class_id)
        .all()
    }
    wanted = set(ids)
    for user_id, row in existing.items():
        if user_id not in wanted:
            db.delete(row)
    for user_id in ids:
        if user_id not in existing:
            db.add(StudentCourseClass(user_id=user_id, class_id=class_id))
    db.commit()
    return list_class_students(db, class_id)


# ---------------------------------------------------------------- 按周次展开查询


def _expanded_rows(
    db: Session,
    user_id: int | None,
    start_date: date,
    end_date: date,
) -> list[ScheduleItemResponse]:
    """把日期区间内命中的教学班按天展开成具体课程。

    教学班记录的是「星期 + 节次 + 起止周」，这里先筛出与区间教学周有交集的
    教学班，再逐天检查星期与周次，命中则生成一条展开后的课表项。
    """
    start_week = week_no_of(start_date)
    end_week = week_no_of(end_date)
    query = (
        db.query(
            CourseClass,
            Course.name,
            StudentCourseClass.user_id,
            User.username,
            User.name,
        )
        .join(Course, CourseClass.course_id == Course.id)
        .join(StudentCourseClass, StudentCourseClass.class_id == CourseClass.id)
        .join(User, User.id == StudentCourseClass.user_id)
        .filter(
            CourseClass.start_week <= end_week,
            CourseClass.end_week >= start_week,
        )
    )
    if user_id is not None:
        query = query.filter(StudentCourseClass.user_id == user_id)

    items: list[ScheduleItemResponse] = []
    for course_class, course_name, uid, username, user_name in query.all():
        for offset in range((end_date - start_date).days + 1):
            day = start_date + timedelta(days=offset)
            if day.isoweekday() != course_class.weekday:
                continue
            week_no = week_no_of(day)
            if not (course_class.start_week <= week_no <= course_class.end_week):
                continue
            items.append(
                ScheduleItemResponse(
                    id=course_class.id,
                    class_id=course_class.id,
                    user_id=uid,
                    username=username,
                    user_name=user_name,
                    date=day,
                    weekday=course_class.weekday,
                    weekday_label=WEEKDAY_LABELS[course_class.weekday],
                    week_no=week_no,
                    period=format_period(
                        course_class.start_period, course_class.end_period
                    ),
                    start_period=course_class.start_period,
                    end_period=course_class.end_period,
                    course_id=course_class.course_id,
                    course_name=course_name,
                    teacher=course_class.teacher,
                    location=course_class.location,
                )
            )
    items.sort(key=lambda item: (item.date, item.start_period, item.user_id, item.course_name))
    return items


def list_page_schedules(
    db: Session,
    user_id: int | None = None,
    class_date: date | None = None,
    week: int | None = None,
    page: int = 1,
    page_size: int = 10,
) -> PageResponse:
    """分页查询展开后的课表：指定日期看当天，指定周次看整周，都不传看当前周。"""
    start, end = resolve_schedule_range(class_date, week)
    items = _expanded_rows(db, user_id, start, end)
    total = len(items)
    page_items = items[(page - 1) * page_size : page * page_size]
    return PageResponse(list=page_items, total=total)


def list_schedules_as_dict(
    db: Session,
    user_id: int | None = None,
    date_str: str | None = None,  # YYYY-MM-DD
) -> list[dict]:
    """MCP 工具使用：按日期展开（不传返回本周）并返回字典列表。"""
    date_text = (date_str or "").strip()
    try:
        class_date = date.fromisoformat(date_text) if date_text else None
    except ValueError as exc:
        raise BusinessException(message="日期格式应为 YYYY-MM-DD") from exc
    start, end = resolve_schedule_range(class_date, None)
    items = _expanded_rows(db, user_id, start, end)
    return [
        {
            "date": item.date.isoformat(),
            "weekday": item.weekday,
            "weekday_label": item.weekday_label,
            "week_no": item.week_no,
            "period": item.period,
            "start_period": item.start_period,
            "end_period": item.end_period,
            "course_id": item.course_id,
            "course_name": item.course_name,
            "teacher": item.teacher,
            "location": item.location,
        }
        for item in items
    ]


# ---------------------------------------------------------------- Excel 课表导入

IMPORT_HEADERS = [
    "用户名",
    "课程代码",
    "课程名称",
    "任课教师",
    "星期",
    "开始节次",
    "结束节次",
    "起始周",
    "结束周",
    "地点",
]

# 表头别名 -> 字段名；同时支持课程代码或课程名称两种写法
_HEADER_ALIASES = {
    "用户名": "username",
    "学号": "username",
    "账号": "username",
    "课程代码": "course_code",
    "课程编码": "course_code",
    "课程名称": "course_name",
    "课程名": "course_name",
    "任课教师": "teacher",
    "教师": "teacher",
    "星期": "weekday",
    "开始节次": "start_period",
    "结束节次": "end_period",
    "起始周": "start_week",
    "结束周": "end_week",
    "地点": "location",
    "上课地点": "location",
}

_IMPORT_FIELD_LABELS = {
    "username": "用户名",
    "teacher": "任课教师",
    "weekday": "星期",
    "start_period": "开始节次",
    "end_period": "结束节次",
    "start_week": "起始周",
    "end_week": "结束周",
}

_REQUIRED_IMPORT_FIELDS = (
    "username",
    "teacher",
    "weekday",
    "start_period",
    "end_period",
    "start_week",
    "end_week",
)

_WEEKDAY_TEXT = {
    "一": 1,
    "二": 2,
    "三": 3,
    "四": 4,
    "五": 5,
    "六": 6,
    "日": 7,
    "天": 7,
}

_WEEKDAY_ENGLISH = {
    "mon": 1,
    "tue": 2,
    "wed": 3,
    "thu": 4,
    "fri": 5,
    "sat": 6,
    "sun": 7,
}


def _cell_text(value) -> str:
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).strip()


def _cell_int(value, label: str) -> int:
    if isinstance(value, bool):
        raise BusinessException(message=f"{label}应为整数")
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        if value.is_integer():
            return int(value)
        raise BusinessException(message=f"{label}应为整数：{value}")
    text = _cell_text(value)
    if not text:
        raise BusinessException(message=f"{label}不能为空")
    try:
        return int(text)
    except ValueError:
        raise BusinessException(message=f"{label}应为整数：{text}") from None


def _parse_weekday(value) -> int:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        number = _cell_int(value, "星期")
        if 1 <= number <= 7:
            return number
        raise BusinessException(message="星期应为 1-7（周一到周日）")
    text = _cell_text(value)
    if not text:
        raise BusinessException(message="星期不能为空")
    if text.isdigit():
        number = int(text)
        if 1 <= number <= 7:
            return number
        raise BusinessException(message="星期应为 1-7（周一到周日）")
    compact = text.replace("星期", "").replace("周", "").replace("礼拜", "").strip()
    if compact in _WEEKDAY_TEXT:
        return _WEEKDAY_TEXT[compact]
    english = text.lower()[:3]
    if english in _WEEKDAY_ENGLISH:
        return _WEEKDAY_ENGLISH[english]
    raise BusinessException(message=f"无法识别星期：{text}（应为 1-7 或 周一至周日）")


def _build_header_mapping(header_row) -> dict[int, str]:
    mapping: dict[int, str] = {}
    for index, cell in enumerate(header_row):
        field = _HEADER_ALIASES.get(_cell_text(cell))
        if field and field not in mapping.values():
            mapping[index] = field
    return mapping


def _ensure_import_headers(mapping: dict[int, str]) -> None:
    fields = set(mapping.values())
    missing: list[str] = []
    if "course_code" not in fields and "course_name" not in fields:
        missing.append("课程代码/课程名称")
    for field in _REQUIRED_IMPORT_FIELDS:
        if field not in fields:
            missing.append(_IMPORT_FIELD_LABELS[field])
    if missing:
        raise BusinessException(
            message=f"Excel 缺少列：{'、'.join(missing)}，请使用模板填写"
        )


def _read_excel_rows(content: bytes) -> list[tuple[int, dict]]:
    workbook = None
    try:
        try:
            workbook = load_workbook(
                BytesIO(content), read_only=True, data_only=True
            )
        except Exception as exc:
            raise BusinessException(
                message="无法解析 Excel 文件，请使用模板重新填写"
            ) from exc
        sheet = workbook.active
        if sheet is None:
            raise BusinessException(message="Excel 中没有工作表")
        mapping: dict[int, str] | None = None
        header_seen = False
        data_rows: list[tuple[int, dict]] = []
        for row_no, row in enumerate(sheet.iter_rows(values_only=True), start=1):
            if not header_seen:
                if any(_cell_text(cell) for cell in row):
                    mapping = _build_header_mapping(row)
                    _ensure_import_headers(mapping)
                    header_seen = True
                continue
            if not any(_cell_text(cell) for cell in row):
                continue
            values = {
                field: (row[index] if index < len(row) else None)
                for index, field in mapping.items()
            }
            data_rows.append((row_no, values))
            if len(data_rows) > MAX_IMPORT_ROWS:
                raise BusinessException(
                    message=f"单次最多导入 {MAX_IMPORT_ROWS} 行，请拆分后分批上传"
                )
        if not header_seen:
            raise BusinessException(message="Excel 中没有内容，请使用模板填写")
        if not data_rows:
            raise BusinessException(message="Excel 中没有可导入的数据行")
        return data_rows
    finally:
        if workbook is not None:
            try:
                workbook.close()
            except Exception:
                pass


def import_classes_from_excel(
    db: Session, filename: str | None, content: bytes
) -> ImportResultResponse:
    """Excel 课表导入：逐行校验，合法行入库并返回错误行报告。

    每行表示「一位学生选上一个教学班」：按完整字段查找或新建教学班，
    再建立选课关系；校验失败的行不入库，只记录行号与原因，不影响其他合法行。
    """
    if not (filename or "").lower().endswith(".xlsx"):
        raise BusinessException(message="仅支持 .xlsx 格式的 Excel 文件")
    if not content:
        raise BusinessException(message="上传的文件为空")
    if len(content) > MAX_IMPORT_FILE_SIZE:
        raise BusinessException(message="Excel 文件不能超过 5MB")

    data_rows = _read_excel_rows(content)

    success_rows = 0
    created_classes = 0
    created_enrollments = 0
    errors: list[ImportErrorRow] = []
    user_cache: dict[str, User | None] = {}
    course_code_cache: dict[str, Course | None] = {}
    course_name_cache: dict[str, Course | None] = {}
    class_cache: dict[tuple, CourseClass] = {}
    seen_enrollments: set[tuple[int, int]] = set()

    try:
        for row_no, values in data_rows:
            try:
                username = _cell_text(values.get("username"))
                if not username:
                    raise BusinessException(message="用户名不能为空")
                if username not in user_cache:
                    user_cache[username] = (
                        db.query(User).filter(User.username == username).first()
                    )
                user = user_cache[username]
                if user is None:
                    raise BusinessException(message=f"用户不存在：{username}")
                if user.role != "student":
                    raise BusinessException(message=f"只能为学生导入课表：{username}")

                course_code = _cell_text(values.get("course_code"))
                course_name_input = _cell_text(values.get("course_name"))
                course: Course | None = None
                if course_code:
                    if course_code not in course_code_cache:
                        course_code_cache[course_code] = (
                            db.query(Course)
                            .filter(Course.code == course_code)
                            .first()
                        )
                    course = course_code_cache[course_code]
                    if course is None:
                        raise BusinessException(message=f"课程代码不存在：{course_code}")
                    if course_name_input and course.name != course_name_input:
                        raise BusinessException(
                            message=f"课程名称与课程代码不匹配：{course_code} 对应「{course.name}」"
                        )
                elif course_name_input:
                    if course_name_input not in course_name_cache:
                        course_name_cache[course_name_input] = (
                            db.query(Course)
                            .filter(Course.name == course_name_input)
                            .first()
                        )
                    course = course_name_cache[course_name_input]
                    if course is None:
                        raise BusinessException(
                            message=f"课程不存在：{course_name_input}"
                        )
                else:
                    raise BusinessException(message="课程代码和课程名称不能同时为空")

                teacher = _cell_text(values.get("teacher"))
                weekday = _parse_weekday(values.get("weekday"))
                start_period = _cell_int(values.get("start_period"), "开始节次")
                end_period = _cell_int(values.get("end_period"), "结束节次")
                start_week = _cell_int(values.get("start_week"), "起始周")
                end_week = _cell_int(values.get("end_week"), "结束周")
                location = _cell_text(values.get("location")) or None
                _validate_class_fields(
                    teacher,
                    weekday,
                    start_period,
                    end_period,
                    start_week,
                    end_week,
                    location,
                )

                key = (
                    course.id,
                    teacher,
                    weekday,
                    start_period,
                    end_period,
                    start_week,
                    end_week,
                    location,
                )
                class_row = class_cache.get(key)
                if class_row is None:
                    class_row = _find_duplicate_class(
                        db,
                        course_id=course.id,
                        teacher=teacher,
                        weekday=weekday,
                        start_period=start_period,
                        end_period=end_period,
                        start_week=start_week,
                        end_week=end_week,
                        location=location,
                    )
                    if class_row is None:
                        class_row = CourseClass(
                            course_id=course.id,
                            teacher=teacher,
                            weekday=weekday,
                            start_period=start_period,
                            end_period=end_period,
                            start_week=start_week,
                            end_week=end_week,
                            location=location,
                        )
                        db.add(class_row)
                        db.flush()
                        created_classes += 1
                    class_cache[key] = class_row

                enroll_key = (user.id, class_row.id)
                if enroll_key not in seen_enrollments:
                    exists = (
                        db.query(StudentCourseClass)
                        .filter(
                            StudentCourseClass.user_id == user.id,
                            StudentCourseClass.class_id == class_row.id,
                        )
                        .first()
                    )
                    if exists is None:
                        db.add(
                            StudentCourseClass(
                                user_id=user.id, class_id=class_row.id
                            )
                        )
                        db.flush()
                        created_enrollments += 1
                    seen_enrollments.add(enroll_key)
                success_rows += 1
            except BusinessException as exc:
                errors.append(ImportErrorRow(row=row_no, message=exc.message))

        db.commit()
    except BusinessException:
        db.rollback()
        raise
    except Exception as exc:
        db.rollback()
        logger.exception("导入 Excel 课表失败")
        raise BusinessException(message="导入失败，请检查文件内容后重试") from exc

    return ImportResultResponse(
        total_rows=len(data_rows),
        success_rows=success_rows,
        failed_rows=len(errors),
        created_classes=created_classes,
        created_enrollments=created_enrollments,
        errors=errors,
    )


def build_import_template() -> bytes:
    """生成 Excel 导入模板（含表头、示例行与列宽）。"""
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "课表导入"
    sheet.append(IMPORT_HEADERS)
    for cell in sheet[1]:
        cell.font = Font(bold=True)
    sheet.append(
        ["aaa", "CS101", "数据库原理", "张老师", "周二", 1, 2, 1, 16, "实验楼A301"]
    )
    sheet.append(
        ["bbb", "CS102", "数据结构", "李老师", "周三", 3, 4, 1, 16, "教学楼B205"]
    )
    widths = [14, 12, 16, 12, 8, 10, 10, 8, 8, 16]
    for index, width in enumerate(widths, start=1):
        sheet.column_dimensions[get_column_letter(index)].width = width
    buffer = BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()
