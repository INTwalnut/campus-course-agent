from contextlib import asynccontextmanager
from app.models import *  # noqa: F401
from fastapi import FastAPI, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.staticfiles import StaticFiles
from app.config import UPLOAD_DIR
from app.database import Base, SessionLocal, engine
from app.models.user import User
from app.services import ingest_service
from app.api import api
from starlette.middleware.cors import CORSMiddleware
from app.common.exceptions import (
    BusinessException,
    business_exception_handler,
    http_excpetion_hadler,
    validation_excpetion_hadler,
    global_excpetion_hadler,
)
import logging

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
)

Base.metadata.create_all(bind=engine)  # 自动帮我们创数据库表


@asynccontextmanager
async def lifespan(app: FastAPI):
    # 启动时回收上次进程中断留下的入库任务：租约过期的 parsing/embedding
    # 与长时间未被消费的 pending 统一标记为 failed，管理员重新入库即可重试
    try:
        db = SessionLocal()
        try:
            recovered = ingest_service.recover_stale_documents(db)
            if recovered:
                logging.getLogger(__name__).info(
                    "启动时回收中断的入库任务 %s 条", recovered
                )
        finally:
            db.close()
    except Exception:
        logging.getLogger(__name__).exception("启动时回收入库任务失败")
    yield


app = FastAPI(lifespan=lifespan)

origins = [
    "http://localhost:5173",
    "http://127.0.0.1:5173",
]

app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,  # 允许的前端源，不要直接写 ["*"]
    allow_credentials=True,  # ✅ 关键：允许前端携带 Authorization token
    allow_methods=["*"],  # 允许所有请求方法 GET POST PUT DELETE OPTIONS
    allow_headers=["*"],  # 允许所有请求头（包含Authorization）
)

app.include_router(api)

# 注册异常处理器
app.add_exception_handler(BusinessException, business_exception_handler)
app.add_exception_handler(HTTPException, http_excpetion_hadler)
app.add_exception_handler(RequestValidationError, validation_excpetion_hadler)
# 全局的异常兜底，必须放在最后注册！！
app.add_exception_handler(Exception, global_excpetion_hadler)

# 挂载静态的文件目录  http://127.0.0.1:8000/uploads/xxx.jpg
app.mount("/uploads", StaticFiles(directory=UPLOAD_DIR), name="uploads")


@app.get("/")
def root():
    return {"message": "FastAPI工程正在运行中"}
