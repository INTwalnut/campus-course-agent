"""知识库文档接口测试：异步入库、状态展示、去重与删除补偿。"""

import io
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from fastapi import UploadFile

from app.common.exceptions import BusinessException
from app.config import settings
from app.models.kb_document import KbDocument
from app.models.vector_cleanup_task import VectorCleanupTask
from app.services import document_service, ingest_queue, ingest_service, rag_service


async def _upload(client, headers, files, data=None):
    """以 multipart 批量上传若干 (文件名, 字节内容)，可附带表单字段（如 course_id）。"""
    return await client.post(
        "/api/documents",
        headers=headers,
        files=[("files", (name, content, "text/markdown")) for name, content in files],
        data=data or {},
    )


@pytest.fixture
def kb_dir(tmp_path, monkeypatch):
    """把知识库落盘目录指向临时目录，避免污染仓库。"""
    monkeypatch.setattr(document_service, "KB_DIR", tmp_path)
    monkeypatch.setattr(ingest_service, "KB_DIR", tmp_path)
    return tmp_path


@pytest.fixture
def queued(monkeypatch):
    """记录入库派发但不真正执行后台任务，用于只验证接口行为的用例。"""
    calls = []

    def fake_enqueue(background_tasks, doc_ids):
        calls.append(list(doc_ids))

    monkeypatch.setattr(ingest_queue, "enqueue", fake_enqueue)
    return calls


@pytest.fixture
def fake_ingest(monkeypatch):
    """把解析与向量化替换成内存假实现，记录调用参数。"""
    calls = []

    def fake_prepare(path):
        calls.append(("prepare", Path(path).name))
        return ["块1", "块2"]

    def fake_embed(doc_id, source, chunks, course_id=None):
        calls.append(("embed", doc_id, source, list(chunks), course_id))
        return len(chunks)

    monkeypatch.setattr(rag_service, "prepare_chunks", fake_prepare)
    monkeypatch.setattr(rag_service, "embed_chunks", fake_embed)
    return calls


async def test_admin_lists_documents_initially(client, seeded):
    resp = await client.get("/api/documents", headers=seeded.admin_headers)
    body = resp.json()
    assert body["code"] == 200
    assert body["data"] == []


async def test_upload_returns_pending_documents_and_dispatches(
    client, seeded, kb_dir, db, queued
):
    """上传接口只落盘并登记 pending，立即返回文档 ID，入库任务交给后台派发。"""
    resp = await _upload(
        client, seeded.admin_headers, [("a.md", b"aaa"), ("b.md", b"bbb")]
    )
    body = resp.json()
    assert body["code"] == 200
    assert "后台入库" in body["message"]
    assert len(body["data"]) == 2
    ids = [item["id"] for item in body["data"]]
    for item in body["data"]:
        assert item["status"] == "pending"
        assert item["progress"] == 0
        assert item["ingested"] is False
        assert item["error_message"] is None
        assert item["ext"] == ".md"
    assert queued == [ids]

    # 请求内没有做解析/向量化：数据库仍是 pending，磁盘文件已落盘
    db.expire_all()
    rows = db.query(KbDocument).order_by(KbDocument.id).all()
    assert [row.status for row in rows] == ["pending", "pending"]
    assert len(list(kb_dir.iterdir())) == 2
    for row in rows:
        assert (kb_dir / row.rel_path).is_file()


async def test_upload_background_task_finishes_to_ready(
    client, seeded, kb_dir, db, fake_ingest
):
    """默认 local 后端：响应返回 pending，后台任务按状态机推进到 ready。"""
    resp = await _upload(client, seeded.admin_headers, [("a.md", b"aaa")])
    body = resp.json()
    assert body["code"] == 200
    # 响应体在后台任务执行前序列化，因此看到的是待入库状态
    assert body["data"][0]["status"] == "pending"

    db.expire_all()
    row = db.query(KbDocument).filter(KbDocument.id == body["data"][0]["id"]).first()
    assert (row.status, row.progress, row.ingested) == ("ready", 100, True)
    assert row.error_message is None
    assert row.attempts == 1
    assert [item[0] for item in fake_ingest] == ["prepare", "embed"]


