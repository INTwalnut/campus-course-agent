"""RAG 服务测试：提取、分块、混合检索（BM25/向量/RRF/重排/阈值/课程过滤）与入库。"""

import pytest

from app.common.exceptions import BusinessException
from app.config import settings
from app.services import rag_service


class FakeEmbeddings:
    """假向量模型客户端：embed_query 返回固定向量。"""

    def __init__(self, vector=None):
        self.vector = vector or [1.0, 0.0]

    def embed_query(self, text):
        return list(self.vector)


class FakeStore:
    """假向量库：支持 get 读取全部片段、add_texts 记录入库参数与 delete。"""

    def __init__(self, chunks=None, get_error=None, add_error=None, search_error=None):
        # chunks: [{"id", "content", "metadata", "embedding"}]
        self.chunks = chunks or []
        self.get_error = get_error
        self.add_error = add_error
        self.search_error = search_error
        self.added = None
        self.deleted = []
        self.get_calls = 0

    def get(self, include=None):
        self.get_calls += 1
        if self.get_error is not None:
            raise self.get_error
        return {
            "ids": [chunk["id"] for chunk in self.chunks],
            "documents": [chunk["content"] for chunk in self.chunks],
            "metadatas": [chunk.get("metadata", {}) for chunk in self.chunks],
            "embeddings": [chunk.get("embedding") for chunk in self.chunks],
        }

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


def _chunk(chunk_id, content, source, *, course_id=None, embedding=None, chunk_index=0):
    metadata = {
        "source": source,
        "doc_id": chunk_id.split("-")[1] if "-" in chunk_id else "0",
        "chunk_index": str(chunk_index),
        "course_id": "" if course_id is None else str(course_id),
    }
    return {
        "id": chunk_id,
        "content": content,
        "metadata": metadata,
        "embedding": embedding if embedding is not None else [1.0, 0.0],
    }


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


# ---------------------------------------------------------------- 混合检索组件


def test_tokenize_splits_chinese_bigrams_and_ascii_words():
    tokens = rag_service.tokenize("TCP 的拥塞控制是什么？LRU 页面置换")
    assert "tcp" in tokens
    assert "lru" in tokens
    assert "拥塞" in tokens
    assert "控制" in tokens
    assert "什么" not in tokens


def test_bm25_rank_prefers_chunk_with_query_terms():
    chunks = [
        {"id": "a", "content": "二叉树遍历实验报告要求"},
        {"id": "b", "content": "进程调度与时间片轮转算法"},
        {"id": "c", "content": "数据库事务隔离级别与脏读"},
    ]
    ranked = rag_service.bm25_rank("时间片轮转调度", chunks, top_k=2)
    assert ranked[0] == "b"
    assert rag_service.bm25_rank("   ", chunks) == []


def test_vector_rank_orders_by_cosine_similarity():
    chunks = [
        {"id": "a", "embedding": [1.0, 0.0]},
        {"id": "b", "embedding": [0.0, 1.0]},
        {"id": "c", "embedding": [0.8, 0.6]},
    ]
    ranked = rag_service.vector_rank([1.0, 0.0], chunks, top_k=2)
    assert ranked == ["a", "c"]
    assert rag_service.vector_rank([0.0, 0.0], chunks) == []


def test_rrf_fuse_combines_two_rankings():
    fused = rag_service.rrf_fuse([["a", "b", "c"], ["b", "d"]], k=60)
    assert fused[0] == "b"  # 两路都出现，分数更高
    assert set(fused) == {"a", "b", "c", "d"}


def test_filter_by_course_keeps_course_and_general_chunks():
    chunks = [
        {"id": "db", "course_id": 1},
        {"id": "os", "course_id": 2},
        {"id": "general", "course_id": None},
    ]
    kept = rag_service._filter_by_course(chunks, [1])
    assert [c["id"] for c in kept] == ["db", "general"]
    assert rag_service._filter_by_course(chunks, None) == chunks


def test_hybrid_search_uses_rerank_scores_and_threshold(monkeypatch):
    chunks = [
        {"id": "a", "content": "事务与隔离级别", "source": "db.md", "course_id": 1, "embedding": [1.0, 0.0]},
        {"id": "b", "content": "进程调度算法", "source": "os.md", "course_id": 2, "embedding": [0.0, 1.0]},
        {"id": "c", "content": "无关片段", "source": "x.md", "course_id": None, "embedding": [0.2, 0.8]},
    ]
    score_map = {"事务与隔离级别": 0.92, "进程调度算法": 0.4, "无关片段": 0.05}
    monkeypatch.setattr(
        rag_service,
        "_rerank_scores",
        lambda question, docs: [score_map.get(doc, 0.0) for doc in docs],
    )
    result = rag_service.hybrid_search("隔离级别", chunks, [1.0, 0.0], use_rerank=True)
    assert result["reranked"] is True
    assert [item["chunk_id"] for item in result["items"]] == ["a", "b"]
    assert result["items"][0]["content"] == "事务与隔离级别"
    assert result["items"][0]["source"] == "db.md"
    assert result["items"][0]["score"] >= result["items"][1]["score"]


