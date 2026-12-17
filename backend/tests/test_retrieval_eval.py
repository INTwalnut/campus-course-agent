"""RAG 检索评测脚本测试：语料切块、相关性判定、指标汇总与报告生成。"""

from eval import run_retrieval_eval as rre


def _chunk(chunk_id, source, content, course_id=None, chunk_index=0):
    return {
        "id": chunk_id,
        "content": content,
        "source": source,
        "doc_id": chunk_id.split("-")[1] if "-" in chunk_id else "0",
        "course_id": course_id,
        "chunk_index": chunk_index,
        "embedding": [1.0, 0.0],
    }


def _case(case_id, expected_source, keywords, *, expect_empty=False, category="semantic", course=None):
    return {
        "id": case_id,
        "category": category,
        "query": f"问题-{case_id}",
        "course": course,
        "expected_source": expected_source,
        "expected_keywords": keywords,
        "expect_empty": expect_empty,
    }


def test_build_chunks_uses_online_splitter_and_course_ids():
    docs = [
        {"source": "数据库.md", "course": "数据库原理", "content": "事务与索引。" * 120},
        {"source": "通用.md", "course": None, "content": "通用资料"},
    ]
    chunks = rre.build_chunks(docs)
    assert len(chunks) >= 3
    db_chunks = [chunk for chunk in chunks if chunk["source"] == "数据库.md"]
    assert all(chunk["course_id"] == 101 for chunk in db_chunks)
    assert db_chunks[0]["id"] == "doc-0-chunk-0"
    assert [chunk["chunk_index"] for chunk in db_chunks] == list(range(len(db_chunks)))
    general = [chunk for chunk in chunks if chunk["source"] == "通用.md"]
    assert general[0]["course_id"] is None


def test_is_relevant_requires_source_and_keyword():
    case = _case("R01", "数据库.md", ["ACID"])
    assert rre.is_relevant(case, {"source": "数据库.md", "content": "事务的 ACID 特性"})
    assert not rre.is_relevant(case, {"source": "数据库.md", "content": "事务的隔离级别"})
    assert not rre.is_relevant(case, {"source": "其他.md", "content": "事务的 ACID 特性"})
    empty_case = _case("O01", None, [], expect_empty=True)
    assert not rre.is_relevant(empty_case, {"source": "数据库.md", "content": "任何内容"})


def test_hit_and_reciprocal_rank_uses_top_3():
    case = _case("R01", "数据库.md", ["ACID"])
    wrong = {"source": "其他.md", "content": "无关"}
    right = {"source": "数据库.md", "content": "ACID"}
    assert rre.hit_and_reciprocal_rank(case, [right]) == (True, 1.0)
    assert rre.hit_and_reciprocal_rank(case, [wrong, right]) == (True, 0.5)
    assert rre.hit_and_reciprocal_rank(case, [wrong, wrong, wrong, right]) == (False, 0.0)
    empty_case = _case("O01", None, [], expect_empty=True)
    assert rre.hit_and_reciprocal_rank(empty_case, [right]) == (False, 0.0)


def test_upgraded_search_passes_course_ids(monkeypatch):
    captured = {}

    def fake_hybrid(question, chunks, embedding, *, course_ids=None, top_k=4, use_rerank=True):
        captured["course_ids"] = course_ids
        captured["top_k"] = top_k
        captured["use_rerank"] = use_rerank
        return {"items": [], "reranked": True, "candidates": 0}

    monkeypatch.setattr(rre.rag_service, "hybrid_search", fake_hybrid)
    rre.upgraded_search(
        _case("C01", "数据.md", ["x"], category="course_filter", course="数据结构"),
        [],
        [1.0, 0.0],
        use_rerank=False,
    )
    assert captured == {"course_ids": [102], "top_k": 4, "use_rerank": False}


def test_evaluate_compares_baseline_and_upgraded(monkeypatch):
    cases = [
        _case("R01", "db.md", ["ACID"]),
        _case("R02", "os.md", ["调度"]),
        _case("O01", None, [], expect_empty=True, category="out_of_scope"),
    ]
    chunks = [
        _chunk("doc-1-chunk-0", "db.md", "ACID 事务"),
        _chunk("doc-2-chunk-0", "os.md", "调度算法"),
    ]

    def fake_baseline(case, chunks_, embedding):
        # 改造前：R01 命中第 2 条，R02 未命中，无关问题总是返回结果
        if case["id"] == "R01":
            return [chunks_[1], chunks_[0]]
        return [chunks_[0]]

    def fake_upgraded(case, chunks_, embedding, *, use_rerank=True, top_k=4):
        # 改造后：可答用例排第 1，无关问题被阈值过滤为空
        if case["expect_empty"]:
            return {"items": [], "reranked": True, "candidates": 2}
        target = chunks_[0] if case["id"] == "R01" else chunks_[1]
        return {"items": [target], "reranked": True, "candidates": 2}

    monkeypatch.setattr(rre, "baseline_search", fake_baseline)
    monkeypatch.setattr(rre, "upgraded_search", fake_upgraded)

    result = rre.evaluate(cases, chunks, [[1.0, 0.0]] * 3)

    assert result["case_count"] == 3
    assert result["baseline"]["answerable"] == 2
    assert result["baseline"]["empty"] == 1
    assert result["baseline"]["recall_at_3"] == 0.5
    assert result["baseline"]["mrr_at_3"] == 0.25
    assert result["baseline"]["refusal_rate"] == 0.0
    assert result["upgraded"]["recall_at_3"] == 1.0
    assert result["upgraded"]["mrr_at_3"] == 1.0
    assert result["upgraded"]["refusal_rate"] == 1.0
    assert result["reranked_cases"] == 3
    assert set(result["categories"]) == {"semantic", "out_of_scope"}


def test_build_report_contains_comparison_and_misses():
    result = {
        "generated_time": "2026-12-17 18:00:00",
        "case_count": 2,
        "corpus": {"docs": 2, "chunks": 3},
        "embedding_model": "BAAI/bge-m3",
        "rerank_model": "BAAI/bge-reranker-v2-m3",
        "reranked_cases": 2,
        "thresholds": {"rerank": 0.08, "vector": 0.35},
        "baseline": {
            "recall_at_3": 0.5,
            "mrr_at_3": 0.25,
            "refusal_rate": 0.0,
            "avg_latency_ms": 0.2,
            "answerable": 1,
            "empty": 1,
        },
        "upgraded": {
            "recall_at_3": 1.0,
            "mrr_at_3": 1.0,
            "refusal_rate": 1.0,
            "avg_latency_ms": 500.0,
            "answerable": 1,
            "empty": 1,
        },
        "categories": {
            "semantic": {
                "count": 1,
                "baseline": {"recall_at_3": 0.5, "mrr_at_3": 0.25},
                "upgraded": {"recall_at_3": 1.0, "mrr_at_3": 1.0},
            }
        },
        "rows": [
            {
                "id": "R01",
                "category": "semantic",
                "query": "事务是什么",
                "expect_empty": False,
                "baseline_hit": False,
                "upgraded_hit": True,
                "baseline_sources": ["a.md"],
                "upgraded_sources": ["db.md"],
                "upgraded_scores": [0.9],
            }
        ],
    }
    report = rre.build_report(result)
    assert "# RAG 检索质量评测报告" in report
    assert "Recall@3" in report and "MRR@3" in report and "无关问题拒答率" in report
    assert "0.500" in report and "1.000" in report
    assert "改造前未命中 **1** 条：R01" in report
    assert "改造后未命中 **0** 条" in report
    assert "事务是什么" in report
