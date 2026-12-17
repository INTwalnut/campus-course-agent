from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, UploadFile
from sqlalchemy.orm import Session

from app.common.response import Response
from app.database import get_db
from app.dependencies.auth import get_current_admin
from app.models.user import User
from app.schemas.document import KbDocumentResponse
from app.services import document_service, ingest_queue, ingest_service

router = APIRouter(prefix="/documents", tags=["知识库文档"])


@router.get("")
def list_documents(
    _admin: Annotated[User, Depends(get_current_admin)],
    db: Session = Depends(get_db),
):
    """管理员查看已上传的课程资料（含异步入库状态与进度）。"""
    rows = document_service.list_documents(db)
    data = [KbDocumentResponse.model_validate(row) for row in rows]
    return Response.success(data=data)


@router.post("")
def upload_documents(
    _admin: Annotated[User, Depends(get_current_admin)],
    background_tasks: BackgroundTasks,
    files: list[UploadFile] = File(..., description="一次可上传多份资料"),
    course_id: int | None = Form(default=None, description="可选，关联课程 ID"),
    db: Session = Depends(get_db),
):
    """批量上传课程资料：请求内只校验并流式落盘，立即返回待入库文档，解析与向量化在后台执行。"""
    rows = document_service.upload_documents(db, files, course_id=course_id)
    ingest_queue.enqueue(background_tasks, [row.id for row in rows])
    data = [KbDocumentResponse.model_validate(row) for row in rows]
    return Response.success(message=f"已上传 {len(data)} 份资料，正在后台入库", data=data)


@router.get("/{doc_id}")
def get_document(
    doc_id: int,
    _admin: Annotated[User, Depends(get_current_admin)],
    db: Session = Depends(get_db),
):
    """查询单份文档的入库状态（轮询用）。"""
    row = document_service.get_document(db, doc_id)
    return Response.success(data=KbDocumentResponse.model_validate(row))


@router.get("/{doc_id}/preview")
def preview_document(
    doc_id: int,
    _admin: Annotated[User, Depends(get_current_admin)],
    db: Session = Depends(get_db),
):
    """预览文档提取出的纯文本。"""
    data = document_service.preview_document(db, doc_id)
    return Response.success(data=data)


@router.post("/{doc_id}/reingest")
def reingest_document(
    doc_id: int,
    _admin: Annotated[User, Depends(get_current_admin)],
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
):
    """重新切块入库（异步，改了分块参数或换向量模型后使用）；入库中的文档不重复入队。"""
    row, queued = ingest_service.request_reingest(db, doc_id)
    if queued:
        ingest_queue.enqueue(background_tasks, [row.id])
    message = "已提交重新入库" if queued else "文档正在入库中，无需重复提交"
    return Response.success(message=message, data=KbDocumentResponse.model_validate(row))


@router.delete("/{doc_id}")
def delete_document(
    doc_id: int,
    _admin: Annotated[User, Depends(get_current_admin)],
    db: Session = Depends(get_db),
):
    """删除文档及其向量片段。"""
    document_service.delete_document(db, doc_id)
    return Response.success(message="已删除")
