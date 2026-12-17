from datetime import date

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.common.response import Response
from app.database import get_db
from app.dependencies.auth import get_current_user
from app.models.user import User
from app.services import schedule_service

router = APIRouter(prefix="/schedules", tags=["课表查询接口"])


@router.get("")
def list_page_schedules(
    user_id: int | None = Query(default=None, description="按用户筛选（仅管理员使用）"),
    date: date | None = Query(default=None, description="查询某一天，格式：YYYY-MM-DD"),
    week: int | None = Query(
        default=None, ge=1, description="按教学周查询整周（如 16）；与 date 都不传时返回当前周"
    ),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=10, ge=1, le=100),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """查询展开后的课表：教学班按周次规则展开为具体日期的课程。

    学生只能查自己的课表；管理员不传 user_id 时查看所有学生当前周的课表。
    """
    if current_user.role != "admin":
        user_id = current_user.id
    data = schedule_service.list_page_schedules(
        db, user_id, date, week, page, page_size
    )
    return Response.success(data=data)
