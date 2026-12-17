from pydantic_settings import BaseSettings, SettingsConfigDict
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent  # 后端项目的根路径


class Settings(BaseSettings):
    DATABASE_URL: str
    JWT_SECRET_KEY: str
    JWT_EXPIRE_HOURS: int = 24
    JWT_ALGORITHM: str = "HS256"

    # MCP 服务
    MCP_HOST: str = "127.0.0.1"
    MCP_PORT: int = 8001
    MCP_PATH: str = "/mcp"

    LLM_BASE_URL: str = "https://api.deepseek.com"
    LLM_API_KEY: str = ""
    LLM_MODEL_NAME: str = "deepseek-flash"

    # 向量模型与对话模型分开配置：DeepSeek 只提供对话模型，向量模型需要另配
    EMBEDDING_API_KEY: str = ""
    EMBEDDING_BASE_URL: str = "https://api.siliconflow.cn/v1"
    EMBEDDING_MODEL: str = "BAAI/bge-m3"

    # 重排模型：未单独配置密钥时沿用 EMBEDDING_API_KEY（硅基流动同一密钥可用）
    RERANK_ENABLED: bool = True
    RERANK_API_KEY: str = ""
    RERANK_BASE_URL: str = "https://api.siliconflow.cn/v1"
    RERANK_MODEL: str = "BAAI/bge-reranker-v2-m3"
    RERANK_TIMEOUT: float = 10.0

    # Chroma 以独立服务运行，FastAPI 通过 HTTP 客户端访问
    CHROMA_HOST: str = "127.0.0.1"
    CHROMA_PORT: int = 8002
    CHROMA_COLLECTION: str = "course_docs"
    # Agent 单轮最多执行的图步数：6 次「模型→工具」往返 + 1 次最终回答，再留一步余量。
    # 超过该预算通常意味着模型在反复调用工具，直接截断比继续消耗 token 更安全；
    # 调整提示词、中间件或执行图后，需要重新验证该值。
    AGENT_RECURSION_LIMIT: int = 14

    # 教学周：第 1 周所在周的周一（YYYY-MM-DD）；留空时默认取最近一个 9 月 1 日所在周的周一
    SEMESTER_START_DATE: str = ""

    # 文档异步入库：
    # - local：请求结束后用 FastAPI BackgroundTasks 在进程内执行（零外部依赖，
    #   但随进程重启丢失、无法多实例消费，适合开发与单实例部署）；
    # - redis：上传只把文档 ID 写入 Redis 列表，由独立进程 python ingest_worker.py
    #   消费，可多实例部署；任务状态仍以数据库为准，队列只负责唤醒。
    INGEST_QUEUE_BACKEND: str = "local"
    REDIS_URL: str = ""
    INGEST_REDIS_QUEUE: str = "campus:ingest"
    # 任务租约（秒）：worker 领取后按阶段续期，过期仍未推进视为进程中断，
    # 由扫描恢复为 failed，避免文档永远停在 parsing / embedding。
    INGEST_LEASE_SECONDS: int = 1800

    model_config = SettingsConfigDict(
        env_file=BASE_DIR / ".env", env_file_encoding="utf-8"
    )


settings = Settings()

UPLOAD_DIR = BASE_DIR / "uploads"
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
MAX_FILE_SIZE = 100 * 1024 * 1024  # 100M


ALLOWED_EXTENSIONS = {
    ".jpg",
    ".jpeg",
    ".png",
    ".gif",
    ".webp",
    ".pdf",
    ".doc",
    ".docx",
    ".xls",
    ".xlsx",
    ".zip",
}

# 知识库文档：保存原文件的目录，以及可入库（能提取纯文本）的格式
KB_DIR = BASE_DIR / "data" / "kb"
KB_DIR.mkdir(parents=True, exist_ok=True)

KB_ALLOWED_EXTENSIONS = {".txt", ".md", ".pdf", ".docx"}

# 分块参数：单块 500 字符、相邻块重叠 50 字符
KB_CHUNK_SIZE = 500
KB_CHUNK_OVERLAP = 50

# 混合检索参数：
# - 向量召回与 BM25 各取 Top-10，用 RRF（k=60）融合；
# - 融合后的候选交给重排模型，按相关度分数过滤阈值内片段后取 Top-4；
# - 重排不可用时退回向量余弦分数过滤，保证没有重排密钥也能拦截部分无关问题。
# 阈值依据 eval/retrieval_cases.jsonl 实测校准：重排在无关问题上最高约 0.02，
# 相关片段最低约 0.10，取 0.08 兼顾拦截与召回；退回向量时取 0.35 优先保召回。
KB_RECALL_TOP_K = 10
KB_RRF_K = 60
KB_SEARCH_TOP_K = 4
KB_RERANK_THRESHOLD = 0.08
KB_VECTOR_THRESHOLD = 0.35

# 课表节次与教学周的取值范围（教学班校验使用）
MAX_PERIOD = 12
MAX_WEEK = 30

# 单条学习计划内容的长度上限
STUDY_PLAN_MAX_LENGTH = 2000

# 单条用户问题的最大长度（与前端输入框保持一致）
CHAT_QUESTION_MAX_LENGTH = 1000

# 对话上下文治理：历史消息的 token 预算与最多保留的轮数（1 轮 = 1 问 + 1 答）
# 系统提示与工具定义本身约 2.3k tokens，历史预算 800 可让整轮 prompt 稳定在 3k 左右
CHAT_HISTORY_TOKEN_BUDGET = 800
CHAT_HISTORY_MAX_TURNS = 6
# 超出最近窗口的旧消息累计到该条数（4 轮）时，调用模型生成或更新会话摘要
CHAT_SUMMARY_TRIGGER_MESSAGES = 8
# 摘要正文的最大字符数
CHAT_SUMMARY_MAX_LENGTH = 500
