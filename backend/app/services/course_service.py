from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.common.exceptions import BusinessException
from app.models.course import Course
from app.schemas.course import CourseCreateRequest, CourseResponse, CourseUpdateRequest


def list_courses(db: Session, keywords: str | None = None) -> list[CourseResponse]:
    """课程的列表"""
    query = db.query(Course)
    if keywords and keywords.strip():
        kw = f"%{keywords.strip()}%"
        query = query.filter(
            or_(
                Course.name.ilike(kw),
                Course.code.ilike(kw),
                Course.description.ilike(kw),
            )
        )
    rows = query.order_by(Course.id.desc()).all()
    return [CourseResponse.model_validate(row) for row in rows]


def match_courses(db: Session, keyword: str | None) -> list[Course]:
    """按课程名称/编码关键字匹配课程，供资料检索按课程过滤使用。

    优先精确匹配课程名，其次按名称包含、编码精确/包含匹配；没有命中返回空列表。
    """
    text = (keyword or "").strip()
    if not text:
        return []
    exact = db.query(Course).filter(Course.name == text).all()
    if exact:
        return exact
    by_name = db.query(Course).filter(Course.name.contains(text, autoescape=True)).all()
    if by_name:
        return by_name
    return (
        db.query(Course)
        .filter(
            (Course.code == text) | Course.code.contains(text, autoescape=True)
        )
        .all()
    )


def create_course(db: Session, data: CourseCreateRequest) -> CourseResponse:
    """新增课程"""
    if not data.code.strip():
        raise BusinessException(message="课程编码必传")
    exist = db.query(Course).filter(Course.code == data.code.strip()).first()
    if exist:
        raise BusinessException(message="课程编码已存在")
    course = Course(
        name=data.name.strip(),
        code=data.code.strip(),
        description=(data.description or "").strip() or None,
        status=data.status if data.status in (0, 1) else 1,
    )
    db.add(course)
    db.commit()
    db.refresh(course)
    return CourseResponse.model_validate(course)


def update_course(
    db: Session, course_id: int, data: CourseUpdateRequest
) -> CourseResponse:
    """更新课程"""
    row = db.query(Course).filter(Course.id == course_id).first()
    if not row:
        raise BusinessException(message="课程不存在")
    payload = data.model_dump(exclude_none=True)
    if "name" in payload:
        payload["name"] = payload["name"].strip()
    if "code" in payload:
        code = payload["code"].strip()
        conflict = (
            db.query(Course).filter(Course.code == code, Course.id != course_id).first()
        )
        if conflict:
            raise BusinessException(message="课程编号已存在")
        payload["code"] = code
    if "description" in payload:
        payload["description"] = payload["description"].strip()

    for field, value in payload.items():
        setattr(row, field, value)

    db.commit()
    db.refresh(row)
    return CourseResponse.model_validate(row)


def delete_course(db: Session, course_id: int) -> None:
    """删除课程"""
    row = db.query(Course).filter(Course.id == course_id).first()
    if not row:
        raise BusinessException(message="课程不存在")
    db.delete(row)
    db.commit()