def test_hybrid_search_returns_empty_when_all_below_threshold(monkeypatch):
    chunks = [
        {"id": "a", "content": "事务", "source": "db.md", "course_id": None, "embedding": [1.0, 0.0]},
    ]
    monkeypatch.setattr(rag_service, "_rerank_scores", lambda question, docs: [0.01])
    result = rag_service.hybrid_search("食堂几点开门", chunks, [1.0, 0.0], use_rerank=True)
    assert result["items"] == []
    assert result["reranked"] is True
    assert result["candidates"] == 1


def test_hybrid_search_falls_back_to_vector_threshold_without_rerank(monkeypatch):
    chunks = [
        {"id": "a", "content": "事务", "source": "db.md", "course_id": None, "embedding": [1.0, 0.0]},
        {"id": "b", "content": "无关", "source": "x.md", "course_id": None, "embedding": [0.0, 1.0]},
    ]
    monkeypatch.setattr(rag_service, "_rerank_scores", lambda question, docs: None)
    result = rag_service.hybrid_search("事务", chunks, [1.0, 0.0], use_rerank=True)
    assert result["reranked"] is False
    assert [item["chunk_id"] for item in result["items"]] == ["a"]


def test_hybrid_search_course_filter_narrows_candidates(monkeypatch):
    chunks = [
        {"id": "db", "content": "实验报告要求", "source": "db.md", "course_id": 1, "embedding": [1.0, 0.0]},
        {"id": "os", "content": "实验报告要求", "source": "os.md", "course_id": 2, "embedding": [1.0, 0.0]},
    ]
    seen = []

    def fake_rerank(question, docs):
        seen.append(len(docs))
        return [0.9] * len(docs)

    monkeypatch.setattr(rag_service, "_rerank_scores", fake_rerank)
    result = rag_service.hybrid_search(
        "实验报告", chunks, [1.0, 0.0], course_ids=[1], use_rerank=True
    )
    assert [item["chunk_id"] for item in result["items"]] == ["db"]
    assert seen == [1]


def test_rerank_scores_parses_response(monkeypatch):
    monkeypatch.setattr(settings, "RERANK_ENABLED", True)
    monkeypatch.setattr(settings, "RERANK_API_KEY", "rerank-key")
    captured = {}

    class FakeResponse:
        def raise_for_status(self):
            return None

        def json(self):
            return {
                "results": [
                    {"index": 2, "relevance_score": 0.9},
                    {"index": 0, "relevance_score": 0.1},
                ]
            }

    def fake_post(url, headers, json, timeout):
        captured["url"] = url
        captured["json"] = json
        captured["headers"] = headers
        return FakeResponse()

    monkeypatch.setattr(rag_service.httpx, "post", fake_post)
    scores = rag_service._rerank_scores("问题", ["片段一", "片段二", "片段三"])
    assert scores == [0.1, 0.0, 0.9]
    assert captured["url"].endswith("/rerank")
    assert captured["json"]["model"] == settings.RERANK_MODEL
    assert captured["headers"]["Authorization"] == "Bearer rerank-key"


def test_rerank_scores_returns_none_on_error_or_disabled(monkeypatch):
    monkeypatch.setattr(settings, "RERANK_API_KEY", "rerank-key")
    monkeypatch.setattr(settings, "RERANK_ENABLED", True)

    def boom(*args, **kwargs):
        raise RuntimeError("timeout")

    monkeypatch.setattr(rag_service.httpx, "post", boom)
    assert rag_service._rerank_scores("问题", ["片段"]) is None

    monkeypatch.setattr(settings, "RERANK_ENABLED", False)
    assert rag_service._rerank_scores("问题", ["片段"]) is None


# ---------------------------------------------------------------- search_docs


def test_search_docs_blank_query_rejected():
    result = rag_service.search_docs("   ")
    assert result == {"ok": False, "error": "检索问题不能为空", "items": []}


def test_search_docs_returns_items_with_chunk_id_and_source(monkeypatch):
    store = FakeStore(
        chunks=[
            _chunk("doc-1-chunk-0", "事务具有 ACID 特性", "数据库.md", course_id=3, embedding=[1.0, 0.0]),
            _chunk("doc-2-chunk-0", "索引结构", "笔记.md", embedding=[0.9, 0.1]),
            _chunk("doc-3-chunk-0", "无关的食堂介绍", "食堂.md", embedding=[0.0, 1.0]),
        ]
    )
    monkeypatch.setattr(rag_service, "get_vectorstore", lambda: store)
    monkeypatch.setattr(rag_service, "_embeddings", lambda: FakeEmbeddings([1.0, 0.0]))
    monkeypatch.setattr(
        rag_service, "_rerank_scores", lambda question, docs: [0.95, 0.5, 0.01][: len(docs)]
    )

    result = rag_service.search_docs("事务是什么")
    assert result["ok"] is True
    assert result["reranked"] is True
    assert [item["chunk_id"] for item in result["items"]] == [
        "doc-1-chunk-0",
        "doc-2-chunk-0",
    ]
    first = result["items"][0]
    assert first["source"] == "数据库.md"
    assert first["content"] == "事务具有 ACID 特性"
    assert first["course_id"] == 3
    assert first["chunk_index"] == 0
    assert "score" in first