async def test_upload_without_embedding_key_marks_failed_after_upload(
    client, seeded, kb_dir, db, monkeypatch
):
    """缺 EMBEDDING_API_KEY：上传本身成功，后台入库失败并记录原因，不删除已上传文件。"""
    monkeypatch.setattr(settings, "EMBEDDING_API_KEY", "")
    monkeypatch.setattr(rag_service, "delete_by_doc_id", lambda doc_id: None)

    resp = await _upload(client, seeded.admin_headers, [("note.md", b"# demo\ncontent")])
    body = resp.json()
    assert body["code"] == 200
    assert body["data"][0]["status"] == "pending"

    db.expire_all()
    row = db.query(KbDocument).filter(KbDocument.id == body["data"][0]["id"]).first()
    assert row.status == "failed"
    assert row.ingested is False
    assert "EMBEDDING_API_KEY" in row.error_message
    assert row.error_message == row.error_message.strip()
    assert len(row.error_message) <= 500
    assert len(list(kb_dir.iterdir())) == 1


async def test_upload_rejects_unsupported_extension(client, seeded, kb_dir, queued):
    resp = await _upload(client, seeded.admin_headers, [("evil.exe", b"x")])
    assert "暂不支持的文件类型" in resp.json()["message"]
    assert list(kb_dir.iterdir()) == []
    assert queued == []


async def test_upload_rejects_duplicate_names_in_batch(client, seeded, kb_dir, queued):
    resp = await _upload(
        client, seeded.admin_headers, [("same.md", b"1"), ("same.md", b"2")]
    )
    assert "本批文件里有重名" in resp.json()["message"]
    assert list(kb_dir.iterdir()) == []
    assert queued == []


async def test_upload_rejects_empty_file_and_cleans_disk(client, seeded, kb_dir, queued):
    resp = await _upload(client, seeded.admin_headers, [("empty.md", b"")])
    assert "文件不能为空" in resp.json()["message"]
    assert list(kb_dir.iterdir()) == []
    assert queued == []


async def test_upload_rejects_oversize_file(client, seeded, kb_dir, monkeypatch, queued):
    monkeypatch.setattr(document_service, "MAX_FILE_SIZE", 10)
    resp = await _upload(client, seeded.admin_headers, [("big.md", b"x" * 20)])
    assert "文件不能超过" in resp.json()["message"]
    assert list(kb_dir.iterdir()) == []
    assert queued == []


async def test_upload_oversize_rejected_before_writing_disk(
    client, seeded, kb_dir, monkeypatch, queued
):
    """先 seek 量大小再落盘：超限文件根本不进入写盘步骤。"""
    monkeypatch.setattr(document_service, "MAX_FILE_SIZE", 10)
    written = []
    monkeypatch.setattr(
        document_service,
        "_save_upload",
        lambda upload, path, name: written.append(path) or 0,
    )

    resp = await _upload(client, seeded.admin_headers, [("big.md", b"x" * 20)])
    assert "文件不能超过" in resp.json()["message"]
    assert written == []
    assert list(kb_dir.iterdir()) == []


async def test_upload_truncates_when_measured_size_lies(
    client, seeded, kb_dir, db, monkeypatch, queued
):
    """声明的 size 偏小但实际超限：写盘时实时累计并中止，回滚记录与半成品文件。"""
    monkeypatch.setattr(document_service, "_upload_size", lambda upload: 5)
    monkeypatch.setattr(document_service, "MAX_FILE_SIZE", 10)

    resp = await _upload(client, seeded.admin_headers, [("liar.md", b"x" * 20)])
    assert "文件不能超过" in resp.json()["message"]
    db.expire_all()
    assert db.query(KbDocument).count() == 0
    assert list(kb_dir.iterdir()) == []
    assert queued == []


def test_save_upload_writes_in_chunks(kb_dir, monkeypatch):
    """分块写盘：即使每次只读小块也能完整写入并返回实际字节数。"""
    monkeypatch.setattr(document_service, "COPY_CHUNK_SIZE", 4)
    upload = UploadFile(file=io.BytesIO(b"0123456789"), filename="a.md")
    target = kb_dir / "a.md"

    written = document_service._save_upload(upload, target, "a.md")
    assert written == 10
    assert target.read_bytes() == b"0123456789"


