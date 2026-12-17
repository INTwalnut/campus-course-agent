from typing import Annotated

from fastapi import APIRouter, Depends, Request
from fastapi.responses import StreamingResponse

from app.common.response import Response
from app.dependencies.auth import get_current_user
from app.models.user import User
from app.schemas.chat import ChatRequest
from app.services import agent_service

router = APIRouter(prefix="/chat", tags=["AI 对话"])


@router.post("/ask")
async def ask(
    body: ChatRequest,
    request: Request,
    _current_user: Annotated[User, Depends(get_current_user)],
):
    """接收问题和历史消息，返回完整的助手回答"""
    authorization = request.headers.get("Authorization") or ""
    data = await agent_service.ask(
        body.question,
        body.history,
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
            body.history,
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
