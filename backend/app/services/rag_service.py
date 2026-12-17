"""课程资料文本提取、分块与混合检索。

本模块把「一条课程资料」变成「可以按语义检索的片段」：
抽取纯文本 -> 按 500 字符分块（重叠 50）-> 调向量模型 -> 写入 Chroma（带 course_id 元数据）。

检索时不再只看向量相似度，而是：
1. 向量召回 Top-10（问题向量与片段向量的余弦相似度，片段向量来自 Chroma）；
2. BM25 召回 Top-10（对中文按二元切分、英文数字按词切分，弥补向量对精确术语不敏感）；
3. 两路结果用 RRF 融合；
4. 交给重排模型（默认 bge-reranker-v2-m3）重排，按阈值过滤低相关片段后取 Top-4；
5. 重排不可用时退回向量余弦分数过滤阈值，保证无关问题仍会返回空。
每条结果都带 chunk_id，便于溯源到具体文档与分块。
"""

import logging
import re
from collections import defaultdict
from pathlib import Path

import httpx
import numpy as np
from langchain_chroma import Chroma
from langchain_openai import OpenAIEmbeddings
from langchain_text_splitters import RecursiveCharacterTextSplitter
from rank_bm25 import BM25Okapi

from app.common.exceptions import BusinessException
from app.config import (
    KB_CHUNK_OVERLAP,
    KB_CHUNK_SIZE,
    KB_RECALL_TOP_K,
    KB_RERANK_THRESHOLD,
    KB_RRF_K,
    KB_SEARCH_TOP_K,
    KB_VECTOR_THRESHOLD,
    settings,
)

logger = logging.getLogger(__name__)

# 一次请求向量模型的片段数，避免超出服务端的批量上限
EMBED_BATCH_SIZE = 32

# 中文二元切分时过滤掉高频虚词，避免「什么」「怎么」之类的二元组干扰 BM25
_ASCII_WORD = re.compile(r"[a-z0-9_]+")
_CJK_RUN = re.compile(r"[\u4e00-\u9fff]+")
_STOP_BIGRAMS = {
    "什么",
    "怎么",
    "如何",
    "哪些",
    "请问",
    "一下",
    "这个",
    "那个",
    "可以",
    "是否",
    "以及",
    "关于",
    "我们",
    "你们",
    "哪些",
    "多少",
    "是不",
    "不是",
    "有哪",
}
_STOP_CHARS = set("的了是吗呢啊吧和与及或在有为我你他她它们这那哪个些请")


# ---------------------------------------------------------------- 文本提取


def extract_document_text(path: Path) -> str:
    """按后缀把 TXT / Markdown / PDF / DOCX 读成纯文本。"""
    if not path.is_file():
        raise BusinessException(message="文件不存在，请重新上传")

    ext = path.suffix.lower()
    try:
        if ext in {".txt", ".md"}:
            text = path.read_text(encoding="utf-8")
        elif ext == ".pdf":
            text = _read_pdf(path)
        elif ext == ".docx":
            text = _read_docx(path)
        else:
            raise BusinessException(message=f"不支持的文件类型：{ext}")
    except BusinessException:
        raise
    except Exception as exc:
        logger.exception("解析文档失败：%s", path)
        raise BusinessException(message=f"解析文档失败：{path.name}") from exc

    text = text.strip()
    if not text:
        raise BusinessException(
            message="没有从文件中提取到文字，请确认不是扫描件或空文件"
        )
    return text


def _read_pdf(path: Path) -> str:
    """逐页提取文字；纯扫描件没有文字层，会得到空串由上层提示。"""
    from pypdf import PdfReader

    reader = PdfReader(str(path))
    return "\n".join((page.extract_text() or "") for page in reader.pages)


def _read_docx(path: Path) -> str:
    """收集正文段落与表格文字（不还原版式，图表与页眉页脚不处理）。"""
    from docx import Document

    document = Document(str(path))
    blocks = [para.text for para in document.paragraphs if para.text.strip()]
    for table in document.tables:
        for row in table.rows:
            cells = [cell.text.strip() for cell in row.cells if cell.text.strip()]
            if cells:
                blocks.append(" | ".join(cells))
    return "\n".join(blocks)


