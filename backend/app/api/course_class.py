from io import BytesIO

from fastapi import APIRouter, Depends, File, Query, UploadFile
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from app.common.response import Response
from app.database import get_db
from app.dependencies.auth import get_current_admin
from app.models.user import User
from app.schemas.schedule import (
    ClassStudentsUpdateRequest,
    CourseClassCreateRequest,
    CourseClassUpdateRequest,
)
from app.services import schedule_service

router = APIRouter(prefix="/course-classes", tags=["教学班管理接口"])


@router.get("")
def list_classes(
    course_id: int | None = Query(default=None, description="按课程筛选"),
    weekday: int | None = Query(default=None, ge=1, le=7, description="按星期筛选"),
    teacher: str | None = Query(default=None, description="按任课教师模糊筛选"),
    _: User = Depends(get_current_admin),
    db: Session = Depends(get_db),
):
    data = schedule_service.list_classes(db, course_id, weekday, teacher)
    return Response.success(data=data)


@router.post("")
def create_class(
    data: CourseClassCreateRequest,
    _: User = Depends(get_current_admin),
    db: Session = Depends(get_db),
):
    res = schedule_service.create_class(db, data)
    return Response.success(data=res)


@router.get("/template")
def download_import_template(
    _: User = Depends(get_current_admin),
):
    """下载 Excel 课表导入模板。"""
    content = schedule_service.build_import_template()
    return StreamingResponse(
        BytesIO(content),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={
            "Content-Disposition": 'attachment; filename="course_class_import_template.xlsx"'
        },
    )


@router.post("/import")
async def import_classes(
    file: UploadFile = File(..., description="按模板填写的 .xlsx 文件"),
    _: User = Depends(get_current_admin),
    db: Session = Depends(get_db),
):
    """Excel 课表导入：逐行校验，合法行入库，返回错误行报告。"""
    content = await file.read()
    data = schedule_service.import_classes_from_excel(db, file.filename, content)
    message = (
        f"导入完成：成功 {data.success_rows} 行，失败 {data.failed_rows} 行，"
        f"新建教学班 {data.created_classes} 个、选课 {data.created_enrollments} 条"
    )
    return Response.success(message=message, data=data)


@router.put("/{class_id}")
def update_class(
    class_id: int,
    data: CourseClassUpdateRequest,
    _: User = Depends(get_current_admin),
    db: Session = Depends(get_db),
):
    res = schedule_service.update_class(db, class_id, data)
    return Response.success(data=res)


@router.delete("/{class_id}")
def delete_class(
    class_id: int,
    _: User = Depends(get_current_admin),
    db: Session = Depends(get_db),
):
    schedule_service.delete_class(db, class_id)
    return Response.success()


@router.get("/{class_id}/students")
def list_class_students(
    class_id: int,
    _: User = Depends(get_current_admin),
    db: Session = Depends(get_db),
):
    data = schedule_service.list_class_students(db, class_id)
    return Response.success(data=data)


@router.put("/{class_id}/students")
def set_class_students(
    class_id: int,
    data: ClassStudentsUpdateRequest,
    _: User = Depends(get_current_admin),
    db: Session = Depends(get_db),
):
    """全量设置教学班学生名单（传空列表即清空）。"""
    res = schedule_service.set_class_students(db, class_id, data.user_ids)
    return Response.success(data=res)
