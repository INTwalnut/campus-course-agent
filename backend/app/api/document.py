from typing import Annotated

from fastapi import APIRouter, Depends, File, UploadFile
from sqlalchemy.orm import Session

from app.common.response import Response
from app.database import get_db
from app.dependencies.auth import get_current_admin
from app.models.user import User
from app.schemas.document import KbDocumentResponse
from app.services import document_service

router = APIRouter(prefix="/documents", tags=["知识库文档"])


@router.get("")
def list_documents(
    _admin: Annotated[User, Depends(get_current_admin)],
    db: Session = Depends(get_db),
):
    """管理员查看已上传的课程资料。"""
    rows = document_service.list_documents(db)
    data = [KbDocumentResponse.model_validate(row) for row in rows]
    return Response.success(data=data)


@router.post("")
def upload_documents(
    _admin: Annotated[User, Depends(get_current_admin)],
    files: list[UploadFile] = File(..., description="一次可上传多份资料"),
    db: Session = Depends(get_db),
):
    """批量上传课程资料，全部入库成功才返回。"""
    rows = document_service.upload_documents(db, files)
    data = [KbDocumentResponse.model_validate(row) for row in rows]
    return Response.success(message=f"已上传 {len(data)} 份资料", data=data)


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
    db: Session = Depends(get_db),
):
    """重新切块入库（改了分块参数或换向量模型后使用）。"""
    row = document_service.reingest_document(db, doc_id)
    data = KbDocumentResponse.model_validate(row)
    return Response.success(message="已重新入库", data=data)


@router.delete("/{doc_id}")
def delete_document(
    doc_id: int,
    _admin: Annotated[User, Depends(get_current_admin)],
    db: Session = Depends(get_db),
):
    """删除文档及其向量片段。"""
    document_service.delete_document(db, doc_id)
    return Response.success(message="已删除")
