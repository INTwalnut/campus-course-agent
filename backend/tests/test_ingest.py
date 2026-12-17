"""异步入库状态机测试：阶段推进、失败补偿、CAS 去重、租约恢复与队列派发。"""

from datetime import datetime, timedelta

import pytest

from app.common.exceptions import BusinessException
from app.config import settings
from app.database import SessionLocal
from app.models.kb_document import KbDocument
from app.services import ingest_queue, ingest_service, rag_service

STATUS_PENDING = ingest_service.STATUS_PENDING
STATUS_PARSING = ingest_service.STATUS_PARSING
STATUS_EMBEDDING = ingest_service.STATUS_EMBEDDING
STATUS_READY = ingest_service.STATUS_READY
STATUS_FAILED = ingest_service.STATUS_FAILED


@pytest.fixture
def kb_dir(tmp_path, monkeypatch):
    """把知识库落盘目录指向临时目录，避免污染仓库。"""
    from app.services import document_service

    monkeypatch.setattr(document_service, "KB_DIR", tmp_path)
    monkeypatch.setattr(ingest_service, "KB_DIR", tmp_path)
    return tmp_path


def _make_doc(
    db,
    kb_dir,
    name="doc.md",
    content=b"hello world",
    status=STATUS_PENDING,
    progress=0,
    **extra,
):
    """直接造一条文档记录并在临时目录写入对应文件。"""
    path = kb_dir / f"{name.replace('.', '_')}.md"
    path.write_bytes(content)
    row = KbDocument(
        original_name=name,
        disk_name=path.name,
        rel_path=path.name,
        size=len(content),
        ext=".md",
        ingested=extra.pop("ingested", False),
        status=status,
        progress=progress,
        **extra,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


def _load(db, doc_id):
    db.expire_all()
    return db.query(KbDocument).filter(KbDocument.id == doc_id).first()


def _status_of(doc_id):
    """另开一个会话读取当前状态，模拟 worker 执行过程中外部看到的值。"""
    session = SessionLocal()
    try:
        row = session.query(KbDocument).filter(KbDocument.id == doc_id).first()
        return (row.status, row.progress, row.attempts) if row else None
    finally:
        session.close()


# ---------------------------------------------------------------- 状态机推进


def test_run_ingest_advances_through_stages(db, kb_dir, monkeypatch):
    """pending → parsing(20) → embedding(60) → ready(100)，各阶段对外可见。"""
    row = _make_doc(db, kb_dir)
    seen = {}

    def fake_prepare(path):
        seen["parsing"] = _status_of(row.id)
        return ["块1", "块2"]

    def fake_embed(doc_id, source, chunks, course_id=None):
        seen["embedding"] = _status_of(doc_id)
        seen["args"] = (doc_id, source, chunks, course_id)
        return len(chunks)

    monkeypatch.setattr(rag_service, "prepare_chunks", fake_prepare)
    monkeypatch.setattr(rag_service, "embed_chunks", fake_embed)

    assert ingest_service.run_ingest(row.id) == STATUS_READY

    assert seen["parsing"] == (STATUS_PARSING, 20, 1)
    assert seen["embedding"] == (STATUS_EMBEDDING, 60, 1)
    assert seen["args"] == (row.id, "doc.md", ["块1", "块2"], None)
    saved = _load(db, row.id)
    assert (saved.status, saved.progress, saved.ingested) == (STATUS_READY, 100, True)
    assert saved.error_message is None
    assert saved.worker_token is None
    assert saved.locked_until is None
    assert saved.attempts == 1


def test_run_ingest_without_embedding_key_marks_failed(db, kb_dir, monkeypatch):
    monkeypatch.setattr(settings, "EMBEDDING_API_KEY", "")
    monkeypatch.setattr(rag_service, "delete_by_doc_id", lambda doc_id: None)
    row = _make_doc(db, kb_dir)

    assert ingest_service.run_ingest(row.id) == STATUS_FAILED

    saved = _load(db, row.id)
    assert saved.status == STATUS_FAILED
    assert saved.ingested is False
    assert "EMBEDDING_API_KEY" in saved.error_message
    assert saved.worker_token is None
    assert saved.locked_until is None
    assert saved.attempts == 1


def test_run_ingest_parse_failure_does_not_touch_vectors(db, kb_dir, monkeypatch):
    row = _make_doc(db, kb_dir)
    deleted = []

    def boom(path):
        raise BusinessException(message="文档内容过短，无法切分为可检索的片段")

    monkeypatch.setattr(rag_service, "prepare_chunks", boom)
    monkeypatch.setattr(
        rag_service, "delete_by_doc_id", lambda doc_id: deleted.append(doc_id)
    )

    assert ingest_service.run_ingest(row.id) == STATUS_FAILED
    saved = _load(db, row.id)
    assert saved.status == STATUS_FAILED
    assert saved.error_message == "文档内容过短，无法切分为可检索的片段"
    assert deleted == []
    assert saved.ingested is False


def test_run_ingest_embed_failure_compensates_partial_vectors(
    db, kb_dir, monkeypatch
):
    row = _make_doc(db, kb_dir)
    deleted = []

    monkeypatch.setattr(rag_service, "prepare_chunks", lambda path: ["块"])
    monkeypatch.setattr(
        rag_service,
        "embed_chunks",
        lambda *a, **k: (_ for _ in ()).throw(BusinessException(message="向量服务不可用")),
    )
    monkeypatch.setattr(
        rag_service, "delete_by_doc_id", lambda doc_id: deleted.append(doc_id)
    )

    assert ingest_service.run_ingest(row.id) == STATUS_FAILED
    saved = _load(db, row.id)
    assert saved.status == STATUS_FAILED
    assert saved.error_message == "向量服务不可用"
    assert saved.progress == 60
    assert deleted == [row.id]


def test_run_ingest_compensation_failure_does_not_mask_error(
    db, kb_dir, monkeypatch
):
    row = _make_doc(db, kb_dir)

    monkeypatch.setattr(rag_service, "prepare_chunks", lambda path: ["块"])
    monkeypatch.setattr(
        rag_service,
        "embed_chunks",
        lambda *a, **k: (_ for _ in ()).throw(BusinessException(message="向量失败")),
    )

    def failing_delete(doc_id):
        raise RuntimeError("chroma down")

    monkeypatch.setattr(rag_service, "delete_by_doc_id", failing_delete)

    assert ingest_service.run_ingest(row.id) == STATUS_FAILED
    saved = _load(db, row.id)
    assert saved.status == STATUS_FAILED
    assert saved.error_message == "向量失败"


def test_run_ingest_unexpected_error_records_message(db, kb_dir, monkeypatch):
    row = _make_doc(db, kb_dir)
    monkeypatch.setattr(
        rag_service, "prepare_chunks", lambda path: (_ for _ in ()).throw(RuntimeError("磁盘读取失败"))
    )

    assert ingest_service.run_ingest(row.id) == STATUS_FAILED
    saved = _load(db, row.id)
    assert saved.status == STATUS_FAILED
    assert saved.error_message == "入库失败：磁盘读取失败"


def test_run_ingest_skips_when_not_pending(db, kb_dir, monkeypatch):
    called = []
    monkeypatch.setattr(
        rag_service, "prepare_chunks", lambda path: called.append(path) or ["块"]
    )
    row = _make_doc(
        db, kb_dir, status=STATUS_READY, progress=100, ingested=True, attempts=1
    )

    assert ingest_service.run_ingest(row.id) == "skipped"
    assert ingest_service.run_ingest(999999) == "skipped"
    assert called == []
    saved = _load(db, row.id)
    assert saved.status == STATUS_READY
    assert saved.attempts == 1


# ---------------------------------------------------------------- 领取、去重与租约


def test_claim_is_exclusive_and_increments_attempts(db, kb_dir):
    row = _make_doc(db, kb_dir)
    token = ingest_service.claim_document(db, row.id)
    assert token
    # 同一文档被重复投递时，第二个 worker 领取不到
    assert ingest_service.claim_document(db, row.id) is None

    saved = _load(db, row.id)
    assert saved.status == STATUS_PARSING
    assert saved.progress == 20
    assert saved.attempts == 1
    assert saved.worker_token == token
    assert saved.locked_until is not None
    assert saved.ingested is False


@pytest.mark.parametrize("status", [STATUS_PENDING, STATUS_PARSING, STATUS_EMBEDDING])
def test_request_reingest_dedupes_active_docs(db, kb_dir, status):
    row = _make_doc(db, kb_dir, status=status, progress=20)
    doc, queued = ingest_service.request_reingest(db, row.id)
    assert queued is False
    assert doc.status == status
    assert doc.progress == 20


@pytest.mark.parametrize(
    "status,ingested,error",
    [
        (STATUS_READY, True, None),
        (STATUS_FAILED, False, "上次入库失败"),
    ],
)
def test_request_reingest_requeues_finished_docs(
    db, kb_dir, status, ingested, error
):
    row = _make_doc(
        db,
        kb_dir,
        status=status,
        progress=100,
        ingested=ingested,
        error_message=error,
        attempts=1,
    )
    doc, queued = ingest_service.request_reingest(db, row.id)
    assert queued is True
    assert doc.status == STATUS_PENDING
    assert doc.progress == 0
    assert doc.ingested is False
    assert doc.error_message is None
    assert doc.worker_token is None
    assert doc.locked_until is None
    # 重新入库会开启一次新的领取机会，attempts 在领取时累加
    assert doc.attempts == 1
    assert ingest_service.claim_document(db, row.id)
    assert _load(db, row.id).attempts == 2


def test_request_reingest_missing_doc_rejected(db):
    with pytest.raises(BusinessException, match="文档不存在"):
        ingest_service.request_reingest(db, 999999)


def test_recover_stale_active_and_pending_docs(db, kb_dir, monkeypatch):
    monkeypatch.setattr(settings, "INGEST_LEASE_SECONDS", 60)
    now = datetime(2026, 12, 17, 12, 0, 0)
    stale_active = _make_doc(
        db,
        kb_dir,
        name="a.md",
        status=STATUS_EMBEDDING,
        progress=60,
        worker_token="tok",
        locked_until=now - timedelta(seconds=1),
        attempts=1,
    )
    fresh_active = _make_doc(
        db,
        kb_dir,
        name="b.md",
        status=STATUS_PARSING,
        progress=20,
        worker_token="tok2",
        locked_until=now + timedelta(seconds=30),
        attempts=1,
    )
    stale_pending = _make_doc(
        db,
        kb_dir,
        name="c.md",
        status=STATUS_PENDING,
        update_time=now - timedelta(seconds=61),
    )
    fresh_pending = _make_doc(
        db,
        kb_dir,
        name="d.md",
        status=STATUS_PENDING,
        update_time=now - timedelta(seconds=10),
    )

    assert ingest_service.recover_stale_documents(db, now=now) == 2

    broken = _load(db, stale_active.id)
    assert broken.status == STATUS_FAILED
    assert broken.error_message == ingest_service.ERROR_TIMEOUT
    assert broken.ingested is False
    assert broken.worker_token is None
    assert broken.locked_until is None

    not_picked = _load(db, stale_pending.id)
    assert not_picked.status == STATUS_FAILED
    assert not_picked.error_message == ingest_service.ERROR_NOT_PICKED

    running = _load(db, fresh_active.id)
    assert running.status == STATUS_PARSING
    assert running.worker_token == "tok2"

    waiting = _load(db, fresh_pending.id)
    assert waiting.status == STATUS_PENDING
    assert waiting.error_message is None


def test_request_reingest_takes_over_expired_lease(db, kb_dir, monkeypatch):
    monkeypatch.setattr(settings, "INGEST_LEASE_SECONDS", 60)
    now = datetime(2026, 12, 17, 12, 0, 0)
    row = _make_doc(
        db,
        kb_dir,
        status=STATUS_EMBEDDING,
        progress=60,
        worker_token="stuck",
        locked_until=now - timedelta(seconds=1),
        attempts=1,
    )

    doc, queued = ingest_service.request_reingest(db, row.id, now=now)
    assert queued is True
    assert doc.status == STATUS_PENDING
    assert doc.error_message is None
    assert doc.worker_token is None


def test_old_worker_token_cannot_overwrite_new_task(db, kb_dir, monkeypatch):
    monkeypatch.setattr(settings, "INGEST_LEASE_SECONDS", 60)
    row = _make_doc(db, kb_dir)
    token_a = ingest_service.claim_document(db, row.id)
    assert token_a

    # 任务卡住超过租约：被扫描回收并重新入队、由新 worker 领取
    future = datetime.now() + timedelta(seconds=120)
    assert ingest_service.recover_stale_documents(db, now=future) == 1
    doc, queued = ingest_service.request_reingest(db, row.id, now=future)
    assert queued is True
    token_b = ingest_service.claim_document(db, row.id, now=future)
    assert token_b and token_b != token_a

    # 旧 worker 恢复后继续推进：令牌已失效，不能覆盖新任务
    assert (
        ingest_service._transition(db, row.id, token_a, STATUS_READY, 100) is False
    )
    assert ingest_service._fail(db, row.id, token_a, "旧任务失败") is False
    saved = _load(db, row.id)
    assert saved.status == STATUS_PARSING
    assert saved.worker_token == token_b
    assert saved.error_message is None
    assert saved.ingested is False

    assert (
        ingest_service._transition(db, row.id, token_b, STATUS_EMBEDDING, 60) is True
    )
    assert ingest_service._transition(db, row.id, token_b, STATUS_READY, 100) is True
    saved = _load(db, row.id)
    assert saved.status == STATUS_READY
    assert saved.ingested is True
    assert saved.worker_token is None


# ---------------------------------------------------------------- 队列派发


class _FakeBackgroundTasks:
    def __init__(self):
        self.calls = []

    def add_task(self, func, *args, **kwargs):
        self.calls.append((func, args, kwargs))


class _FakeRedis:
    def __init__(self, blpop_result=None, fail=False):
        self.pushed = []
        self.blpop_result = blpop_result
        self.fail = fail
        self.blpop_calls = []

    def rpush(self, key, value):
        if self.fail:
            raise RuntimeError("redis down")
        self.pushed.append((key, value))

    def blpop(self, key, timeout=0):
        self.blpop_calls.append((key, timeout))
        return self.blpop_result


def test_enqueue_empty_is_noop(monkeypatch):
    monkeypatch.setattr(settings, "INGEST_QUEUE_BACKEND", "local")
    bg = _FakeBackgroundTasks()
    ingest_queue.enqueue(bg, [])
    assert bg.calls == []


def test_enqueue_local_adds_background_tasks(monkeypatch):
    monkeypatch.setattr(settings, "INGEST_QUEUE_BACKEND", "local")
    bg = _FakeBackgroundTasks()
    ingest_queue.enqueue(bg, [3, 1])
    assert [(func, args) for func, args, _ in bg.calls] == [
        (ingest_service.run_ingest, (3,)),
        (ingest_service.run_ingest, (1,)),
    ]


def test_enqueue_local_without_background_tasks_runs_inline(monkeypatch):
    monkeypatch.setattr(settings, "INGEST_QUEUE_BACKEND", "local")
    called = []
    monkeypatch.setattr(
        ingest_service, "run_ingest", lambda doc_id: called.append(doc_id) or "ready"
    )
    ingest_queue.enqueue(None, [2, 5])
    assert called == [2, 5]


def test_enqueue_redis_pushes_ids_without_local_tasks(monkeypatch):
    monkeypatch.setattr(settings, "INGEST_QUEUE_BACKEND", "redis")
    monkeypatch.setattr(settings, "INGEST_REDIS_QUEUE", "test:ingest")
    fake = _FakeRedis()
    monkeypatch.setattr(ingest_queue, "get_redis", lambda: fake)
    bg = _FakeBackgroundTasks()

    ingest_queue.enqueue(bg, [4, 5])
    assert fake.pushed == [("test:ingest", 4), ("test:ingest", 5)]
    assert bg.calls == []


def test_enqueue_redis_failure_falls_back_to_local(monkeypatch):
    monkeypatch.setattr(settings, "INGEST_QUEUE_BACKEND", "redis")
    monkeypatch.setattr(ingest_queue, "get_redis", lambda: _FakeRedis(fail=True))
    bg = _FakeBackgroundTasks()

    ingest_queue.enqueue(bg, [6])
    assert [(func, args) for func, args, _ in bg.calls] == [
        (ingest_service.run_ingest, (6,))
    ]


def test_get_redis_requires_url(monkeypatch):
    monkeypatch.setattr(settings, "REDIS_URL", "")
    with pytest.raises(BusinessException, match="REDIS_URL"):
        ingest_queue.get_redis()


def test_get_redis_creates_client_from_url(monkeypatch):
    monkeypatch.setattr(settings, "REDIS_URL", "redis://127.0.0.1:6379/0")
    client = ingest_queue.get_redis()
    assert hasattr(client, "rpush") and hasattr(client, "blpop")


def test_pop_task_parses_doc_id(monkeypatch):
    monkeypatch.setattr(settings, "INGEST_REDIS_QUEUE", "test:ingest")
    fake = _FakeRedis(blpop_result=("test:ingest", "12"))
    monkeypatch.setattr(ingest_queue, "get_redis", lambda: fake)
    assert ingest_queue.pop_task(timeout=3) == 12
    assert fake.blpop_calls == [("test:ingest", 3)]


def test_pop_task_handles_empty_and_invalid_payload(monkeypatch):
    fake = _FakeRedis(blpop_result=None)
    monkeypatch.setattr(ingest_queue, "get_redis", lambda: fake)
    assert ingest_queue.pop_task(timeout=1) is None

    fake = _FakeRedis(blpop_result=("q", "not-a-number"))
    monkeypatch.setattr(ingest_queue, "get_redis", lambda: fake)
    assert ingest_queue.pop_task(timeout=1) is None


def test_worker_run_once(monkeypatch):
    import ingest_worker

    monkeypatch.setattr(ingest_queue, "pop_task", lambda timeout=1: None)
    assert ingest_worker.run_once(timeout=1) is False

    handled = []
    monkeypatch.setattr(ingest_queue, "pop_task", lambda timeout=1: 7)
    monkeypatch.setattr(
        ingest_service,
        "run_ingest",
        lambda doc_id: handled.append(doc_id) or STATUS_READY,
    )
    assert ingest_worker.run_once(timeout=1) is True
    assert handled == [7]


# ---------------------------------------------------------------- 边界与容错分支


def test_run_ingest_aborts_if_row_deleted_after_claim(db, kb_dir, monkeypatch):
    row = _make_doc(db, kb_dir)
    original_claim = ingest_service.claim_document

    def claim_then_delete(session, doc_id, now=None):
        token = original_claim(session, doc_id, now=now)
        session.query(KbDocument).filter(KbDocument.id == doc_id).delete()
        session.commit()
        return token

    monkeypatch.setattr(ingest_service, "claim_document", claim_then_delete)
    assert ingest_service.run_ingest(row.id) == "skipped"
    assert _load(db, row.id) is None


def test_run_ingest_aborts_when_lease_lost_before_embedding(db, kb_dir, monkeypatch):
    row = _make_doc(db, kb_dir)
    embedded = []

    def fake_prepare(path):
        session = SessionLocal()
        try:
            session.query(KbDocument).filter(KbDocument.id == row.id).update(
                {"worker_token": "other-token"}
            )
            session.commit()
        finally:
            session.close()
        return ["块"]

    monkeypatch.setattr(rag_service, "prepare_chunks", fake_prepare)
    monkeypatch.setattr(
        rag_service,
        "embed_chunks",
        lambda *a, **k: embedded.append(a) or 1,
    )

    assert ingest_service.run_ingest(row.id) == "skipped"
    assert embedded == []
    saved = _load(db, row.id)
    assert saved.status == STATUS_PARSING
    assert saved.worker_token == "other-token"


def test_run_ingest_skips_if_lease_lost_after_embedding(db, kb_dir, monkeypatch):
    row = _make_doc(db, kb_dir)

    def fake_embed(doc_id, source, chunks, course_id=None):
        session = SessionLocal()
        try:
            session.query(KbDocument).filter(KbDocument.id == doc_id).update(
                {"worker_token": "other-token"}
            )
            session.commit()
        finally:
            session.close()
        return 1

    monkeypatch.setattr(rag_service, "prepare_chunks", lambda path: ["块"])
    monkeypatch.setattr(rag_service, "embed_chunks", fake_embed)

    assert ingest_service.run_ingest(row.id) == "skipped"
    saved = _load(db, row.id)
    assert saved.status == STATUS_EMBEDDING
    assert saved.worker_token == "other-token"
    assert saved.ingested is False


def test_handle_failure_with_stale_token_only_logs(db, kb_dir):
    row = _make_doc(
        db,
        kb_dir,
        status=STATUS_PARSING,
        progress=20,
        worker_token="active-token",
        attempts=1,
    )
    ingest_service._handle_failure(db, row.id, "stale-token", False, "旧任务失败")
    saved = _load(db, row.id)
    assert saved.status == STATUS_PARSING
    assert saved.error_message is None
    assert saved.worker_token == "active-token"


def test_run_ingest_survives_failure_recording_error(db, kb_dir, monkeypatch):
    row = _make_doc(db, kb_dir)
    monkeypatch.setattr(
        rag_service,
        "prepare_chunks",
        lambda path: (_ for _ in ()).throw(BusinessException(message="解析失败")),
    )
    monkeypatch.setattr(
        ingest_service,
        "_fail",
        lambda *a, **k: (_ for _ in ()).throw(RuntimeError("db down")),
    )

    assert ingest_service.run_ingest(row.id) == STATUS_FAILED
    saved = _load(db, row.id)
    # 失败状态没能写入数据库，但任务已按失败返回，租约过期后会被扫描回收
    assert saved.status == STATUS_PARSING


def test_worker_main_exits_when_redis_unavailable(monkeypatch):
    import sys

    import ingest_worker

    monkeypatch.setattr(sys, "argv", ["ingest_worker.py", "--once"])
    monkeypatch.setattr(settings, "INGEST_QUEUE_BACKEND", "redis")
    monkeypatch.setattr(
        ingest_queue,
        "get_redis",
        lambda: (_ for _ in ()).throw(BusinessException(message="未配置 REDIS_URL")),
    )
    with pytest.raises(SystemExit) as exc:
        ingest_worker.main()
    assert exc.value.code == 1


def test_worker_main_once_returns_when_queue_empty(monkeypatch):
    import sys

    import ingest_worker

    class _PingRedis:
        def ping(self):
            return True

    monkeypatch.setattr(sys, "argv", ["ingest_worker.py", "--once"])
    monkeypatch.setattr(ingest_queue, "get_redis", lambda: _PingRedis())
    monkeypatch.setattr(ingest_queue, "pop_task", lambda timeout=1: None)

    ingest_worker.main()
