# 校园课程智能助手

一个面向高校学生的课程助手：用自然语言查课表、按管理员上传的课程资料回答问题、按课表生成并保存学习计划。

技术栈：Vue 3 + Element Plus / FastAPI + SQLAlchemy + MySQL / FastMCP / LangChain ReAct Agent / Chroma + bge-m3。

## 四个进程

| 进程 | 地址 | 职责 |
|---|---|---|
| 前端 Vite | http://localhost:5173 | 页面与对话 UI |
| FastAPI | http://127.0.0.1:8000 | 业务接口 + 对话入口（含 SSE 流式） |
| FastMCP | http://127.0.0.1:8001/mcp | 查课表 / 检索资料 / 存计划三个工具 |
| Chroma | http://127.0.0.1:8002 | 课程资料的向量库 |

MCP 没启动时助手仍能对话，但调用工具会失败，并明确提示「加载课程工具失败」，不会把失败说成「没有课程」。

## 启动

```powershell
# 0) 数据库：确保 MySQL 里有 campus_course_agent 库（表会在启动时自动创建）
#    需要初始化数据时执行 sql/backend.sql；已有库升级结构执行 alembic upgrade head

cd backend
.\.venv\Scripts\Activate.ps1

# 1) 向量库（首次运行会在 data/chroma 下建库）
chroma run --path data/chroma --host 127.0.0.1 --port 8002

# 2) 业务接口
uvicorn app.main:app --reload --port 8000

# 3) MCP 工具服务（另开一个终端，同样先激活虚拟环境）
cd backend
.\.venv\Scripts\Activate.ps1
$env:PYTHONPATH = "."
python mcp_server.py

# 4) 前端
cd frontend
npm install
npm run dev
```

## 演示账号

| 用户名 | 密码 | 角色 |
|---|---|---|
| `admin` | `admin` | 管理员（管课程、排课、传资料） |
| `aaa` | `123` | 学生「小白」 |
| `bbb` | `123` | 学生「小黑」 |

## 配置 `backend/.env`

| 变量 | 说明 |
|---|---|
| `DATABASE_URL` | MySQL 连接串 |
| `JWT_SECRET_KEY` / `JWT_EXPIRE_HOURS` / `JWT_ALGORITHM` | 登录令牌 |
| `LLM_BASE_URL` / `LLM_API_KEY` / `LLM_MODEL_NAME` | 对话模型（OpenAI 兼容接口，默认指向 DeepSeek） |
| `EMBEDDING_BASE_URL` / `EMBEDDING_API_KEY` / `EMBEDDING_MODEL` | 向量模型，默认 `BAAI/bge-m3`（硅基流动）。DeepSeek 不提供向量模型，需要单独配 |
| `CHROMA_HOST` / `CHROMA_PORT` / `CHROMA_COLLECTION` | 向量库地址与集合名，默认 `course_docs` |

> 没有配置 `EMBEDDING_API_KEY` 时，文档上传会明确报「未配置 EMBEDDING_API_KEY」；此时列表与预览仍可用，只是不能入库检索。

## 数据库迁移

结构变更由 Alembic 管理（`backend/alembic/versions/`），已有数据库升级到最新结构：

```powershell
cd backend
.\.venv\Scripts\Activate.ps1
alembic upgrade head
```

当前迁移包含：`study_plans(user_id, turn_id)` 唯一约束（并发下同一轮对话最多落一条计划），以及 `vector_cleanup_tasks` 向量待清理任务表（删除文档时向量库不可用则登记重试）。
迁移脚本带存在性判断，对已由启动时 `create_all` 或 `sql/backend.sql` 建好新结构的库可安全重复执行。

## 功能与接口