# ---------------------------------------------------------------- 向量库


def _embeddings() -> OpenAIEmbeddings:
    """构造向量模型客户端；缺少密钥时明确提示，而不是等到请求时才失败。"""
    if not settings.EMBEDDING_API_KEY.strip():
        raise BusinessException(
            message="未配置 EMBEDDING_API_KEY，请在 backend/.env 填写向量模型密钥"
        )
    return OpenAIEmbeddings(
        api_key=settings.EMBEDDING_API_KEY,
        base_url=settings.EMBEDDING_BASE_URL,
        model=settings.EMBEDDING_MODEL,
        # bge-m3 等兼容接口不接受按 token 预切分的入参
        check_embedding_ctx_length=False,
        chunk_size=EMBED_BATCH_SIZE,
    )


def _connect_hint() -> str:
    """连接失败时的统一提示，避免把 SDK 原始异常抛给页面。"""
    return (
        "Chroma 向量库不可用，请先在 backend 目录启动："
        f"chroma run --path data/chroma --port {settings.CHROMA_PORT}"
    )


def get_vectorstore() -> Chroma:
    """连接共享的 Chroma 服务，按需创建集合。"""
    try:
        return Chroma(
            collection_name=settings.CHROMA_COLLECTION,
            embedding_function=_embeddings(),
            host=settings.CHROMA_HOST,
            port=settings.CHROMA_PORT,
        )
    except BusinessException:
        raise
    except Exception as exc:
        # 服务没启动是常见情况，用 warning 即可，不必每次打整段堆栈
        logger.warning("连接 Chroma 失败：%s", exc)
        raise BusinessException(message=_connect_hint()) from exc


def _raw_store() -> Chroma:
    """不带向量模型的客户端：只做删除、全量读取等不需要向量化的操作。"""
    try:
        return Chroma(
            collection_name=settings.CHROMA_COLLECTION,
            host=settings.CHROMA_HOST,
            port=settings.CHROMA_PORT,
        )
    except Exception as exc:
        # 服务没启动是常见情况，用 warning 即可，不必每次打整段堆栈
        logger.warning("连接 Chroma 失败：%s", exc)
        raise BusinessException(message=_connect_hint()) from exc


def _split_text(text: str) -> list[str]:
    """按 500 字符切块，相邻块保留 50 字符重叠，避免答案被切断。"""
    splitter = RecursiveCharacterTextSplitter(
        chunk_size=KB_CHUNK_SIZE,
        chunk_overlap=KB_CHUNK_OVERLAP,
        separators=["\n\n", "\n", "。", "；", "，", " ", ""],
    )
    return [chunk.strip() for chunk in splitter.split_text(text) if chunk.strip()]


def _parse_course_id(value) -> int | None:
    """Chroma 元数据只存基础类型，这里把 course_id 还原成 int 或 None。"""
    if value is None or value == "":
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _load_chunks(store: Chroma) -> list[dict]:
    """读取集合内全部片段（正文、元数据与向量），供进程内精确召回与 BM25 使用。

    课程资料规模较小（通常几十到几百个片段），每次检索全量拉取做精确余弦与 BM25
    比维护跨进程缓存更简单，也不存在 MCP 与 FastAPI 两个进程缓存不一致的问题；
    资料规模继续增长后可替换为 Chroma 的 ANN 检索 + 独立全文索引。
    """
    data = store.get(include=["documents", "metadatas", "embeddings"])
    ids = list(data.get("ids") or [])
    documents = list(data.get("documents") or [])
    metadatas = list(data.get("metadatas") or [])
    embeddings = data.get("embeddings")
    if embeddings is None:
        embeddings = [None] * len(ids)
    else:
        embeddings = list(embeddings)

    chunks: list[dict] = []
    for index, chunk_id in enumerate(ids):
        metadata = metadatas[index] if index < len(metadatas) else {}
        metadata = metadata or {}
        embedding = embeddings[index] if index < len(embeddings) else None
        if embedding is not None:
            embedding = [float(value) for value in embedding]
        chunks.append(
            {
                "id": str(chunk_id),
                "content": documents[index] if index < len(documents) else "",
                "source": str(metadata.get("source", "")),
                "doc_id": str(metadata.get("doc_id", "")),
                "course_id": _parse_course_id(metadata.get("course_id")),
                "chunk_index": _parse_course_id(metadata.get("chunk_index")) or 0,
                "embedding": embedding,
            }
        )
    return chunks


