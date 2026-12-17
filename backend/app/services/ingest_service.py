"""文档异步入库与状态机。

状态流转：pending（已落库待领取）→ parsing（解析切块）→ embedding（写向量）
→ ready / failed；失败写 error_message 并把 ingested 保持为 False。
并发控制：
- 领取任务用带条件的 UPDATE（WHERE status='pending'），同一文档即使被重复投递，
  也只有一个 worker 能领取成功；
- 领取时生成 worker_token 并写入 locked_until，后续每次推进都用
  WHERE worker_token=:token 的条件更新，租约过期被回收后旧 worker 不会覆盖新结果；
- 扫描 recover_stale_documents 把租约过期的 active 任务与长时间未被消费的 pending
  任务标记为 failed，避免进程崩溃后文档永远停在中间状态。
"""

import logging
import uuid
from datetime import datetime, timedelta

from sqlalchemy.orm import Session

from app.common.exceptions import BusinessException
from app.config import KB_DIR, settings
from app.database import SessionLocal
from app.models.kb_document import KbDocument
from app.models.vector_cleanup_task import VectorCleanupTask
from app.services import rag_service

logger = logging.getLogger(__name__)

STATUS_PENDING = "pending"
STATUS_PARSING = "parsing"
STATUS_EMBEDDING = "embedding"
STATUS_READY = "ready"
STATUS_FAILED = "failed"
STATUS_SKIPPED = "skipped"

ACTIVE_STATUSES = (STATUS_PENDING, STATUS_PARSING, STATUS_EMBEDDING)

PROGRESS_PENDING = 0
PROGRESS_PARSING = 20
PROGRESS_EMBEDDING = 60
PROGRESS_READY = 100

MAX_ERROR_LENGTH = 500
ERROR_TIMEOUT = "入库任务超时中断，请重新入库"
ERROR_NOT_PICKED = "入库任务未被消费（服务重启或队列丢失），请重新入库"


def _lease_deadline(now: datetime) -> datetime:
    return now + timedelta(seconds=settings.INGEST_LEASE_SECONDS)


def claim_document(db: Session, doc_id: int, now: datetime | None = None) -> str | None:
    """尝试领取一条 pending 文档任务：成功返回 worker_token，已被领取/非 pending 返回 None。"""
    now = now or datetime.now()
    token = uuid.uuid4().hex
    updated = (
        db.query(KbDocument)
        .filter(KbDocument.id == doc_id, KbDocument.status == STATUS_PENDING)
        .update(
            {
                "status": STATUS_PARSING,
                "progress": PROGRESS_PARSING,
                "worker_token": token,
                "locked_until": _lease_deadline(now),
                "error_message": None,
                "ingested": False,
                "attempts": KbDocument.attempts + 1,
                "update_time": now,
            },
            synchronize_session=False,
        )
    )
    db.commit()
    return token if updated == 1 else None


def _transition(
    db: Session,
    doc_id: int,
    token: str,
    status: str,
    progress: int,
    now: datetime | None = None,
) -> bool:
    """按 worker_token 条件推进状态并续租约；令牌已失效（被接管/被回收）时返回 False。"""
    now = now or datetime.now()
    values = {
        "status": status,
        "progress": progress,
        "locked_until": _lease_deadline(now),
        "update_time": now,
    }
    if status == STATUS_READY:
        values.update(
            worker_token=None,
            locked_until=None,
            ingested=True,
            error_message=None,
        )
    updated = (
        db.query(KbDocument)
        .filter(KbDocument.id == doc_id, KbDocument.worker_token == token)
        .update(values, synchronize_session=False)
    )
    if updated == 1 and status == STATUS_READY:
        # 重新入库成功后，之前删除失败留下的向量待清理任务已无意义
        db.query(VectorCleanupTask).filter(VectorCleanupTask.doc_id == doc_id).delete()
    db.commit()
    return updated == 1


def _fail(
    db: Session, doc_id: int, token: str, message: str, now: datetime | None = None
) -> bool:
    """把任务标记为 failed 并写入失败原因；令牌已失效时不覆盖新任务的状态。"""
    now = now or datetime.now()
    text = (message or "入库失败").strip()[:MAX_ERROR_LENGTH]
    updated = (
        db.query(KbDocument)
        .filter(KbDocument.id == doc_id, KbDocument.worker_token == token)
        .update(
            {
                "status": STATUS_FAILED,
                "error_message": text,
                "ingested": False,
                "worker_token": None,
                "locked_until": None,
                "update_time": now,
            },
            synchronize_session=False,
        )
    )
    db.commit()
    return updated == 1


def _handle_failure(
    db: Session,
    doc_id: int,
    token: str,
    vectors_started: bool,
    message: str,
    now: datetime | None = None,
) -> None:
    """记录失败状态；向量化阶段失败时尽力清理已写入的半成品向量。"""
    if vectors_started:
        try:
            rag_service.delete_by_doc_id(doc_id)
        except Exception:
            logger.warning(
                "入库失败后清理半成品向量失败：doc_id=%s", doc_id, exc_info=True
            )
    try:
        if not _fail(db, doc_id, token, message, now=now):
            logger.warning("任务租约已失效，忽略本次失败状态：doc_id=%s", doc_id)
    except Exception:
        logger.exception("记录入库失败状态出错：doc_id=%s", doc_id)


