"""入库任务派发：进程内 BackgroundTasks 或 Redis 列表队列。

两种后端的业务状态机完全一致（状态落在 kb_documents 上），切换只需改
INGEST_QUEUE_BACKEND：
- local：响应发出后由 FastAPI BackgroundTasks 在进程内执行。零外部依赖，适合开发与
  单实例部署；局限是随进程重启丢失、无法多进程/多实例消费；
- redis：上传只把文档 ID 写入 Redis 列表，由独立进程 python ingest_worker.py 消费，
  可水平扩展多个 worker；投递失败时退回进程内后台任务，避免文档永远停在 pending。
"""

import logging

from app.common.exceptions import BusinessException
from app.config import settings
from app.services import ingest_service

logger = logging.getLogger(__name__)


def backend() -> str:
    return (settings.INGEST_QUEUE_BACKEND or "local").strip().lower()


def get_redis():
    """按配置创建 Redis 客户端；只有启用 redis 后端时才会导入 redis 依赖。"""
    url = (settings.REDIS_URL or "").strip()
    if not url:
        raise BusinessException(
            message="已启用 Redis 入库队列，但未配置 REDIS_URL"
        )
    try:
        import redis
    except ImportError as exc:  # pragma: no cover - 依赖缺失时的提示
        raise BusinessException(
            message="缺少 redis 依赖，请先执行 pip install -r requirements.txt"
        ) from exc
    return redis.Redis.from_url(
        url, decode_responses=True, socket_connect_timeout=5
    )


def enqueue(background_tasks, doc_ids: list[int]) -> None:
    """把文档 ID 投递到入库队列；background_tasks 为空时 local 后端直接同步执行。"""
    ids = [int(doc_id) for doc_id in doc_ids]
    if not ids:
        return
    if backend() == "redis":
        try:
            client = get_redis()
            for doc_id in ids:
                client.rpush(settings.INGEST_REDIS_QUEUE, doc_id)
            return
        except Exception:
            logger.warning(
                "投递 Redis 入库队列失败，退回进程内后台任务", exc_info=True
            )
    for doc_id in ids:
        if background_tasks is not None:
            background_tasks.add_task(ingest_service.run_ingest, doc_id)
        else:
            ingest_service.run_ingest(doc_id)


def pop_task(timeout: int = 5) -> int | None:
    """worker 从 Redis 列表阻塞取出一条任务；超时返回 None，非法内容记日志后跳过。"""
    client = get_redis()
    item = client.blpop(settings.INGEST_REDIS_QUEUE, timeout=timeout)
    if not item:
        return None
    _, raw = item
    try:
        return int(raw)
    except (TypeError, ValueError):
        logger.warning("忽略无法解析的入库队列项：%r", raw)
        return None