async def test_upload_duplicate_existing_name_rejected(
    client, seeded, kb_dir, queued
):
    first = await _upload(client, seeded.admin_headers, [("dup.md", b"one")])
    assert first.json()["code"] == 200

    second = await _upload(client, seeded.admin_headers, [("dup.md", b"two")])
    assert "已存在同名文档" in second.json()["message"]
    assert len(queued) == 1


async def test_preview_document_returns_text(client, seeded, kb_dir, monkeypatch, queued):
    monkeypatch.setattr(
        rag_service, "extract_document_text", lambda path: "预览正文"
    )
    uploaded = await _upload(client, seeded.admin_headers, [("doc.md", b"hello")])
    doc_id = uploaded.json()["data"][0]["id"]

    resp = await client.get(
        f"/api/documents/{doc_id}/preview", headers=seeded.admin_headers
    )
    data = resp.json()["data"]
    assert data["text"] == "预览正文"
    assert data["char_count"] == 4
    assert data["original_name"] == "doc.md"


async def test_preview_missing_document_rejected(client, seeded, kb_dir):
    resp = await client.get(
        "/api/documents/9999/preview", headers=seeded.admin_headers
    )
    assert resp.json()["message"] == "文档不存在"


async def test_get_document_returns_status_and_checks_permission(
    client, seeded, kb_dir, queued
):
    uploaded = await _upload(client, seeded.admin_headers, [("doc.md", b"hello")])
    doc_id = uploaded.json()["data"][0]["id"]

    resp = await client.get(f"/api/documents/{doc_id}", headers=seeded.admin_headers)
    data = resp.json()["data"]
    assert data["id"] == doc_id
    assert data["status"] == "pending"
    assert data["progress"] == 0
    assert data["ingested"] is False

    missing = await client.get("/api/documents/9999", headers=seeded.admin_headers)
    assert missing.json()["message"] == "文档不存在"

    denied = await client.get(f"/api/documents/{doc_id}", headers=seeded.aaa_headers)
    assert denied.json()["code"] == 403


async def test_reingest_active_document_is_deduped(
    client, seeded, kb_dir, queued
):
    uploaded = await _upload(client, seeded.admin_headers, [("doc.md", b"hello")])
    doc_id = uploaded.json()["data"][0]["id"]
    assert len(queued) == 1

    resp = await client.post(
        f"/api/documents/{doc_id}/reingest", headers=seeded.admin_headers
    )
    body = resp.json()
    assert body["code"] == 200
    assert "无需重复提交" in body["message"]
    assert body["data"]["status"] == "pending"
    # 没有再次入队
    assert len(queued) == 1


async def test_reingest_finished_document_queues_and_runs_in_background(
    client, seeded, kb_dir, db, fake_ingest, monkeypatch
):
    uploaded = await _upload(client, seeded.admin_headers, [("doc.md", b"hello")])
    doc_id = uploaded.json()["data"][0]["id"]
    db.expire_all()
    assert db.query(KbDocument).filter(KbDocument.id == doc_id).first().status == "ready"

    def failing_embed(*args, **kwargs):
        raise BusinessException(message="向量服务不可用")

    monkeypatch.setattr(rag_service, "embed_chunks", failing_embed)
    resp = await client.post(
        f"/api/documents/{doc_id}/reingest", headers=seeded.admin_headers
    )
    body = resp.json()
    assert body["code"] == 200
    assert body["message"] == "已提交重新入库"
    assert body["data"]["status"] == "pending"

    db.expire_all()
    row = db.query(KbDocument).filter(KbDocument.id == doc_id).first()
    assert row.status == "failed"
    assert row.ingested is False
    assert row.error_message == "向量服务不可用"
    assert row.attempts == 2


async def test_reingest_missing_document_rejected(client, seeded, kb_dir):
    resp = await client.post(
        "/api/documents/9999/reingest", headers=seeded.admin_headers
    )
    assert resp.json()["message"] == "文档不存在"


