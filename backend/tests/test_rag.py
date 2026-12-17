"""RAG 服务测试：提取、分块、检索与入库（向量模型和 Chroma 用假对象替代）。"""

import pytest

from app.common.exceptions import BusinessException
from app.config import settings
from app.services import rag_service
from tests.helpers import FakeDoc


class FakeStore:
    """假向量库：记录调用参数，可预设异常。"""

    def __init__(self, docs=None, search_error=None, add_error=None):
        self.docs = docs or []
        self.search_error = search_error
        self.add_error = add_error
        self.search_calls = []
        self.added = None
        self.deleted = []

    def similarity_search(self, query, k=3):
        self.search_calls.append((query, k))
        if self.search_error is not None:
            raise self.search_error
        return self.docs

    def add_texts(self, texts, metadatas, ids):
        if self.add_error is not None:
            raise self.add_error
        self.added = {
            "texts": list(texts),
            "metadatas": list(metadatas),
            "ids": list(ids),
        }

    def delete(self, where=None):
        self.deleted.append(where)


@pytest.mark.parametrize(
    "name, content, expected",
    [
        ("note.txt", "  第一行\n第二行  ", "第一行\n第二行"),
        ("note.md", "# 标题\n正文", "# 标题\n正文"),
    ],
)
def test_extract_text_files(tmp_path, name, content, expected):
    path = tmp_path / name
    path.write_text(content, encoding="utf-8")
    assert rag_service.extract_document_text(path) == expected


def test_extract_missing_file_raises(tmp_path):
    with pytest.raises(BusinessException, match="文件不存在"):
        rag_service.extract_document_text(tmp_path / "missing.txt")


def test_extract_unsupported_extension_raises(tmp_path):
    path = tmp_path / "data.bin"
    path.write_bytes(b"abc")
    with pytest.raises(BusinessException, match="不支持的文件类型"):
        rag_service.extract_document_text(path)


def test_extract_empty_file_raises(tmp_path):
    path = tmp_path / "empty.txt"
    path.write_text("   \n", encoding="utf-8")
    with pytest.raises(BusinessException, match="没有从文件中提取到文字"):
        rag_service.extract_document_text(path)


def test_extract_docx_paragraphs_and_tables(tmp_path):
    from docx import Document

    document = Document()
    document.add_paragraph("第一段")
    table = document.add_table(rows=1, cols=2)
    table.rows[0].cells[0].text = "字段A"
    table.rows[0].cells[1].text = "字段B"
    path = tmp_path / "note.docx"
    document.save(str(path))

    text = rag_service.extract_document_text(path)
    assert "第一段" in text
    assert "字段A | 字段B" in text


def test_split_text_respects_chunk_size_and_skips_blank():
    text = "这是用于测试分块的句子。" * 120
    chunks = rag_service._split_text(text)
    assert len(chunks) >= 2
    assert all(len(chunk) <= rag_service.KB_CHUNK_SIZE for chunk in chunks)
    assert rag_service._split_text("   ") == []


def test_embeddings_requires_api_key(monkeypatch):
    monkeypatch.setattr(settings, "EMBEDDING_API_KEY", "")
    with pytest.raises(BusinessException, match="未配置 EMBEDDING_API_KEY"):
        rag_service._embeddings()


def test_embeddings_builds_client_with_configured_model(monkeypatch):
    monkeypatch.setattr(settings, "EMBEDDING_API_KEY", "test-key")
    embeddings = rag_service._embeddings()
    assert embeddings.model == settings.EMBEDDING_MODEL


def test_search_docs_blank_query_rejected():
    result = rag_service.search_docs("   ")
    assert result == {"ok": False, "error": "检索问题不能为空", "items": []}


def test_search_docs_returns_items_with_source(monkeypatch):
    store = FakeStore(
        docs=[
            FakeDoc("事务具有 ACID 特性", {"source": "数据库.md"}),
            FakeDoc("索引结构", {"source": "笔记.md"}),
        ]
    )
    monkeypatch.setattr(rag_service, "get_vectorstore", lambda: store)

    result = rag_service.search_docs("事务是什么")
    assert result["ok"] is True
    assert result["items"] == [
        {"content": "事务具有 ACID 特性", "source": "数据库.md"},
        {"content": "索引结构", "source": "笔记.md"},
    ]
    assert store.search_calls == [("事务是什么", 3)]


def test_search_docs_business_error_is_reported(monkeypatch):
    def fail():
        raise BusinessException("Chroma 向量库不可用")

    monkeypatch.setattr(rag_service, "get_vectorstore", fail)
    result = rag_service.search_docs("事务")
    assert result["ok"] is False
    assert result["error"] == "Chroma 向量库不可用"


def test_search_docs_unexpected_error_is_reported(monkeypatch):
    store = FakeStore(search_error=RuntimeError("boom"))
    monkeypatch.setattr(rag_service, "get_vectorstore", lambda: store)
    result = rag_service.search_docs("事务")
    assert result["ok"] is False
    assert "资料检索服务异常" in result["error"]


def test_get_vectorstore_wraps_connection_error(monkeypatch):
    monkeypatch.setattr(settings, "EMBEDDING_API_KEY", "test-key")

    class BoomChroma:
        def __init__(self, *args, **kwargs):
            raise RuntimeError("connection refused")

    monkeypatch.setattr(rag_service, "Chroma", BoomChroma)
    with pytest.raises(BusinessException, match="Chroma 向量库不可用"):
        rag_service.get_vectorstore()


def test_raw_store_wraps_connection_error(monkeypatch):
    class BoomChroma:
        def __init__(self, *args, **kwargs):
            raise RuntimeError("connection refused")

    monkeypatch.setattr(rag_service, "Chroma", BoomChroma)
    with pytest.raises(BusinessException, match="Chroma 向量库不可用"):
        rag_service._raw_store()


def test_delete_by_doc_id_filters_by_doc(monkeypatch):
    raw = FakeStore()
    monkeypatch.setattr(rag_service, "_raw_store", lambda: raw)
    rag_service.delete_by_doc_id(7)
    assert raw.deleted == [{"doc_id": "7"}]


def test_ingest_kb_file_writes_chunks_with_metadata(tmp_path, monkeypatch):
    path = tmp_path / "数据库.md"
    path.write_text("事务与索引。" * 150, encoding="utf-8")
    store = FakeStore()
    raw = FakeStore()
    monkeypatch.setattr(rag_service, "get_vectorstore", lambda: store)
    monkeypatch.setattr(rag_service, "_raw_store", lambda: raw)

    count = rag_service.ingest_kb_file(path, "数据库.md", 7)

    assert count == len(store.added["texts"]) >= 2
    assert store.added["ids"][0] == "doc-7-chunk-0"
    assert store.added["metadatas"][0] == {
        "source": "数据库.md",
        "scope": "kb",
        "doc_id": "7",
    }
    # 入库前先清理同一 doc 的旧向量
    assert raw.deleted == [{"doc_id": "7"}]


def test_ingest_kb_file_vector_error_becomes_business_error(tmp_path, monkeypatch):
    path = tmp_path / "note.md"
    path.write_text("内容", encoding="utf-8")
    store = FakeStore(add_error=RuntimeError("boom"))
    monkeypatch.setattr(rag_service, "get_vectorstore", lambda: store)
    monkeypatch.setattr(rag_service, "_raw_store", lambda: FakeStore())

    with pytest.raises(BusinessException, match="Chroma 向量库不可用"):
        rag_service.ingest_kb_file(path, "note.md", 1)