def test_search_docs_passes_course_filter(monkeypatch):
    store = FakeStore(
        chunks=[
            _chunk("doc-1-chunk-0", "实验报告要求", "数据.md", course_id=102, embedding=[1.0, 0.0]),
            _chunk("doc-2-chunk-0", "实验报告要求", "软件.md", course_id=105, embedding=[1.0, 0.0]),
        ]
    )
    monkeypatch.setattr(rag_service, "get_vectorstore", lambda: store)
    monkeypatch.setattr(rag_service, "_embeddings", lambda: FakeEmbeddings([1.0, 0.0]))
    monkeypatch.setattr(rag_service, "_rerank_scores", lambda question, docs: [0.9] * len(docs))

    result = rag_service.search_docs("实验报告", course_ids=[102])
    assert [item["source"] for item in result["items"]] == ["数据.md"]


def test_search_docs_empty_store_returns_empty_without_embedding(monkeypatch):
    store = FakeStore(chunks=[])

    def fake_embeddings():
        raise AssertionError("空库不应调用向量模型")

    monkeypatch.setattr(rag_service, "get_vectorstore", lambda: store)
    monkeypatch.setattr(rag_service, "_embeddings", fake_embeddings)
    result = rag_service.search_docs("事务")
    assert result["ok"] is True
    assert result["items"] == []
    assert result["candidates"] == 0


def test_search_docs_business_error_is_reported(monkeypatch):
    def fail():
        raise BusinessException("Chroma 向量库不可用")

    monkeypatch.setattr(rag_service, "get_vectorstore", fail)
    result = rag_service.search_docs("事务")
    assert result["ok"] is False
    assert result["error"] == "Chroma 向量库不可用"


def test_search_docs_unexpected_error_is_reported(monkeypatch):
    store = FakeStore(get_error=RuntimeError("boom"))
    monkeypatch.setattr(rag_service, "get_vectorstore", lambda: store)
    result = rag_service.search_docs("事务")
    assert result["ok"] is False
    assert "资料检索服务异常" in result["error"]


# ---------------------------------------------------------------- 入库


def test_ingest_kb_file_writes_chunks_with_metadata(tmp_path, monkeypatch):
    path = tmp_path / "数据库.md"
    path.write_text("事务与索引。" * 150, encoding="utf-8")
    store = FakeStore()
    raw = FakeStore()
    monkeypatch.setattr(rag_service, "get_vectorstore", lambda: store)
    monkeypatch.setattr(rag_service, "_raw_store", lambda: raw)

    count = rag_service.ingest_kb_file(path, "数据库.md", 7, course_id=3)

    assert count == len(store.added["texts"]) >= 2
    assert store.added["ids"][0] == "doc-7-chunk-0"
    assert store.added["metadatas"][0] == {
        "source": "数据库.md",
        "scope": "kb",
        "doc_id": "7",
        "chunk_index": "0",
        "course_id": "3",
    }
    assert store.added["metadatas"][1]["chunk_index"] == "1"
    # 入库前先清理同一 doc 的旧向量
    assert raw.deleted == [{"doc_id": "7"}]


def test_ingest_kb_file_without_course_marks_empty_course_id(tmp_path, monkeypatch):
    path = tmp_path / "通用.md"
    path.write_text("通用资料内容", encoding="utf-8")
    store = FakeStore()
    monkeypatch.setattr(rag_service, "get_vectorstore", lambda: store)
    monkeypatch.setattr(rag_service, "_raw_store", lambda: FakeStore())

    rag_service.ingest_kb_file(path, "通用.md", 8)
    assert store.added["metadatas"][0]["course_id"] == ""


def test_ingest_kb_file_vector_error_becomes_business_error(tmp_path, monkeypatch):
    path = tmp_path / "note.md"
    path.write_text("内容", encoding="utf-8")
    store = FakeStore(add_error=RuntimeError("boom"))
    monkeypatch.setattr(rag_service, "get_vectorstore", lambda: store)
    monkeypatch.setattr(rag_service, "_raw_store", lambda: FakeStore())

    with pytest.raises(BusinessException, match="Chroma 向量库不可用"):
        rag_service.ingest_kb_file(path, "note.md", 1)