async def test_reingest_binds_course_metadata(
    client, seeded, kb_dir, db, monkeypatch
):
    captured = []

    def fake_embed(doc_id, source, chunks, course_id=None):
        captured.append(course_id)
        return len(chunks)

    monkeypatch.setattr(rag_service, "prepare_chunks", lambda path: ["块"])
    monkeypatch.setattr(rag_service, "embed_chunks", fake_embed)

    resp = await _upload(
        client,
        seeded.admin_headers,
        [("数据库第一章.md", b"# database\ncontent")],
        data={"course_id": str(seeded.course_db.id)},
    )
    body = resp.json()
    item = body["data"][0]
    assert item["course_id"] == seeded.course_db.id
    assert item["course_name"] == "数据库原理"
    assert captured == [seeded.course_db.id]

    listed = await client.get("/api/documents", headers=seeded.admin_headers)
    assert listed.json()["data"][0]["course_name"] == "数据库原理"
    assert listed.json()["data"][0]["status"] == "ready"

    # 重新入库沿用文档绑定的课程
    await client.post(
        f"/api/documents/{item['id']}/reingest", headers=seeded.admin_headers
    )
    assert captured == [seeded.course_db.id, seeded.course_db.id]


async def test_upload_with_unknown_course_rolls_back(
    client, seeded, kb_dir, db, monkeypatch, queued
):
    resp = await _upload(
        client,
        seeded.admin_headers,
        [("note.md", b"# demo")],
        data={"course_id": "99999"},
    )
    body = resp.json()
    assert body["code"] != 200
    assert "所选课程不存在" in body["message"]
    db.expire_all()
    assert db.query(KbDocument).count() == 0
    assert list(kb_dir.iterdir()) == []
    assert queued == []


async def test_upload_without_course_is_general_document(
    client, seeded, kb_dir, db, queued
):
    resp = await _upload(client, seeded.admin_headers, [("通用规范.md", b"general")])
    body = resp.json()
    assert body["code"] == 200
    assert body["data"][0]["course_id"] is None
    assert body["data"][0]["course_name"] is None


async def test_list_documents_recovers_stale_tasks(
    client, seeded, kb_dir, db, queued
):
    """打开列表页时回收超时任务：卡在 embedding 的文档显示为失败并可重新入库。"""
    uploaded = await _upload(client, seeded.admin_headers, [("doc.md", b"hello")])
    doc_id = uploaded.json()["data"][0]["id"]
    db.expire_all()
    row = db.query(KbDocument).filter(KbDocument.id == doc_id).first()
    row.status = "embedding"
    row.progress = 60
    row.worker_token = "stuck-token"
    row.locked_until = datetime.now() - timedelta(seconds=5)
    db.commit()

    listed = await client.get("/api/documents", headers=seeded.admin_headers)
    item = listed.json()["data"][0]
    assert item["status"] == "failed"
    assert item["error_message"] == ingest_service.ERROR_TIMEOUT

    # 重新入库可以在失败后重新入队
    resp = await client.post(
        f"/api/documents/{doc_id}/reingest", headers=seeded.admin_headers
    )
    assert resp.json()["message"] == "已提交重新入库"
    assert resp.json()["data"]["status"] == "pending"


async def test_delete_document_removes_row_file_and_vectors(
    client, seeded, kb_dir, db, fake_ingest, monkeypatch
):
    deleted_vectors = []
    monkeypatch.setattr(
        rag_service, "delete_by_doc_id", lambda doc_id: deleted_vectors.append(doc_id)
    )
    uploaded = await _upload(client, seeded.admin_headers, [("doc.md", b"hello")])
    doc_id = uploaded.json()["data"][0]["id"]
    assert len(list(kb_dir.iterdir())) == 1

    resp = await client.delete(
        f"/api/documents/{doc_id}", headers=seeded.admin_headers
    )
    assert resp.json()["code"] == 200
    assert deleted_vectors == [doc_id]

    db.expire_all()
    assert db.query(KbDocument).count() == 0
    assert list(kb_dir.iterdir()) == []


