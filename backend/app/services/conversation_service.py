"""会话与消息的存取：会话列表、消息读取、追加问答与摘要落库。"""

from datetime import datetime

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.common.exceptions import BusinessException
from app.common.response import PageResponse
from app.models.conversation import Conversation
from app.models.message import Message
from app.models.plan_proposal import PlanProposal
from app.schemas.conversation import ConversationResponse, MessageResponse
from app.schemas.study_plan import PlanProposalResponse

DEFAULT_TITLE = "新会话"
TITLE_MAX_LENGTH = 30


def make_title(question: str) -> str:
    """用首条问题生成会话标题：合并空白并截断。"""
    text = " ".join((question or "").split())
    if not text:
        return DEFAULT_TITLE
    if len(text) <= TITLE_MAX_LENGTH:
        return text
    return text[:TITLE_MAX_LENGTH] + "…"


def create_conversation(
    db: Session, user_id: int, title: str | None = None
) -> Conversation:
    """新建空会话；标题在追加第一轮问答时由问题自动生成。"""
    row = Conversation(
        user_id=user_id,
        title=title or DEFAULT_TITLE,
        last_active_time=datetime.now(),
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


def get_conversation(db: Session, user_id: int, conversation_id: int) -> Conversation:
    """读取当前用户的会话；不存在或属于他人时统一报「会话不存在」。"""
    row = (
        db.query(Conversation)
        .filter(
            Conversation.id == conversation_id,
            Conversation.user_id == user_id,
        )
        .first()
    )
    if row is None:
        raise BusinessException(message="会话不存在")
    return row


def list_conversations(
    db: Session, user_id: int, page: int = 1, page_size: int = 20
) -> PageResponse:
    """按最近活跃时间倒序分页返回当前用户的会话，并附带每条会话的消息数。"""
    query = db.query(Conversation).filter(Conversation.user_id == user_id)
    total = query.count()
    rows = (
        query.order_by(Conversation.last_active_time.desc(), Conversation.id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
        .all()
    )
    counts: dict[int, int] = {}
    if rows:
        counts = dict(
            db.query(Message.conversation_id, func.count(Message.id))
            .filter(Message.conversation_id.in_([row.id for row in rows]))
            .group_by(Message.conversation_id)
            .all()
        )
    items = [
        ConversationResponse(
            id=row.id,
            title=row.title,
            message_count=counts.get(row.id, 0),
            last_active_time=row.last_active_time,
        )
        for row in rows
    ]
    return PageResponse(list=items, total=total)


def list_messages(
    db: Session, user_id: int, conversation_id: int
) -> list[MessageResponse]:
    """按时间顺序返回会话内的全部消息，并为助手消息附上对应的待确认计划。"""
    conversation = get_conversation(db, user_id, conversation_id)
    rows = (
        db.query(Message)
        .filter(Message.conversation_id == conversation.id)
        .order_by(Message.id.asc())
        .all()
    )
    turn_ids = [
        row.turn_id for row in rows if row.role == "assistant" and row.turn_id
    ]
    proposals: dict[str, PlanProposalResponse] = {}
    if turn_ids:
        proposal_rows = (
            db.query(PlanProposal)
            .filter(
                PlanProposal.user_id == user_id,
                PlanProposal.turn_id.in_(turn_ids),
            )
            .all()
        )
        proposals = {
            row.turn_id: PlanProposalResponse.model_validate(row)
            for row in proposal_rows
        }
    items: list[MessageResponse] = []
    for row in rows:
        item = MessageResponse.model_validate(row)
        if row.role == "assistant" and row.turn_id in proposals:
            item.plan_proposal = proposals[row.turn_id]
        items.append(item)
    return items


def delete_conversation(db: Session, user_id: int, conversation_id: int) -> None:
    """删除会话及其消息、以及这些轮次尚未确认的计划提案。

    聊天追踪（chat_turns）与已保存的学习计划保留用于审计与统计。
    """
    conversation = get_conversation(db, user_id, conversation_id)
    # SQLite 默认不开启外键级联，这里显式删除消息与提案，避免依赖数据库配置
    turn_ids = [
        row[0]
        for row in db.query(Message.turn_id)
        .filter(
            Message.conversation_id == conversation.id,
            Message.turn_id.isnot(None),
        )
        .all()
    ]
    if turn_ids:
        db.query(PlanProposal).filter(
            PlanProposal.user_id == user_id,
            PlanProposal.turn_id.in_(turn_ids),
        ).delete(synchronize_session=False)
    db.query(Message).filter(Message.conversation_id == conversation.id).delete(
        synchronize_session=False
    )
    db.delete(conversation)
    db.commit()


def messages_after(
    db: Session, conversation: Conversation, after_id: int = 0
) -> list[Message]:
    """返回会话中 ID 大于 after_id 的消息（即摘要尚未覆盖的部分）。"""
    return (
        db.query(Message)
        .filter(
            Message.conversation_id == conversation.id,
            Message.id > after_id,
        )
        .order_by(Message.id.asc())
        .all()
    )


def append_exchange(
    db: Session,
    conversation: Conversation,
    *,
    question: str,
    answer: str,
    turn_id: str,
) -> None:
    """追加一轮问答；首轮时用问题生成标题，并刷新最近活跃时间。"""
    db.add(
        Message(
            conversation_id=conversation.id,
            role="user",
            content=question,
            turn_id=turn_id,
        )
    )
    db.add(
        Message(
            conversation_id=conversation.id,
            role="assistant",
            content=answer,
            turn_id=turn_id,
        )
    )
    if not conversation.title or conversation.title == DEFAULT_TITLE:
        conversation.title = make_title(question)
    conversation.last_active_time = datetime.now()
    db.commit()