def run_ingest(doc_id: int) -> str:
    """执行一条入库任务，返回最终状态（ready / failed / skipped）。"""
    db = SessionLocal()
    try:
        token = claim_document(db, doc_id)
        if token is None:
            logger.info("文档 %s 不在待入库状态，跳过重复任务", doc_id)
            return STATUS_SKIPPED
        row = db.query(KbDocument).filter(KbDocument.id == doc_id).first()
        if row is None:
            logger.warning("文档 %s 已被删除，放弃入库", doc_id)
            return STATUS_SKIPPED
        rel_path = row.rel_path
        source = row.original_name
        course_id = row.course_id

        vectors_started = False
        try:
            chunks = rag_service.prepare_chunks(KB_DIR / rel_path)
            if not _transition(
                db, doc_id, token, STATUS_EMBEDDING, PROGRESS_EMBEDDING
            ):
                logger.warning("文档 %s 的租约已被接管，放弃本次入库", doc_id)
                return STATUS_SKIPPED
            vectors_started = True
            rag_service.embed_chunks(
                doc_id, source, chunks, course_id=course_id
            )
            if not _transition(db, doc_id, token, STATUS_READY, PROGRESS_READY):
                logger.warning("文档 %s 完成时租约已被接管，结果以新任务为准", doc_id)
                return STATUS_SKIPPED
            return STATUS_READY
        except BusinessException as exc:
            _handle_failure(db, doc_id, token, vectors_started, exc.message)
            return STATUS_FAILED
        except Exception as exc:
            logger.exception("文档入库异常：doc_id=%s", doc_id)
            _handle_failure(db, doc_id, token, vectors_started, f"入库失败：{exc}")
            return STATUS_FAILED
    finally:
        db.close()


def recover_stale_documents(db: Session, now: datetime | None = None) -> int:
    """回收中断的入库任务，返回被回收的条数。

    - parsing / embedding 且租约已过期：worker 可能崩溃，标记 failed；
    - pending 超过租约时间仍未被消费：进程重启或队列丢失，标记 failed；
    - 管理员在列表页或重新入库时都能触发，重新入库即可再次入队。
    """
    now = now or datetime.now()
    cutoff = now - timedelta(seconds=settings.INGEST_LEASE_SECONDS)
    stale_active = (
        db.query(KbDocument)
        .filter(
            KbDocument.status.in_((STATUS_PARSING, STATUS_EMBEDDING)),
            KbDocument.locked_until.isnot(None),
            KbDocument.locked_until < now,
        )
        .update(
            {
                "status": STATUS_FAILED,
                "error_message": ERROR_TIMEOUT,
                "ingested": False,
                "worker_token": None,
                "locked_until": None,
                "update_time": now,
            },
            synchronize_session=False,
        )
    )
    stale_pending = (
        db.query(KbDocument)
        .filter(
            KbDocument.status == STATUS_PENDING,
            KbDocument.update_time < cutoff,
        )
        .update(
            {
                "status": STATUS_FAILED,
                "error_message": ERROR_NOT_PICKED,
                "ingested": False,
                "update_time": now,
            },
            synchronize_session=False,
        )
    )
    db.commit()
    if stale_active or stale_pending:
        logger.warning(
            "回收中断的入库任务：active=%s，pending=%s", stale_active, stale_pending
        )
    return stale_active + stale_pending


def request_reingest(
    db: Session, doc_id: int, now: datetime | None = None
) -> tuple[KbDocument, bool]:
    """申请重新入库：返回 (文档, 是否新入队)。

    同一文档已在 pending / parsing / embedding 时不重复入队（返回 False），
    并发请求下用 WHERE status NOT IN (active) 的条件更新保证只有一个请求把状态改回 pending。
    """
    row = db.query(KbDocument).filter(KbDocument.id == doc_id).first()
    if row is None:
        raise BusinessException(message="文档不存在")
    now = now or datetime.now()
    # 先回收过期任务，避免“卡住”的中间状态永远挡住重新入库
    recover_stale_documents(db, now)
    db.refresh(row)
    if row.status in ACTIVE_STATUSES:
        return row, False

    updated = (
        db.query(KbDocument)
        .filter(
            KbDocument.id == doc_id,
            KbDocument.status.notin_(ACTIVE_STATUSES),
        )
        .update(
            {
                "status": STATUS_PENDING,
                "progress": PROGRESS_PENDING,
                "ingested": False,
                "error_message": None,
                "worker_token": None,
                "locked_until": None,
                "update_time": now,
            },
            synchronize_session=False,
        )
    )
    db.commit()
    db.refresh(row)
    return row, updated == 1