def delete_by_doc_id(doc_id: int) -> None:
    """删除某份文档的全部片段（删除文件、重新入库前先清理旧向量）。"""
    # 这里只需要删数据，不参与向量化，因此不传 embedding_function，
    # 以免在没有配置向量密钥时也无法删除
    _raw_store().delete(where={"doc_id": str(doc_id)})


def prepare_chunks(path: Path) -> list[str]:
    """解析文档并切分为检索片段（入库第一阶段，不调用向量模型）。"""
    text = extract_document_text(path)
    chunks = _split_text(text)
    if not chunks:
        raise BusinessException(message="文档内容过短，无法切分为可检索的片段")
    return chunks


def embed_chunks(
    doc_id: int, source: str, chunks: list[str], course_id: int | None = None
) -> int:
    """把已切好的片段写入共享向量库（入库第二阶段），返回写入的片段数。

    元数据包含 doc_id / chunk_index / course_id，检索时可据此按课程过滤并溯源；
    写入前先清理同一 doc_id 的旧片段，保证重复入库不会产生重复向量。
    """
    if not chunks:
        raise BusinessException(message="文档内容过短，无法切分为可检索的片段")
    ids = [f"doc-{doc_id}-chunk-{index}" for index in range(len(chunks))]
    metadatas = [
        {
            "source": source,
            "scope": "kb",
            "doc_id": str(doc_id),
            "chunk_index": str(index),
            "course_id": "" if course_id is None else str(course_id),
        }
        for index, _ in enumerate(chunks)
    ]
    try:
        delete_by_doc_id(doc_id)
        get_vectorstore().add_texts(texts=chunks, metadatas=metadatas, ids=ids)
    except BusinessException:
        raise
    except Exception as exc:
        logger.exception("写入向量库失败：doc_id=%s", doc_id)
        raise BusinessException(message=_connect_hint()) from exc
    return len(chunks)


def ingest_kb_file(
    path: Path, source: str, doc_id: int, course_id: int | None = None
) -> int:
    """同步完成解析与向量化（供评测脚本/命令行工具复用）。

    接口上传走 ingest_service 的两阶段状态机，内部同样调用 prepare_chunks 与 embed_chunks。
    """
    chunks = prepare_chunks(path)
    return embed_chunks(doc_id, source, chunks, course_id=course_id)


# ---------------------------------------------------------------- 混合检索


def tokenize(text: str) -> list[str]:
    """BM25 分词：英文数字按词、中文按二元切分，并过滤常见虚词。"""
    lowered = (text or "").lower()
    tokens: list[str] = []
    for word in _ASCII_WORD.findall(lowered):
        if word not in _STOP_BIGRAMS:
            tokens.append(word)
    for run in _CJK_RUN.findall(lowered):
        if len(run) == 1:
            if run not in _STOP_CHARS:
                tokens.append(run)
            continue
        for index in range(len(run) - 1):
            bigram = run[index : index + 2]
            if bigram in _STOP_BIGRAMS:
                continue
            if bigram[0] in _STOP_CHARS and bigram[1] in _STOP_CHARS:
                continue
            tokens.append(bigram)
    return tokens


def bm25_rank(query: str, chunks: list[dict], top_k: int = KB_RECALL_TOP_K) -> list[str]:
    """BM25 召回：返回得分大于 0 的前 top_k 个片段 ID（按分数倒序）。"""
    if not chunks:
        return []
    query_tokens = tokenize(query)
    if not query_tokens:
        return []
    corpus = [tokenize(chunk["content"]) for chunk in chunks]
    if not any(corpus):
        return []
    bm25 = BM25Okapi(corpus)
    scores = bm25.get_scores(query_tokens)
    ranked = sorted(
        (
            (chunks[index]["id"], float(scores[index]))
            for index in range(len(chunks))
            if scores[index] > 0
        ),
        key=lambda pair: (-pair[1], pair[0]),
    )
    return [chunk_id for chunk_id, _ in ranked[:top_k]]


