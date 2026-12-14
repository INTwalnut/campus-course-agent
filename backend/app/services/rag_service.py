"""课程资料文本提取、分块与向量检索。

本模块把「一条课程资料」变成「可以按语义检索的片段」：
抽取纯文本 -> 按 500 字符分块（重叠 50）-> 调向量模型 -> 写入 Chroma。
检索时把问题同样向量化，取最相近的若干片段返回原文与来源文件名。
"""

import logging
from pathlib import Path

from langchain_chroma import Chroma
from langchain_openai import OpenAIEmbeddings
from langchain_text_splitters import RecursiveCharacterTextSplitter

from app.common.exceptions import BusinessException
from app.config import (
    KB_CHUNK_OVERLAP,
    KB_CHUNK_SIZE,
    KB_SEARCH_TOP_K,
    settings,
)

logger = logging.getLogger(__name__)

# 一次请求向量模型的片段数，避免超出服务端的批量上限
EMBED_BATCH_SIZE = 32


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
    """不带向量模型的客户端：只做删除等不需要向量化的操作。"""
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


def delete_by_doc_id(doc_id: int) -> None:
    """删除某份文档的全部片段（删除文件、重新入库前先清理旧向量）。"""
    # 这里只需要删数据，不参与向量化，因此不传 embedding_function，
    # 以免在没有配置向量密钥时也无法删除
    _raw_store().delete(where={"doc_id": str(doc_id)})


def ingest_kb_file(path: Path, source: str, doc_id: int) -> int:
    """把一份资料写入共享向量库，返回写入的片段数。"""
    text = extract_document_text(path)
    chunks = _split_text(text)
    if not chunks:
        raise BusinessException(message="文档内容过短，无法切分为可检索的片段")

    ids = [f"doc-{doc_id}-chunk-{index}" for index in range(len(chunks))]
    metadatas = [
        # scope 便于以后把课程资料与其他来源的向量区分开
        {"source": source, "scope": "kb", "doc_id": str(doc_id)}
        for _ in chunks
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


def search_docs(query: str) -> dict:
    """检索最相近的 3 个片段，区分「服务失败」与「没有可用片段」。"""
    question = (query or "").strip()
    if not question:
        return {"ok": False, "error": "检索问题不能为空", "items": []}

    try:
        documents = get_vectorstore().similarity_search(
            question, k=KB_SEARCH_TOP_K
        )
    except BusinessException as exc:
        return {"ok": False, "error": exc.message, "items": []}
    except Exception:
        logger.exception("检索课程资料失败")
        return {"ok": False, "error": "资料检索服务异常，请查看后端日志", "items": []}

    items = [
        {
            "content": doc.page_content,
            "source": doc.metadata.get("source", ""),
        }
        for doc in documents
    ]
    return {"ok": True, "items": items}
