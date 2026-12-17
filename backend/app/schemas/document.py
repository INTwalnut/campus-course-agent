from datetime import datetime

from pydantic import BaseModel, ConfigDict


class KbDocumentResponse(BaseModel):
    """知识库文档列表项。"""

    id: int
    original_name: str
    size: int
    ext: str
    ingested: bool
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
