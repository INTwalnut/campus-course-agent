"""知识库文档测试：仅管理员、缺密钥整批回滚、预览、重新入库与删除。"""

from pathlib import Path

import pytest

from app.common.exceptions import BusinessException
from app.config import settings
from app.models.kb_document import KbDocument
from app.services import document_service


async def _upload(client, headers, files):
    """以 multipart 批量上传若干 (文件名, 字节内容)。"""
    return await client.post(
        "/api/documents",
        headers=headers,
        files=[("files", (name, content, "text/markdown")) for name, content in files],
    )


@pytest.fixture
def kb_dir(tmp_path, monkeypatch):
    """把知识库落盘目录指向临时目录，避免污染仓库。"""
    monkeypatch.setattr(document_service, "KB_DIR", tmp_path)
    return tmp_path


async def test_admin_lists_documents_initially(client, seeded):
    resp = await client.get("/api/documents", headers=seeded.admin_headers)
    body = resp.json()
    assert body["code"] == 200
    assert body["data"] == []


async def test_upload_without_embedding_key_rolls_back_and_cleans_disk(
    client, seeded, kb_dir, db, monkeypatch
):
    """缺 EMBEDDING_API_KEY：接口报错，数据库 0 条记录，磁盘无残留文件。"""
    monkeypatch.setattr(settings, "EMBEDDING_API_KEY", "")
    # 向量库在测试环境不可用：模拟旧向量清理成功，让流程走到向量模型密钥校验
    monkeypatch.setattr(
        document_service.rag_service, "delete_by_doc_id", lambda doc_id: None
    )

    resp = await _upload(
        client, seeded.admin_headers, [("note.md", b"# demo\ncontent")]
    )
    body = resp.json()
    assert body["code"] != 200
    assert "EMBEDDING_API_KEY" in body["message"]

    db.expire_all()
    assert db.query(KbDocument).count() == 0
    assert list(kb_dir.iterdir()) == []


async def test_upload_batch_second_file_fails_rolls_back_db_and_disk(
    client, seeded, kb_dir, db, monkeypatch
):
    """批量上传第 2 份入库失败：整批回滚，第 1 份的记录与磁盘文件也不保留。"""
    ingested = []

    def fake_ingest(path, source, doc_id):
        ingested.append((Path(path).name, source, doc_id))
        if source == "b.md":
            raise BusinessException("模拟向量服务故障")
        return 1

    monkeypatch.setattr(document_service.rag_service, "ingest_kb_file", fake_ingest)

    resp = await _upload(
        client, seeded.admin_headers, [("a.md", b"aaa"), ("b.md", b"bbb")]
    )
    body = resp.json()
    assert body["code"] != 200
    assert "b.md 入库失败" in body["message"]
    assert "模拟向量服务故障" in body["message"]
    assert [source for _, source, _ in ingested] == ["a.md", "b.md"]

    db.expire_all()
    assert db.query(KbDocument).count() == 0
    assert list(kb_dir.iterdir()) == []


async def test_upload_success_saves_rows_and_files(
    client, seeded, kb_dir, db, monkeypatch
):
    ingested = []

    def fake_ingest(path, source, doc_id):
        ingested.append((Path(path).name, source, doc_id))
        return 2

    monkeypatch.setattr(document_service.rag_service, "ingest_kb_file", fake_ingest)

    resp = await _upload(
        client, seeded.admin_headers, [("a.md", b"aaa"), ("b.md", b"bbb")]
    )
    body = resp.json()
    assert body["code"] == 200
    assert len(body["data"]) == 2
    assert {item["original_name"] for item in body["data"]} == {"a.md", "b.md"}
    assert all(item["ingested"] for item in body["data"])
    assert all(item["ext"] == ".md" for item in body["data"])
    assert len(ingested) == 2

    db.expire_all()
    assert db.query(KbDocument).count() == 2
    assert len(list(kb_dir.iterdir())) == 2


