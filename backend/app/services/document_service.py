"""知识库文档的保存、读取、删除与重新入库。"""

import logging
import os
import shutil
import time
import uuid
from pathlib import Path

from fastapi import UploadFile
from sqlalchemy.orm import Session

from app.common.exceptions import BusinessException
from app.config import (
    KB_ALLOWED_EXTENSIONS,
    KB_DIR,
    MAX_FILE_SIZE,
)
from app.models.kb_document import KbDocument
from app.schemas.document import DocumentPreviewResponse
from app.services import rag_service

logger = logging.getLogger(__name__)


def document_path(rel_path: str) -> Path:
    """把库里的相对路径还原成磁盘绝对路径。"""
    return KB_DIR / rel_path


def list_documents(db: Session) -> list[KbDocument]:
    """按上传时间倒序列出全部文档。"""
    return db.query(KbDocument).order_by(KbDocument.id.desc()).all()


def get_document(db: Session, doc_id: int) -> KbDocument:
    """按 ID 取一份文档，不存在时给业务错误。"""
    row = db.query(KbDocument).filter(KbDocument.id == doc_id).first()
    if not row:
        raise BusinessException(message="文档不存在")
    return row


def _disk_name(ext: str) -> str:
    """生成不会重名的磁盘文件名。"""
    return f"{int(time.time() * 1000)}_{uuid.uuid4().hex[:8]}{ext}"


def upload_documents(db: Session, files: list[UploadFile]) -> list[KbDocument]:
    """保存上传的文件并立即入库。

    整批要么全部成功，要么全部回滚：任一文件校验或入库失败时，
    已落盘的文件与已写入的向量都会被清理，避免出现「列表里有、检索不到」。
    """
    if not files:
        raise BusinessException(message="请选择要上传的文件")

    saved_paths: list[Path] = []
    rows: list[KbDocument] = []
    names: set[str] = set()

    try:
        for upload in files:
            original_name = os.path.basename(upload.filename or "").strip()
            if not original_name:
                raise BusinessException(message="文件名不能为空")

            ext = Path(original_name).suffix.lower()
            if ext not in KB_ALLOWED_EXTENSIONS:
                raise BusinessException(
                    message=f"暂不支持的文件类型：{original_name}，"
                    f"只支持 {'、'.join(sorted(KB_ALLOWED_EXTENSIONS))}"
                )
            if original_name in names:
                raise BusinessException(message=f"本批文件里有重名：{original_name}")
            names.add(original_name)

            exists = (
                db.query(KbDocument)
                .filter(KbDocument.original_name == original_name)
                .first()
            )
            if exists:
                raise BusinessException(message=f"已存在同名文档：{original_name}")

            disk_name = _disk_name(ext)
            path = KB_DIR / disk_name
            with open(path, "wb") as target:
                shutil.copyfileobj(upload.file, target)
            saved_paths.append(path)

            size = path.stat().st_size
            if size == 0:
                raise BusinessException(message=f"文件不能为空：{original_name}")
            if size > MAX_FILE_SIZE:
                raise BusinessException(
                    message=f"文件不能超过 {MAX_FILE_SIZE // 1024 // 1024}MB："
                    f"{original_name}"
                )

            row = KbDocument(
                original_name=original_name,
                disk_name=disk_name,
                rel_path=disk_name,
                size=size,
                ext=ext,
                ingested=False,
            )
            db.add(row)
            rows.append(row)

        # 先落库拿到 ID，向量片段的 ID 里需要用到文档 ID
        db.flush()

        for row in rows:
            try:
                rag_service.ingest_kb_file(
                    document_path(row.rel_path), row.original_name, row.id
                )
            except BusinessException as exc:
                raise BusinessException(
                    message=f"{row.original_name} 入库失败：{exc.message}"
                ) from exc
            row.ingested = True

        db.commit()
        for row in rows:
            db.refresh(row)
        return rows
    except Exception:
        db.rollback()
        for path in saved_paths:
            try:
                path.unlink(missing_ok=True)
            except OSError:
                logger.warning("清理临时文件失败：%s", path)
        raise


def reingest_document(db: Session, doc_id: int) -> KbDocument:
    """对已存在的文档重新切块入库（改了分块参数或换向量模型时使用）。"""
    row = get_document(db, doc_id)
    try:
        rag_service.ingest_kb_file(
            document_path(row.rel_path), row.original_name, row.id
        )
    except BusinessException as exc:
        raise BusinessException(
            message=f"{row.original_name} 重新入库失败：{exc.message}"
        ) from exc
    row.ingested = True
    db.commit()
    db.refresh(row)
    return row


def delete_document(db: Session, doc_id: int) -> None:
    """删除文档：先清理向量，再删记录与磁盘文件。"""
    row = get_document(db, doc_id)
    try:
        rag_service.delete_by_doc_id(row.id)
    except Exception:
        # 向量服务暂时不可用不应阻塞删除；残留片段会在下次重建集合时清掉
        logger.warning("删除向量失败，继续删除文档记录：doc_id=%s", doc_id)

    path = document_path(row.rel_path)
    if path.is_file():
        try:
            path.unlink()
        except OSError:
            logger.warning("删除磁盘文件失败：%s", path)

    db.delete(row)
    db.commit()


def preview_document(db: Session, doc_id: int) -> DocumentPreviewResponse:
    """读取文档正文，用于管理员在页面上核对内容。"""
    row = get_document(db, doc_id)
    text = rag_service.extract_document_text(document_path(row.rel_path))
    return DocumentPreviewResponse(
        id=row.id,
        original_name=row.original_name,
        ext=row.ext,
        text=text,
        char_count=len(text),
    )
