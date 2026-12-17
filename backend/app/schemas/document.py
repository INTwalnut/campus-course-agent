from datetime import datetime

from pydantic import BaseModel, ConfigDict


class KbDocumentResponse(BaseModel):
    """知识库文档列表项。

    status / progress / error_message 描述异步入库状态机的当前状态：
    pending（等待入库）→ parsing（解析中）→ embedding（向量化中）→ ready / failed。
    ingested 保留给旧脚本，等价于 status == "ready"。
    """

    id: int
    original_name: str
    size: int
    ext: str
    ingested: bool
    status: str = "pending"
    progress: int = 0
    error_message: str | None = None
    course_id: int | None = None
    course_name: str | None = None
    create_time: datetime | None = None

    model_config = ConfigDict(from_attributes=True)


class DocumentPreviewResponse(BaseModel):
    """文档预览结果：正文与字数。"""

    id: int
    original_name: str
    ext: str
    text: str
    char_count: int
