from datetime import datetime

from pydantic import BaseModel, ConfigDict

from app.schemas.study_plan import PlanProposalResponse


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
    # 助手回答对应的待确认学习计划（已确认/已取消也保留状态，便于前端展示）
    plan_proposal: PlanProposalResponse | None = None

    model_config = ConfigDict(from_attributes=True)
