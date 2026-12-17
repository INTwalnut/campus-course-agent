from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session
from app.common.response import Response
from app.database import get_db
from app.dependencies.auth import get_current_user
from app.models.user import User
from app.schemas.study_plan import (
    PlanProposalResponse,
    StudyPlanCreateRequest,
    StudyPlanResponse,
)
from app.services import study_plan_service

router = APIRouter(prefix="/study-plans", tags=["学习计划相关的API接口"])


@router.get("")
def get_my_page_plans(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=10, ge=1, le=100),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    data = study_plan_service.list_page_plans(db, current_user, page, page_size)
    return Response.success(data=data)


@router.post("")
def create_plan(
    data: StudyPlanCreateRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    row = study_plan_service.create_study_plan(db, current_user, data)
    return Response.success(data=row)


@router.post("/proposals/{proposal_id}/confirm")
def confirm_plan_proposal(
    proposal_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """用户确认保存 Agent 生成的待确认计划：确认后才真正写入学习计划"""
    row = study_plan_service.confirm_proposal(db, current_user.id, proposal_id)
    return Response.success(data=StudyPlanResponse.model_validate(row))


@router.post("/proposals/{proposal_id}/cancel")
def cancel_plan_proposal(
    proposal_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """用户取消待确认计划：已保存的计划不能取消"""
    row = study_plan_service.cancel_proposal(db, current_user.id, proposal_id)
    return Response.success(data=PlanProposalResponse.model_validate(row))


@router.delete("/{plan_id}")
def delete_plan(
    plan_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    study_plan_service.delete_study_plan(db, current_user, plan_id)
    return Response.success()