def vector_scores(
    query_embedding: list[float] | None, chunks: list[dict]
) -> dict[str, float]:
    """计算问题向量与每个片段向量的余弦相似度；缺少向量或维度不一致时跳过。"""
    if query_embedding is None:
        return {}
    query_vec = np.asarray(query_embedding, dtype=float).ravel()
    query_norm = float(np.linalg.norm(query_vec))
    if query_norm == 0:
        return {}

    valid: list[tuple[dict, np.ndarray]] = []
    for chunk in chunks:
        embedding = chunk.get("embedding")
        if embedding is None:
            continue
        vec = np.asarray(embedding, dtype=float).ravel()
        if vec.shape != query_vec.shape:
            continue
        valid.append((chunk, vec))
    if not valid:
        return {}

    matrix = np.vstack([vec for _, vec in valid])
    norms = np.linalg.norm(matrix, axis=1) * query_norm
    dots = matrix @ query_vec
    safe_norms = np.where(norms > 0, norms, 1.0)
    similarities = np.where(norms > 0, dots / safe_norms, 0.0)
    return {
        chunk["id"]: float(similarity)
        for (chunk, _), similarity in zip(valid, similarities)
    }


def vector_rank(
    query_embedding: list[float] | None,
    chunks: list[dict],
    top_k: int = KB_RECALL_TOP_K,
) -> list[str]:
    """向量召回：按余弦相似度倒序返回前 top_k 个片段 ID。"""
    scores = vector_scores(query_embedding, chunks)
    ordered = sorted(scores.items(), key=lambda pair: (-pair[1], pair[0]))
    return [chunk_id for chunk_id, _ in ordered[:top_k]]


def rrf_fuse(rankings: list[list[str]], k: int = KB_RRF_K) -> list[str]:
    """RRF 融合多路召回：score = Σ 1 / (k + rank)，rank 从 1 开始。"""
    scores: dict[str, float] = defaultdict(float)
    for ranking in rankings:
        for rank, chunk_id in enumerate(ranking, start=1):
            scores[chunk_id] += 1.0 / (k + rank)
    return sorted(scores, key=lambda chunk_id: (-scores[chunk_id], chunk_id))


def _rerank_scores(question: str, documents: list[str]) -> list[float] | None:
    """调用重排模型给候选片段打分，返回与 documents 等长的分数列表。

    未配置密钥/关闭重排/接口异常时返回 None，由上层退回向量分数过滤，
    保证重排服务不可用时检索仍然可用。
    """
    if not settings.RERANK_ENABLED:
        return None
    api_key = settings.RERANK_API_KEY.strip() or settings.EMBEDDING_API_KEY.strip()
    if not api_key or not documents:
        return None

    url = settings.RERANK_BASE_URL.rstrip("/") + "/rerank"
    payload = {
        "model": settings.RERANK_MODEL,
        "query": question,
        "documents": documents,
        "top_n": len(documents),
    }
    try:
        response = httpx.post(
            url,
            headers={"Authorization": f"Bearer {api_key}"},
            json=payload,
            timeout=settings.RERANK_TIMEOUT,
        )
        response.raise_for_status()
        results = response.json().get("results") or []
    except Exception:
        logger.warning("重排模型调用失败，退回向量分数过滤", exc_info=True)
        return None

    scores = [0.0] * len(documents)
    for item in results:
        index = item.get("index")
        if isinstance(index, int) and 0 <= index < len(documents):
            try:
                scores[index] = float(item.get("relevance_score", 0.0))
            except (TypeError, ValueError):
                scores[index] = 0.0
    return scores