async def test_delete_missing_document_rejected(client, seeded, kb_dir):
    resp = await client.delete("/api/documents/9999", headers=seeded.admin_headers)
    assert resp.json()["message"] == "文档不存在"


async def test_delete_active_document_rejected(client, seeded, kb_dir, db, queued):
    uploaded = await _upload(client, seeded.admin_headers, [("doc.md", b"hello")])
    doc_id = uploaded.json()["data"][0]["id"]

    resp = await client.delete(
        f"/api/documents/{doc_id}", headers=seeded.admin_headers
    )
    assert "正在入库中" in resp.json()["message"]
    db.expire_all()
    assert db.query(KbDocument).count() == 1
    assert len(list(kb_dir.iterdir())) == 1


async def test_delete_document_vector_failure_marks_failed_cleanup(
    client, seeded, kb_dir, db, fake_ingest, monkeypatch
):
    """向量删除失败：保留记录与文件，状态置 failed 并登记待清理任务。"""
    uploaded = await _upload(client, seeded.admin_headers, [("doc.md", b"hello")])
    doc_id = uploaded.json()["data"][0]["id"]

    def failing_delete(doc_id_):
        raise RuntimeError("chroma connection refused")

    monkeypatch.setattr(rag_service, "delete_by_doc_id", failing_delete)

    resp = await client.delete(
        f"/api/documents/{doc_id}", headers=seeded.admin_headers
    )
    body = resp.json()
    assert body["code"] != 200
    assert "待清理" in body["message"]

    db.expire_all()
    row = db.query(KbDocument).filter(KbDocument.id == doc_id).first()
    assert row is not None
    assert row.ingested is False
    assert row.status == "failed"
    assert row.error_message == "向量库暂不可用，删除未完成，请稍后重试"
    assert len(list(kb_dir.iterdir())) == 1

    tasks = db.query(VectorCleanupTask).all()
    assert len(tasks) == 1
    assert tasks[0].doc_id == doc_id
    assert tasks[0].original_name == "doc.md"
    assert tasks[0].attempts == 1
    assert "chroma connection refused" in tasks[0].last_error

    # 仍不可用时再次删除：任务次数累加，不产生重复任务
    await client.delete(f"/api/documents/{doc_id}", headers=seeded.admin_headers)
    db.expire_all()
    tasks = db.query(VectorCleanupTask).all()
    assert len(tasks) == 1
    assert tasks[0].attempts == 2

    # 向量服务恢复后再次删除：记录、文件与待清理任务一并清掉
    deleted_vectors = []
    monkeypatch.setattr(
        rag_service,
        "delete_by_doc_id",
        lambda doc_id_: deleted_vectors.append(doc_id_),
    )
    retry = await client.delete(
        f"/api/documents/{doc_id}", headers=seeded.admin_headers
    )
    assert retry.json()["code"] == 200
    assert deleted_vectors == [doc_id]

    db.expire_all()
    assert db.query(KbDocument).count() == 0
    assert db.query(VectorCleanupTask).count() == 0
    assert list(kb_dir.iterdir()) == []


async def test_reingest_clears_pending_cleanup_task(
    client, seeded, kb_dir, db, fake_ingest, monkeypatch
):
    """待清理的文档重新入库成功后，待清理任务也应被清掉。"""
    uploaded = await _upload(client, seeded.admin_headers, [("doc.md", b"hello")])
    doc_id = uploaded.json()["data"][0]["id"]

    def failing_delete(doc_id_):
        raise RuntimeError("chroma down")

    monkeypatch.setattr(rag_service, "delete_by_doc_id", failing_delete)
    await client.delete(f"/api/documents/{doc_id}", headers=seeded.admin_headers)
    db.expire_all()
    assert db.query(VectorCleanupTask).count() == 1

    resp = await client.post(
        f"/api/documents/{doc_id}/reingest", headers=seeded.admin_headers
    )
    assert resp.json()["code"] == 200
    db.expire_all()
    row = db.query(KbDocument).filter(KbDocument.id == doc_id).first()
    assert row.status == "ready"
    assert row.ingested is True
    assert db.query(VectorCleanupTask).count() == 0
