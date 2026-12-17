from typing import Literal
from pydantic import BaseModel, Field


class ChatMessage(BaseModel):
    """历史消息：用户消息或者助手的消息"""

    role: Literal["user", "assistant"]
    content: str


class ChatRequest(BaseModel):
    """一次提问的请求"""

    question: str = Field(min_length=1, description="用户问题")
    history: list[ChatMessage] = Field(default_factory=list)
    # 前端按页面会话生成并复用；不传时由后端生成，仅用于把同一会话的多轮串起来
    conversation_id: str | None = Field(
        default=None, max_length=64, description="会话ID（可选）"
    )