| 模块 | 接口 | 说明 |
|---|---|---|
| 登录 | `POST /api/auth/login`、`POST /api/auth/register` | JWT |
| 用户 | `GET/PUT /api/user/me`、`GET /api/user/list` | 管理员可增删改 |
| 课程 | `GET/POST /api/courses`、`PUT/DELETE /api/courses/{id}` | 管理员维护 |
| 课表 | `GET/POST /api/schedules`、`PUT/DELETE /api/schedules/{id}` | 学生看自己的，管理员排课 |
| 学习计划 | `GET/POST /api/study-plans`、`DELETE /api/study-plans/{id}` | 手工保存 |
| 文档管理 | `GET/POST /api/documents`、`GET /api/documents/{id}/preview`、`POST /api/documents/{id}/reingest`、`DELETE /api/documents/{id}` | **仅管理员**；TXT/MD/PDF/DOCX，≤100MB |
| 对话 | `POST /api/chat/ask`（一次性）、`POST /api/chat/stream`（SSE） | 请求体 `{question, history}` |
| MCP | `GET /api/mcp/my-schedules` | 不经过模型的调试入口 |

### SSE 事件格式

每条事件形如 `data: {"type": "...", ...}\n\n`：

| type | 字段 | 含义 |
|---|---|---|
| `status` | `message` | 阶段提示 |
| `tool_start` | `name`, `args` | 工具开始 |
| `tool_end` | `name`, `ok` | 工具结束 |
| `token` | `content` | 回答增量文字 |
| `done` | `answer`, `tools_used` | 结束 |
| `error` | `message` | 出错并结束 |

## MCP 工具

| 工具 | 参数 | 说明 |
|---|---|---|
| `get_my_schedules` | `date?`（YYYY-MM-DD） | 查当前登录用户的课表 |
| `search_course_docs` | `query` | 检索已入库资料，返回最相近 3 个片段与来源文件名 |
| `save_study_plan` | `content` | 保存学习计划；靠 `X-Chat-Turn-Id` 请求头保证同一轮最多存一条 |

用户身份一律由后端透传的 `Authorization` 决定，模型不填也不用填 `user_id`。

## 目录

```
backend/
  alembic/          数据库迁移脚本（alembic upgrade head）
  app/api/          路由（auth/user/course/schedule/study_plan/document/chat/mcp）
  app/services/     业务逻辑（含 agent_service、rag_service、document_service）
  app/models/       SQLAlchemy 模型
  data/kb/          上传的课程资料原文件
  data/chroma/      Chroma 持久化目录
  mcp_server.py     FastMCP 工具服务
frontend/src/
  api/              接口封装（chat.js 负责 SSE 解析）
  views/            Chat.vue（课程助手）、Documents.vue（文档管理）等
sql/backend.sql     完整表结构 + 演示数据
```

## 测试

```powershell
cd backend
.\.venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt
pytest --cov=app.services --cov-report=term-missing
```

测试使用内存 SQLite（不依赖 MySQL / Chroma / MCP 进程），外部模型调用用 monkeypatch 替换为假实现；
覆盖鉴权与越权、数据隔离、上传整批回滚与向量补偿、删除失败的待清理任务、并发唯一约束兜底、SSE 事件协议、同轮幂等与递归上限等场景。
GitHub Actions 在每次 push 时自动执行同一套测试，并要求核心 service 覆盖率不低于 70%。

## 常见问题

- **上传报「Chroma 向量库不可用」**：Chroma 没启动，先在 backend 目录执行 `chroma run --path data/chroma --port 8002`。
- **对话返回「未配置 LLM_API_KEY」**：`.env` 里没填对话模型密钥，改完要重启 FastAPI。
- **对话只跑到「正在加载课程工具」就报错**：MCP 服务没启动，或 8001 被占用。
- **检索有结果但回答不准**：分块为 500 字符、重叠 50，长文档建议先按小节整理；换过向量模型后要对文档点一次「重新入库」。
- **改了 MCP 工具或提示词**：改 MCP 工具需重启 MCP 与 FastAPI（FastAPI 启动时加载工具定义）；只改提示词重启 FastAPI 即可。
