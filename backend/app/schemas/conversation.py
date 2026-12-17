from datetime import datetime

from pydantic import BaseModel, ConfigDict


class ConversationResponse(BaseModel):
    """会话列表项。"""

    id: int
    title: str
    message_count: int = 0
    last_active_time: datetime | None = None

    model_config = ConfigDict(from_attributes=True)


class MessageResponse(BaseModel):
    """会话中的一条消息。"""

    id: int
    role: str
    content: str
    create_time: datetime | None = None

    model_config = ConfigDict(from_attributes=True)
