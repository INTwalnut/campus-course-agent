from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.common.exceptions import BusinessException
from app.common.response import PageResponse
from app.models.plan_proposal import PlanProposal
from app.models.study_plan import StudyPlan
from app.models.user import User
from app.schemas.study_plan import StudyPlanCreateRequest, StudyPlanResponse
from app.config import STUDY_PLAN_MAX_LENGTH

# 待确认计划提案的状态
PROPOSAL_PENDING = "pending"
PROPOSAL_CONFIRMED = "confirmed"
PROPOSAL_CANCELLED = "cancelled"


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


def _validate_content(content: str) -> str:
    """校验计划正文，返回去掉首尾空白后的文本。"""
    text = (content or "").strip()
    if not text:
        raise BusinessException(message="学习计划内容不能为空")
    if len(text) > STUDY_PLAN_MAX_LENGTH:
        raise BusinessException(message=f"计划内容不能超过{STUDY_PLAN_MAX_LENGTH}字")
    return text


def create_plan_for_turn(
    db: Session, user_id: int, content: str, turn_id: str
) -> StudyPlan:
    """保存学习计划：同一轮对话最多落一条。

    turn_id 由后端在每轮对话开始前生成并随工具请求传入。应用层先查一次
    给出友好提示；并发下两个请求可能同时通过检查，此时由 (user_id, turn_id)
    唯一约束兜底：后提交的事务会抛 IntegrityError，回滚后回查并按同样的
    业务结果返回，不会落两条，也不会把数据库异常抛成 500。
    """
    text = _validate_content(content)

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
    db: Session, user_id: int, content: str, turn_id: str
) -> PlanProposal:
    """MCP 工具生成待确认计划：只写 plan_proposals，不写 study_plans。

    模型只有提案权，用户确认后才会落库；同一轮对话最多一条提案，
    模型重复调用时返回同一条（唯一约束兜底并发）。
    """
    text = _validate_content(content)

    existing = _find_proposal_by_turn(db, user_id, turn_id)
    if existing is not None:
        return existing

    row = PlanProposal(
        user_id=user_id,
        turn_id=turn_id,
        content=text,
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
    """用户确认后落库：同一提案重复确认返回同一条计划。"""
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
                db, user_id, proposal.content, proposal.turn_id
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