def _filter_by_course(
    chunks: list[dict], course_ids: list[int] | None
) -> list[dict]:
    """按课程缩小范围：保留指定课程的资料，以及未绑定课程的通用资料。"""
    if not course_ids:
        return chunks
    allowed = set(course_ids)
    return [
        chunk
        for chunk in chunks
        if chunk.get("course_id") is None or chunk.get("course_id") in allowed
    ]


def _public_item(chunk: dict, score: float) -> dict:
    """对外返回的片段结构：带 chunk_id、来源、原文、所属课程与分数。"""
    return {
        "chunk_id": chunk["id"],
        "doc_id": chunk.get("doc_id", ""),
        "chunk_index": chunk.get("chunk_index", 0),
        "source": chunk.get("source", ""),
        "content": chunk.get("content", ""),
        "course_id": chunk.get("course_id"),
        "score": round(float(score), 4),
    }


def hybrid_search(
    question: str,
    chunks: list[dict],
    query_embedding: list[float] | None,
    *,
    course_ids: list[int] | None = None,
    top_k: int = KB_SEARCH_TOP_K,
    use_rerank: bool = True,
) -> dict:
    """混合检索主流程：课程过滤 -> BM25/向量各 Top-10 -> RRF -> 重排 -> 阈值 -> Top-k。

    输入 chunks 需包含 id / content / source / course_id / embedding 字段，
    返回 {"items": [...], "reranked": bool, "candidates": int}。
    """
    filtered = _filter_by_course(chunks, course_ids)
    if not filtered:
        return {"items": [], "reranked": False, "candidates": 0}

    scores_by_id = vector_scores(query_embedding, filtered)
    vector_ids = [
        chunk_id
        for chunk_id, _ in sorted(
            scores_by_id.items(), key=lambda pair: (-pair[1], pair[0])
        )[:KB_RECALL_TOP_K]
    ]
    bm25_ids = bm25_rank(question, filtered, KB_RECALL_TOP_K)
    fused_ids = rrf_fuse([vector_ids, bm25_ids], KB_RRF_K)[:KB_RECALL_TOP_K]

    by_id = {chunk["id"]: chunk for chunk in filtered}
    candidates = [by_id[chunk_id] for chunk_id in fused_ids if chunk_id in by_id]
    if not candidates:
        return {"items": [], "reranked": False, "candidates": 0}

    reranked = False
    rerank_scores = None
    if use_rerank:
        rerank_scores = _rerank_scores(
            question, [chunk["content"] for chunk in candidates]
        )
    if rerank_scores is not None:
        reranked = True
        scored = list(zip(candidates, rerank_scores))
        threshold = KB_RERANK_THRESHOLD
    else:
        scored = [
            (chunk, scores_by_id.get(chunk["id"], 0.0)) for chunk in candidates
        ]
        threshold = KB_VECTOR_THRESHOLD

    kept = [(chunk, score) for chunk, score in scored if score >= threshold]
    kept.sort(key=lambda pair: (-pair[1], pair[0]["id"]))
    items = [_public_item(chunk, score) for chunk, score in kept[:top_k]]
    return {"items": items, "reranked": reranked, "candidates": len(candidates)}


def search_docs(query: str, course_ids: list[int] | None = None) -> dict:
    """检索课程资料：失败返回 error，无关问题在阈值过滤后返回空列表。"""
    question = (query or "").strip()
    if not question:
        return {"ok": False, "error": "检索问题不能为空", "items": []}

    try:
        store = get_vectorstore()
        chunks = _load_chunks(store)
        if not chunks:
            return {"ok": True, "items": [], "reranked": False, "candidates": 0}
        query_embedding = _embeddings().embed_query(question)
        result = hybrid_search(
            question, chunks, query_embedding, course_ids=course_ids
        )
    except BusinessException as exc:
        return {"ok": False, "error": exc.message, "items": []}
    except Exception:
        logger.exception("检索课程资料失败")
        return {"ok": False, "error": "资料检索服务异常，请查看后端日志", "items": []}

    return {
        "ok": True,
        "items": result["items"],
        "reranked": result["reranked"],
        "candidates": result["candidates"],
    }
