from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from app.common.response import Response
from app.database import get_db
from app.dependencies.auth import get_current_user
from app.models.user import User
from app.schemas.chat import ChatRequest
from app.services import agent_service, conversation_service

router = APIRouter(prefix="/chat", tags=["AI 对话"])


@router.post("/ask")
async def ask(
    body: ChatRequest,
    request: Request,
    _current_user: Annotated[User, Depends(get_current_user)],
):
    """非流式提问：历史由服务端按 conversation_id 读取，不传会话 ID 时新建会话"""
    authorization = request.headers.get("Authorization") or ""
    data = await agent_service.ask(
        body.question,
        authorization,
        user_id=_current_user.id,
        conversation_id=body.conversation_id,
    )
    return Response.success(data=data)


@router.post("/stream")
async def stream(
    body: ChatRequest,
    request: Request,
    _current_user: Annotated[User, Depends(get_current_user)],
):
    """流式对话：用 SSE 依次推送处理状态、工具过程与回答文字。

    鉴权与参数校验在建立事件流之前完成（失败分别是 HTTP 401 / 422）；
    流一旦开始，HTTP 状态码固定为 200，流内错误只能通过 error 事件返回。
    """
    authorization = request.headers.get("Authorization") or ""
    return StreamingResponse(
        agent_service.stream_ask(
            body.question,
            authorization,
            user_id=_current_user.id,
            conversation_id=body.conversation_id,
        ),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            # 关掉反向代理的缓冲，否则前端会等整段结束才收到内容
            "X-Accel-Buffering": "no",
        },
    )


@router.get("/conversations")
def list_conversations(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """当前用户的会话列表，按最近活跃时间倒序"""
    data = conversation_service.list_conversations(
        db, current_user.id, page, page_size
    )
    return Response.success(data=data)


@router.get("/conversations/{conversation_id}/messages")
def get_conversation_messages(
    conversation_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """某个会话的完整消息（按时间顺序）；只能查看自己的会话"""
    data = conversation_service.list_messages(db, current_user.id, conversation_id)
    return Response.success(data=data)


@router.delete("/conversations/{conversation_id}")
def delete_conversation(
    conversation_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """删除自己的某个会话及其消息"""
    conversation_service.delete_conversation(db, current_user.id, conversation_id)
    return Response.success()
