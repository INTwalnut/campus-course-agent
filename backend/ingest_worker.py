"""独立的异步入库 worker（Redis 队列后端）。

用法（在 backend 目录激活虚拟环境后执行，需设置 PYTHONPATH=.）：

    python ingest_worker.py            # 常驻消费，Ctrl+C 退出
    python ingest_worker.py --once     # 只处理一条任务后退出（调试或定时任务）

前提：backend/.env 配置 INGEST_QUEUE_BACKEND=redis 与 REDIS_URL；
上传端也必须是 redis 后端，否则文档不会进入本队列（进程内 BackgroundTasks 由 FastAPI 自己执行）。
"""

import argparse
import logging
import time

from app.config import settings
from app.database import SessionLocal
from app.services import ingest_queue, ingest_service

logger = logging.getLogger(__name__)


def run_once(timeout: int = 1) -> bool:
    """取一条任务并执行；队列为空返回 False。"""
    doc_id = ingest_queue.pop_task(timeout=timeout)
    if doc_id is None:
        return False
    status = ingest_service.run_ingest(doc_id)
    logger.info("文档 %s 入库结束：%s", doc_id, status)
    return True


def main() -> None:
    parser = argparse.ArgumentParser(description="校园课程助手异步入库 worker")
    parser.add_argument("--once", action="store_true", help="只处理一条任务后退出")
    args = parser.parse_args()

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
    )
    if ingest_queue.backend() != "redis":
        logger.warning(
            "INGEST_QUEUE_BACKEND=%s，worker 只从 Redis 队列消费，请确认与上传端配置一致",
            settings.INGEST_QUEUE_BACKEND,
        )
    try:
        ingest_queue.get_redis().ping()
    except Exception as exc:
        logger.error(
            "无法连接 Redis 队列，请检查 INGEST_QUEUE_BACKEND / REDIS_URL 配置：%s", exc
        )
        raise SystemExit(1) from exc

    db = SessionLocal()
    try:
        recovered = ingest_service.recover_stale_documents(db)
    finally:
        db.close()
    if recovered:
        logger.info("启动时回收超时/未消费的入库任务 %s 条", recovered)

    if args.once:
        run_once(timeout=1)
        return

    logger.info("开始消费队列 %s（Ctrl+C 退出）", settings.INGEST_REDIS_QUEUE)
    while True:
        try:
            run_once(timeout=5)
        except KeyboardInterrupt:
            logger.info("worker 退出")
            break
        except Exception:
            logger.exception("消费入库任务异常，2 秒后重试")
            time.sleep(2)


if __name__ == "__main__":
    main()
