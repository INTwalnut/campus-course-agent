#!/usr/bin/env python
"""RAG 检索质量离线评测脚本。

用法（在 backend 目录下）：
    python eval/run_retrieval_eval.py
    python eval/run_retrieval_eval.py --no-rerank
    python eval/run_retrieval_eval.py --out ../docs/retrieval-eval-report.md

流程：
1. 用 eval/retrieval_docs.py 的模拟课程资料按与线上一致的分块参数（500 字 / 重叠 50）切块；
2. 用真实 bge-m3 向量模型对片段与问题向量化（结果只保存在内存，不写 Chroma）；
3. 同一份 golden set（eval/retrieval_cases.jsonl）分别跑两套检索：
   - 改造前：纯向量相似度 Top-3，不做课程过滤、不做阈值与重排；
   - 改造后：直接调用线上 rag_service.hybrid_search（课程过滤 -> BM25/向量各 Top-10 ->
     RRF 融合 -> bge-reranker 重排 -> 阈值过滤 -> Top-4）；
4. 统计 Recall@3、MRR@3、无关问题拒答率与检索阶段耗时，输出 Markdown 报告并写入
   eval/retrieval_last_result.json（run_eval.py 生成总报告时会读取该文件附上对比表）。

说明：
- 需要 backend/.env 配置可用的 EMBEDDING_API_KEY（bge-m3），RERANK_API_KEY 留空时沿用
  同一密钥调用 bge-reranker-v2-m3；接口不可用会自动退回向量分数过滤并在报告中标注。
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from collections import defaultdict
from datetime import datetime
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent
EVAL_DIR = Path(__file__).resolve().parent
for path in (BACKEND_DIR, EVAL_DIR):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

from app.config import (  # noqa: E402
    KB_RERANK_THRESHOLD,
    KB_SEARCH_TOP_K,
    KB_VECTOR_THRESHOLD,
    settings,
)
from app.services import rag_service  # noqa: E402
from retrieval_docs import RETRIEVAL_DOCS, course_id_of  # noqa: E402

CATEGORY_LABELS = {
    "semantic": "语义问法",
    "keyword": "术语/缩写",
    "course_filter": "按课程过滤",
    "out_of_scope": "无关/库外问题",
}
TOP_K = 3


def load_cases(path: Path) -> list[dict]:
    """读取 golden set（每行一条 JSON）。"""
    cases = []
    with open(path, encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if line:
                cases.append(json.loads(line))
    return cases


def build_chunks(docs: list[dict]) -> list[dict]:
    """把模拟语料按线上分块规则切成片段，结构与 rag_service._load_chunks 保持一致。"""
    chunks: list[dict] = []
    for doc_index, doc in enumerate(docs):
        pieces = rag_service._split_text(doc["content"])
        for chunk_index, piece in enumerate(pieces):
            chunks.append(
                {
                    "id": f"doc-{doc_index}-chunk-{chunk_index}",
                    "content": piece,
                    "source": doc["source"],
                    "doc_id": str(doc_index),
                    "course_id": course_id_of(doc.get("course")),
                    "chunk_index": chunk_index,
                    "embedding": None,
                }
            )
    return chunks


def is_relevant(case: dict, item: dict) -> bool:
    """判断片段是否命中标注：来源文件名一致，且包含任一期望关键词。"""
    if case.get("expect_empty"):
        return False
    if item.get("source") != case.get("expected_source"):
        return False
    keywords = case.get("expected_keywords") or []
    if not keywords:
        return True
    content = item.get("content", "")
    return any(keyword in content for keyword in keywords)


def hit_and_reciprocal_rank(case: dict, ranked: list[dict], k: int = TOP_K) -> tuple[bool, float]:
    """在排名前 k 的结果里找第一个相关片段，返回 (是否命中, 倒数排名)。"""
    if case.get("expect_empty"):
        return False, 0.0
    for rank, item in enumerate(ranked[:k], start=1):
        if is_relevant(case, item):
            return True, 1.0 / rank
    return False, 0.0


def baseline_search(case: dict, chunks: list[dict], query_embedding: list[float]) -> list[dict]:
    """改造前检索：纯向量 Top-3，不按课程过滤、不设阈值、不重排。"""
    scores = rag_service.vector_scores(query_embedding, chunks)
    ordered = sorted(scores.items(), key=lambda pair: (-pair[1], pair[0]))[:TOP_K]
    by_id = {chunk["id"]: chunk for chunk in chunks}
    return [by_id[chunk_id] for chunk_id, _ in ordered if chunk_id in by_id]


def upgraded_search(
    case: dict,
    chunks: list[dict],
    query_embedding: list[float],
    *,
    use_rerank: bool = True,
    top_k: int = KB_SEARCH_TOP_K,
) -> dict:
    """改造后检索：直接复用线上 hybrid_search（含课程过滤、RRF 与重排）。"""
    course_ids = None
    if case.get("course"):
        course_id = course_id_of(case["course"])
        course_ids = [course_id] if course_id is not None else None
    return rag_service.hybrid_search(
        case["query"],
        chunks,
        query_embedding,
        course_ids=course_ids,
        top_k=top_k,
        use_rerank=use_rerank,
    )


def _metric_summary(rows: list[dict], prefix: str) -> dict:
    answerable = [row for row in rows if not row["expect_empty"]]
    empty = [row for row in rows if row["expect_empty"]]

    recall = (
        sum(1 for row in answerable if row[f"{prefix}_hit"]) / len(answerable)
        if answerable
        else 0.0
    )
    mrr = (
        sum(row[f"{prefix}_rr"] for row in answerable) / len(answerable)
        if answerable
        else 0.0
    )
    refusal = (
        sum(1 for row in empty if row[f"{prefix}_refused"]) / len(empty)
        if empty
        else 0.0
    )
    latency = (
        sum(row[f"{prefix}_latency_ms"] for row in rows) / len(rows) if rows else 0.0
    )
    return {
        "recall_at_3": round(recall, 4),
        "mrr_at_3": round(mrr, 4),
        "refusal_rate": round(refusal, 4),
        "avg_latency_ms": round(latency, 1),
        "answerable": len(answerable),
        "empty": len(empty),
    }


def evaluate(
    cases: list[dict],
    chunks: list[dict],
    query_embeddings: list[list[float]],
    *,
    use_rerank: bool = True,
) -> dict:
    """对 golden set 逐条跑两套检索并汇总指标。"""
    rows: list[dict] = []
    reranked_count = 0
    for case, embedding in zip(cases, query_embeddings):
        start = time.perf_counter()
        baseline_items = baseline_search(case, chunks, embedding)
        baseline_latency = (time.perf_counter() - start) * 1000

        start = time.perf_counter()
        upgraded = upgraded_search(
            case, chunks, embedding, use_rerank=use_rerank
        )
        upgraded_latency = (time.perf_counter() - start) * 1000
        if upgraded.get("reranked"):
            reranked_count += 1

        baseline_hit, baseline_rr = hit_and_reciprocal_rank(case, baseline_items)
        upgraded_hit, upgraded_rr = hit_and_reciprocal_rank(
            case, upgraded["items"]
        )
        rows.append(
            {
                "id": case["id"],
                "category": case["category"],
                "query": case["query"],
                "course": case.get("course"),
                "expect_empty": bool(case.get("expect_empty")),
                "expected_source": case.get("expected_source"),
                "baseline_hit": baseline_hit,
                "baseline_rr": baseline_rr,
                "baseline_refused": len(baseline_items) == 0,
                "baseline_latency_ms": round(baseline_latency, 1),
                "baseline_sources": [item.get("source") for item in baseline_items],
                "upgraded_hit": upgraded_hit,
                "upgraded_rr": upgraded_rr,
                "upgraded_refused": len(upgraded["items"]) == 0,
                "upgraded_latency_ms": round(upgraded_latency, 1),
                "upgraded_sources": [item.get("source") for item in upgraded["items"]],
                "upgraded_scores": [item.get("score") for item in upgraded["items"]],
                "candidates": upgraded.get("candidates", 0),
            }
        )

    categories = sorted({row["category"] for row in rows})
    per_category = {}
    for category in categories:
        subset = [row for row in rows if row["category"] == category]
        per_category[category] = {
            "count": len(subset),
            "baseline": _metric_summary(subset, "baseline"),
            "upgraded": _metric_summary(subset, "upgraded"),
        }

    return {
        "generated_time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "case_count": len(rows),
        "corpus": {"docs": len(RETRIEVAL_DOCS), "chunks": len(chunks)},
        "embedding_model": settings.EMBEDDING_MODEL,
        "rerank_model": settings.RERANK_MODEL if use_rerank else "",
        "reranked_cases": reranked_count,
        "thresholds": {
            "rerank": KB_RERANK_THRESHOLD,
            "vector": KB_VECTOR_THRESHOLD,
        },
        "baseline": _metric_summary(rows, "baseline"),
        "upgraded": _metric_summary(rows, "upgraded"),
        "categories": per_category,
        "rows": rows,
    }


def _percent(value: float) -> str:
    return f"{value * 100:.1f}%"


def _delta(before: float, after: float, *, percent: bool = True) -> str:
    diff = after - before
    if percent:
        return f"{diff * 100:+.1f} 个百分点"
    return f"{diff:+.1f} ms"


def build_report(result: dict) -> str:
    """生成 Markdown 格式的检索评测报告。"""
    before = result["baseline"]
    after = result["upgraded"]
    lines = [
        "# RAG 检索质量评测报告",
        "",
        f"> 生成时间：{result['generated_time']}",
        f"> 向量模型：`{result['embedding_model']}`；重排模型：`{result['rerank_model'] or '未启用'}`"
        f"（{result['reranked_cases']}/{result['case_count']} 条用例成功重排）",
        f"> 语料：{result['corpus']['docs']} 份模拟课程资料，按 500 字 / 重叠 50 切分为 "
        f"{result['corpus']['chunks']} 个片段；用例集：`retrieval_cases.jsonl` 共 "
        f"{result['case_count']} 条",
        "> 改造前：纯向量余弦相似度 Top-3，不做课程过滤、阈值与重排；"
        "改造后：课程过滤 -> BM25/向量各 Top-10 -> RRF(k=60) -> bge-reranker 重排 -> 阈值过滤 -> Top-4",
        "",
        "## 指标对比",
        "",
        "| 指标 | 改造前 | 改造后 | 变化 | 口径 |",
        "|---|---|---|---|---|",
        f"| Recall@3 | {before['recall_at_3']:.3f} | {after['recall_at_3']:.3f} | "
        f"{_delta(before['recall_at_3'], after['recall_at_3'])} | "
        f"{before['answerable']} 条可答用例中，Top-3 命中标注片段的比例 |",
        f"| MRR@3 | {before['mrr_at_3']:.3f} | {after['mrr_at_3']:.3f} | "
        f"{_delta(before['mrr_at_3'], after['mrr_at_3'])} | "
        "首个相关片段排名的倒数均值（只看 Top-3） |",
        f"| 无关问题拒答率 | {_percent(before['refusal_rate'])} | {_percent(after['refusal_rate'])} | "
        f"{_delta(before['refusal_rate'], after['refusal_rate'])} | "
        f"{before['empty']} 条库外/无关问题中，返回空结果（低于阈值）的比例 |",
        f"| 检索阶段平均耗时 | {before['avg_latency_ms']:.1f} ms | "
        f"{after['avg_latency_ms']:.1f} ms | "
        f"{_delta(before['avg_latency_ms'], after['avg_latency_ms'], percent=False)} | "
        "不含问题向量化的进程内检索耗时（改造后含重排接口调用） |",
        "",
        "## 分类别结果",
        "",
        "| 分类 | 用例数 | 改造前 Recall@3 / MRR@3 | 改造后 Recall@3 / MRR@3 |",
        "|---|---|---|---|",
    ]
    for category, data in result["categories"].items():
        label = CATEGORY_LABELS.get(category, category)
        b = data["baseline"]
        a = data["upgraded"]
        lines.append(
            f"| {label}（`{category}`） | {data['count']} | "
            f"{b['recall_at_3']:.3f} / {b['mrr_at_3']:.3f} | "
            f"{a['recall_at_3']:.3f} / {a['mrr_at_3']:.3f} |"
        )

    misses = [row for row in result["rows"] if not row["expect_empty"] and not row["upgraded_hit"]]
    baseline_misses = [
        row for row in result["rows"] if not row["expect_empty"] and not row["baseline_hit"]
    ]
    lines.extend(
        [
            "",
            "## 未命中用例明细",
            "",
            f"- 改造前未命中 **{len(baseline_misses)}** 条："
            + (
                "、".join(row["id"] for row in baseline_misses)
                if baseline_misses
                else "无"
            ),
            f"- 改造后未命中 **{len(misses)}** 条："
            + ("、".join(row["id"] for row in misses) if misses else "无"),
        ]
    )
    if baseline_misses:
        lines.append("")
        lines.append("| 用例 | 问题 | 改造前 Top-3 来源 | 改造后 Top-4 来源（分数） |")
        lines.append("|---|---|---|---|")
        for row in baseline_misses:
            scores = ", ".join(
                f"{score:.2f}" for score in row["upgraded_scores"] if score is not None
            )
            lines.append(
                f"| {row['id']} | {row['query']} | "
                f"{'、'.join(row['baseline_sources']) or '空'} | "
                f"{'、'.join(row['upgraded_sources']) or '空'}（{scores or '-'}） |"
            )

    lines.extend(
        [
            "",
            "## 指标口径",
            "",
            "- **相关片段**：来源文件名等于用例标注的 `expected_source`，且包含任一 `expected_keywords`"
            "（用于区分同一文档的不同分块）；无关问题（`expect_empty=true`）没有相关片段。",
            "- **Recall@3**：可答用例中，最终返回结果的前 3 条内至少命中一个相关片段的比例；"
            "改造后线上返回 Top-4，这里截断到前 3 条与改造前同口径比较。",
            "- **MRR@3**：可答用例中第一个相关片段排名倒数的平均值，未命中记 0。",
            "- **无关问题拒答率**：库外/无关问题中检索结果为空的比例；改造前没有阈值，"
            "无论如何都会返回 Top-3，因此通常为 0%。",
            "- **阈值**：重排可用时按重排分数 "
            f"≥ {result['thresholds']['rerank']} 过滤，重排不可用时按向量余弦 ≥ "
            f"{result['thresholds']['vector']} 过滤。",
            "",
            "## 结论",
            "",
            f"- 同一份 {result['case_count']} 条 golden set 上，Recall@3 从 "
            f"{before['recall_at_3']:.3f} 变为 {after['recall_at_3']:.3f}，MRR@3 从 "
            f"{before['mrr_at_3']:.3f} 变为 {after['mrr_at_3']:.3f}，无关问题拒答率从 "
            f"{_percent(before['refusal_rate'])} 提升到 {_percent(after['refusal_rate'])}。",
            "- 代价是改造后每条检索多一次重排接口调用（约 "
            f"{after['avg_latency_ms']:.0f} ms），换来精确术语召回、课程范围收敛与无关问题拦截；"
            "重排不可用时会自动退回向量分数过滤，不影响服务可用性。",
            "- 该报告由 `backend/eval/run_retrieval_eval.py` 生成，`run_eval.py` 生成总报告时会"
            "读取 `eval/retrieval_last_result.json` 附上同一份对比结果。",
        ]
    )
    return "\n".join(lines) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description="RAG 检索质量离线评测")
    parser.add_argument(
        "--cases",
        default=str(EVAL_DIR / "retrieval_cases.jsonl"),
        help="用例文件路径（默认 backend/eval/retrieval_cases.jsonl）",
    )
    parser.add_argument(
        "--out",
        default=str(BACKEND_DIR.parent / "docs" / "retrieval-eval-report.md"),
        help="Markdown 报告输出路径（默认 docs/retrieval-eval-report.md）",
    )
    parser.add_argument(
        "--json-out",
        default=str(EVAL_DIR / "retrieval_last_result.json"),
        help="逐条结果 JSON 输出路径（供 run_eval.py 读取）",
    )
    parser.add_argument(
        "--no-rerank",
        action="store_true",
        help="关闭重排（用于对比仅混合召回 + 向量阈值的效果）",
    )
    args = parser.parse_args()

    cases = load_cases(Path(args.cases))
    chunks = build_chunks(RETRIEVAL_DOCS)
    print(
        f"语料：{len(RETRIEVAL_DOCS)} 份资料 / {len(chunks)} 个片段；用例：{len(cases)} 条"
    )

    embeddings = rag_service._embeddings()
    print("正在向量化语料与问题…")
    doc_vectors = embeddings.embed_documents([chunk["content"] for chunk in chunks])
    query_vectors = embeddings.embed_documents([case["query"] for case in cases])
    for chunk, vector in zip(chunks, doc_vectors):
        chunk["embedding"] = [float(value) for value in vector]

    result = evaluate(
        cases, chunks, query_vectors, use_rerank=not args.no_rerank
    )
    report = build_report(result)
    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(report, encoding="utf-8")
    json_path = Path(args.json_out)
    json_path.parent.mkdir(parents=True, exist_ok=True)
    json_path.write_text(
        json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    before = result["baseline"]
    after = result["upgraded"]
    print(
        f"完成：Recall@3 {before['recall_at_3']:.3f} -> {after['recall_at_3']:.3f}，"
        f"MRR@3 {before['mrr_at_3']:.3f} -> {after['mrr_at_3']:.3f}，"
        f"拒答率 {_percent(before['refusal_rate'])} -> {_percent(after['refusal_rate'])}"
    )
    print(f"报告已写入：{out_path}")


if __name__ == "__main__":
    main()
