from pydantic import BaseModel, ConfigDict, Field

from app.config import CHAT_QUESTION_MAX_LENGTH


class ChatRequest(BaseModel):
    """一次提问的请求。

    历史消息由服务端按 conversation_id 从 messages 表读取，请求体不再接收
    history；多余字段（例如旧版客户端传来的 history）会直接校验失败。
    """

    question: str = Field(
        min_length=1, max_length=CHAT_QUESTION_MAX_LENGTH, description="用户问题"
    )
    conversation_id: int | None = Field(
        default=None, description="会话ID；不传则由后端新建会话"
    )

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
