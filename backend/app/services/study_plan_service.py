from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.common.exceptions import BusinessException
from app.common.response import PageResponse
from app.models.study_plan import StudyPlan
from app.models.user import User
from app.schemas.study_plan import StudyPlanCreateRequest, StudyPlanResponse
from app.config import STUDY_PLAN_MAX_LENGTH


def list_page_plans(
    db: Session, current_user: User, page: int = 1, page_size: int = 10
) -> PageResponse:
    """查询学习计划分页列表"""
    query = db.query(StudyPlan).filter(StudyPlan.user_id == current_user.id)
    total = query.count()
    rows = (
        query.order_by(StudyPlan.id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
        .all()
    )
    return PageResponse(
        list=[StudyPlanResponse.model_validate(row) for row in rows], total=total
    )


def create_study_plan(
    db: Session, current_user: User, data: StudyPlanCreateRequest
) -> StudyPlanResponse:
    """创建学习计划"""
    if not data.content:
        raise BusinessException(message="请输入学习计划内容")
    if len(data.content) > STUDY_PLAN_MAX_LENGTH:
        raise BusinessException(message=f"计划内容不能超过{STUDY_PLAN_MAX_LENGTH}")
    row = StudyPlan(user_id=current_user.id, content=data.content)
    db.add(row)
    db.commit()
    db.refresh(row)
    return StudyPlanResponse.model_validate(row)


def _find_plan_by_turn(db: Session, user_id: int, turn_id: str) -> StudyPlan | None:
    """按「用户 + 轮次」查已保存的计划。"""
    return (
        db.query(StudyPlan)
        .filter(StudyPlan.user_id == user_id, StudyPlan.turn_id == turn_id)
        .first()
    )


def create_plan_for_turn(
    db: Session, user_id: int, content: str, turn_id: str
) -> StudyPlan:
    """MCP 工具保存学习计划：同一轮对话最多落一条。

    turn_id 由后端在每轮对话开始前生成并随工具请求传入。应用层先查一次
    给出友好提示；并发下两个请求可能同时通过检查，此时由 (user_id, turn_id)
    唯一约束兜底：后提交的事务会抛 IntegrityError，回滚后回查并按同样的
    业务结果返回，不会落两条，也不会把数据库异常抛成 500。
    """
    text = (content or "").strip()
    if not text:
        raise BusinessException(message="学习计划内容不能为空")
    if len(text) > STUDY_PLAN_MAX_LENGTH:
        raise BusinessException(message=f"计划内容不能超过{STUDY_PLAN_MAX_LENGTH}字")

    if _find_plan_by_turn(db, user_id, turn_id) is not None:
        raise BusinessException(message="本轮对话已保存过学习计划，请不要重复保存")

    row = StudyPlan(user_id=user_id, content=text, turn_id=turn_id)
    db.add(row)
    try:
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


def delete_study_plan(db: Session, current_user: User, plan_id: int) -> None:
    """删除本人的学习计划"""
    row = (
        db.query(StudyPlan)
        .filter(StudyPlan.id == plan_id, StudyPlan.user_id == current_user.id)
        .first()
    )
    if not row:
        raise BusinessException(message="学习计划不存在")
    db.delete(row)
    db.commit()