async def test_upload_rejects_unsupported_extension(client, seeded, kb_dir):
    resp = await _upload(client, seeded.admin_headers, [("evil.exe", b"x")])
    assert "暂不支持的文件类型" in resp.json()["message"]
    assert list(kb_dir.iterdir()) == []


async def test_upload_rejects_duplicate_names_in_batch(client, seeded, kb_dir):
    resp = await _upload(
        client, seeded.admin_headers, [("same.md", b"1"), ("same.md", b"2")]
    )
    assert "本批文件里有重名" in resp.json()["message"]
    assert list(kb_dir.iterdir()) == []


async def test_upload_rejects_empty_file_and_cleans_disk(client, seeded, kb_dir):
    resp = await _upload(client, seeded.admin_headers, [("empty.md", b"")])
    assert "文件不能为空" in resp.json()["message"]
    assert list(kb_dir.iterdir()) == []


async def test_upload_rejects_oversize_file(client, seeded, kb_dir, monkeypatch):
    monkeypatch.setattr(document_service, "MAX_FILE_SIZE", 10)
    resp = await _upload(client, seeded.admin_headers, [("big.md", b"x" * 20)])
    assert "文件不能超过" in resp.json()["message"]
    assert list(kb_dir.iterdir()) == []


async def test_upload_duplicate_existing_name_rejected(
    client, seeded, kb_dir, monkeypatch
):
    monkeypatch.setattr(
        document_service.rag_service, "ingest_kb_file", lambda *a, **k: 1
    )
    first = await _upload(client, seeded.admin_headers, [("dup.md", b"one")])
    assert first.json()["code"] == 200

    second = await _upload(client, seeded.admin_headers, [("dup.md", b"two")])
    assert "已存在同名文档" in second.json()["message"]


async def test_preview_document_returns_text(
    client, seeded, kb_dir, monkeypatch
):
    monkeypatch.setattr(
        document_service.rag_service, "ingest_kb_file", lambda *a, **k: 1
    )
    monkeypatch.setattr(
        document_service.rag_service,
        "extract_document_text",
        lambda path: "预览正文",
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


async def test_reingest_document(client, seeded, kb_dir, monkeypatch):
    ingested = []

    def fake_ingest(path, source, doc_id):
        ingested.append((source, doc_id))
        return 1

    monkeypatch.setattr(document_service.rag_service, "ingest_kb_file", fake_ingest)
    uploaded = await _upload(client, seeded.admin_headers, [("doc.md", b"hello")])
    doc_id = uploaded.json()["data"][0]["id"]

    resp = await client.post(
        f"/api/documents/{doc_id}/reingest", headers=seeded.admin_headers
    )
    assert resp.json()["code"] == 200
    assert resp.json()["data"]["ingested"] is True
    # 上传一次 + 重新入库一次
    assert len(ingested) == 2
    assert ingested[-1] == ("doc.md", doc_id)


async def test_reingest_failure_reports_business_error(
    client, seeded, kb_dir, monkeypatch
):
    monkeypatch.setattr(
        document_service.rag_service, "ingest_kb_file", lambda *a, **k: 1
    )
    uploaded = await _upload(client, seeded.admin_headers, [("doc.md", b"hello")])
    doc_id = uploaded.json()["data"][0]["id"]

    def boom(*args, **kwargs):
        raise BusinessException("向量服务不可用")

    monkeypatch.setattr(document_service.rag_service, "ingest_kb_file", boom)
    resp = await client.post(
        f"/api/documents/{doc_id}/reingest", headers=seeded.admin_headers
    )
    assert "重新入库失败" in resp.json()["message"]
    assert "向量服务不可用" in resp.json()["message"]


async def test_delete_document_removes_row_file_and_vectors(
    client, seeded, kb_dir, db, monkeypatch
):
    monkeypatch.setattr(
        document_service.rag_service, "ingest_kb_file", lambda *a, **k: 1
    )
    deleted_vectors = []
    monkeypatch.setattr(
        document_service.rag_service,
        "delete_by_doc_id",
        lambda doc_id: deleted_vectors.append(doc_id),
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
