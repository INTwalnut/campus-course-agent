"""知识库文档的保存、读取、删除与重新入库。"""

import logging
import os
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
from app.models.course import Course
from app.models.kb_document import KbDocument
from app.models.vector_cleanup_task import VectorCleanupTask
from app.schemas.document import DocumentPreviewResponse
from app.services import rag_service

logger = logging.getLogger(__name__)

# 分块写盘的大小：避免一次性把大文件读进内存
COPY_CHUNK_SIZE = 1024 * 1024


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


def _upload_size(upload: UploadFile) -> int:
    """不落盘量出上传文件大小：跳到末尾取位置后再回到开头。"""
    upload.file.seek(0, os.SEEK_END)
    size = upload.file.tell()
    upload.file.seek(0)
    return size


def _save_upload(upload: UploadFile, path: Path, original_name: str) -> int:
    """分块写盘并实时累计大小；超过上限立即中止（外层负责清理半成品文件）。"""
    written = 0
    with open(path, "wb") as target:
        while True:
            chunk = upload.file.read(COPY_CHUNK_SIZE)
            if not chunk:
                break
            written += len(chunk)
            if written > MAX_FILE_SIZE:
                raise BusinessException(
                    message=f"文件不能超过 {MAX_FILE_SIZE // 1024 // 1024}MB："
                    f"{original_name}"
                )
            target.write(chunk)
    return written


def _clear_cleanup_task(db: Session, doc_id: int) -> None:
    """向量已确认清理（或重新入库）后，删掉对应的待清理任务。"""
    db.query(VectorCleanupTask).filter(VectorCleanupTask.doc_id == doc_id).delete()


def _record_cleanup_task(db: Session, row: KbDocument, error: Exception) -> None:
    """登记待清理任务；同一 doc_id 重复失败时累加次数并刷新失败原因。"""
    task = (
        db.query(VectorCleanupTask)
        .filter(VectorCleanupTask.doc_id == row.id)
        .first()
    )
    if task is None:
        task = VectorCleanupTask(
            doc_id=row.id, original_name=row.original_name, attempts=0
        )
        db.add(task)
    task.attempts += 1
    task.last_error = str(error)[:500]


def _validate_course(db: Session, course_id: int | None) -> int | None:
    """校验上传时选择的课程存在；不绑定课程时返回 None（通用资料）。"""
    if course_id is None:
        return None
    course = db.query(Course).filter(Course.id == course_id).first()
    if not course:
        raise BusinessException(message="所选课程不存在，请刷新后重试")
    return course.id


def upload_documents(
    db: Session, files: list[UploadFile], course_id: int | None = None
) -> list[KbDocument]:
    """保存上传的文件并立即入库。

    整批要么全部成功，要么全部回滚：任一文件校验或入库失败时，
    已写入的向量逐个 delete_by_doc_id 补偿，已落盘的文件与数据库记录一并清理，
    避免出现「列表里有、检索不到」或「列表里没有、向量还在」。
    course_id 用于把整批资料绑定到某门课程（写入向量元数据），为空表示通用资料。
    """
    if not files:
        raise BusinessException(message="请选择要上传的文件")
    course_id = _validate_course(db, course_id)

    saved_paths: list[Path] = []
    ingested_doc_ids: list[int] = []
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

            # 先 seek 量大小再落盘：空文件或超限文件不会在磁盘留下半成品
            size = _upload_size(upload)
            if size == 0:
                raise BusinessException(message=f"文件不能为空：{original_name}")
            if size > MAX_FILE_SIZE:
                raise BusinessException(
                    message=f"文件不能超过 {MAX_FILE_SIZE // 1024 // 1024}MB："
                    f"{original_name}"
                )

            disk_name = _disk_name(ext)
            path = KB_DIR / disk_name
            saved_paths.append(path)  # 先登记，写盘中途失败也能被清理
            written = _save_upload(upload, path, original_name)

            row = KbDocument(
                original_name=original_name,
                disk_name=disk_name,
                rel_path=disk_name,
                size=written,
                ext=ext,
                ingested=False,
                course_id=course_id,
            )
            db.add(row)
            rows.append(row)

        # 先落库拿到 ID，向量片段的 ID 里需要用到文档 ID
        db.flush()

        for row in rows:
            try:
                rag_service.ingest_kb_file(
                    document_path(row.rel_path),
                    row.original_name,
                    row.id,
                    course_id=row.course_id,
                )
            except BusinessException as exc:
                raise BusinessException(
                    message=f"{row.original_name} 入库失败：{exc.message}"
                ) from exc
            row.ingested = True
            ingested_doc_ids.append(row.id)

        db.commit()
        for row in rows:
            db.refresh(row)
        return rows
    except Exception:
        db.rollback()
        # 补偿：已写入的向量逐个删除；补偿本身失败只记日志，不覆盖原始异常
        for doc_id in ingested_doc_ids:
            try:
                rag_service.delete_by_doc_id(doc_id)
            except Exception:
                logger.warning(
                    "回滚补偿删除向量失败：doc_id=%s", doc_id, exc_info=True
                )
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
            document_path(row.rel_path),
            row.original_name,
            row.id,
            course_id=row.course_id,
        )
    except BusinessException as exc:
        raise BusinessException(
            message=f"{row.original_name} 重新入库失败：{exc.message}"
        ) from exc
    row.ingested = True
    _clear_cleanup_task(db, row.id)
    db.commit()
    db.refresh(row)
    return row


def delete_document(db: Session, doc_id: int) -> None:
    """删除文档：先清理向量，再删记录与磁盘文件。

    向量清理失败时保留记录与磁盘文件，把 ingested 置为 False 并登记待清理任务，
    管理员稍后再次删除即可重试；重试成功后待清理任务一并删除。
    """
    row = get_document(db, doc_id)
    try:
        rag_service.delete_by_doc_id(row.id)
    except Exception as exc:
        logger.warning(
            "删除向量失败，文档标记为待清理：doc_id=%s", doc_id, exc_info=True
        )
        row.ingested = False
        _record_cleanup_task(db, row, exc)
        db.commit()
        raise BusinessException(
            message="向量库暂不可用，文档已标记为待清理，请稍后重试删除"
        ) from exc

    _clear_cleanup_task(db, row.id)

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
