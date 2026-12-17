from datetime import date

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.common.response import Response
from app.database import get_db
from app.dependencies.auth import get_current_user
from app.models.user import User
from app.schemas.study_plan import (
    PlanProposalResponse,
    StudyPlanCreateRequest,
    TaskDoneRequest,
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


@router.get("/weekly-stats")
def get_weekly_stats(
    target_date: date | None = Query(
        default=None,
        alias="date",
        description="本周内任意一天，格式 YYYY-MM-DD；默认今天",
    ),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """本周（周一至周日）学习任务完成率统计。"""
    data = study_plan_service.weekly_stats(db, current_user.id, target_date)
    return Response.success(data=data)


@router.patch("/tasks/{task_id}")
def update_task_done(
    task_id: int,
    data: TaskDoneRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """勾选或取消勾选学习计划任务。"""
    row = study_plan_service.set_task_done(db, current_user.id, task_id, data.done)
    return Response.success(data=row)


@router.post("/proposals/{proposal_id}/confirm")
def confirm_plan_proposal(
    proposal_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """用户确认保存 Agent 生成的待确认计划：确认后才真正写入学习计划"""
    row = study_plan_service.confirm_proposal(db, current_user.id, proposal_id)
    return Response.success(data=study_plan_service.plan_response(db, row))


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
