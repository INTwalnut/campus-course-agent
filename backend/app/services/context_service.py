"""对话上下文治理：按 token 预算保留最近轮次，并把更早的轮次压缩成摘要。

每轮问答都会完整落库到 messages 表；送进模型的历史不是全量消息，而是：
1. 会话摘要（conversations.summary）：更早轮次被压缩后的文本；
2. 最近窗口：从最新一轮往前取，满足轮数上限与 token 预算的消息。

超出窗口的旧消息累计到一定条数后才调用模型生成摘要，避免每轮都多一次
模型调用；摘要失败时降级为仅使用最近窗口，不影响本轮回答。
"""

import logging
from dataclasses import dataclass
from typing import Awaitable, Callable

from app.config import (
    CHAT_HISTORY_MAX_TURNS,
    CHAT_HISTORY_TOKEN_BUDGET,
    CHAT_SUMMARY_MAX_LENGTH,
    CHAT_SUMMARY_TRIGGER_MESSAGES,
)
from app.database import SessionLocal
from app.models.conversation import Conversation
from app.services import conversation_service

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class MessageData:
    """消息的只读快照：会话关闭后仍可用于组装提示词与生成摘要。"""

    id: int
    role: str
    content: str


@dataclass(frozen=True)
class ContextSnapshot:
    """一次请求开始时的会话上下文快照。"""

    conversation_id: int | None
    summary: str | None
    recent_messages: list[MessageData]
    older_messages: list[MessageData]


# 摘要生成器：接收「已有摘要 + 新增旧消息」，返回新的摘要文本
Summarizer = Callable[[str | None, list[MessageData]], Awaitable[str]]


def estimate_tokens(text: str) -> int:
    """粗略估算文本的 token 数：中文按 1 字 1 token，其余字符按 3 字符 1 token。

    只是用于裁剪窗口的保守估计，不追求与具体分词器一致。
    """
    if not text:
        return 0
    cjk = sum(1 for ch in text if "\u4e00" <= ch <= "\u9fff")
    other = len(text) - cjk
    return cjk + (other + 2) // 3


def group_turns(messages: list[MessageData]) -> list[list[MessageData]]:
    """按「用户提问 → 助手回答」把消息分组；连续同角色或孤立的用户消息各自成组。"""
    turns: list[list[MessageData]] = []
    current: list[MessageData] = []
    for message in messages:
        if message.role == "user" and current:
            turns.append(current)
            current = []
        current.append(message)
    if current:
        turns.append(current)
    return turns


def select_recent_turns(
    messages: list[MessageData],
    *,
    token_budget: int = CHAT_HISTORY_TOKEN_BUDGET,
    max_turns: int = CHAT_HISTORY_MAX_TURNS,
) -> tuple[list[MessageData], list[MessageData]]:
    """把消息拆成 (较早, 最近) 两部分。

    最近部分从最新一轮往前取，直到达到轮数上限或超出 token 预算；
    至少保留最新一轮，即使它本身已超出预算（否则本轮就没有任何历史可用）。
    """
    turns = group_turns(messages)
    recent_turns: list[list[MessageData]] = []
    tokens = 0
    for turn in reversed(turns):
        cost = sum(estimate_tokens(message.content) for message in turn)
        if recent_turns and (
            len(recent_turns) >= max_turns or tokens + cost > token_budget
        ):
            break
        recent_turns.append(turn)
        tokens += cost
    recent_turns.reverse()
    recent = [message for turn in recent_turns for message in turn]
    older = messages[: len(messages) - len(recent)]
    return older, recent


def load_context(user_id: int, conversation_id: int | None) -> ContextSnapshot:
    """读取会话的摘要与消息窗口。

    conversation_id 为空表示新会话，返回空上下文；
    会话不存在或不属于当前用户时由 conversation_service 抛出业务异常。
    """
    if conversation_id is None:
        return ContextSnapshot(None, None, [], [])
    db = SessionLocal()
    try:
        conversation = conversation_service.get_conversation(
            db, user_id, conversation_id
        )
        messages = conversation_service.messages_after(
            db, conversation, conversation.summarized_message_id
        )
        older, recent = select_recent_turns(messages)
        return ContextSnapshot(
            conversation_id=conversation.id,
            summary=conversation.summary,
            recent_messages=[MessageData(m.id, m.role, m.content) for m in recent],
            older_messages=[MessageData(m.id, m.role, m.content) for m in older],
        )
    finally:
        db.close()


def needs_summary(snapshot: ContextSnapshot) -> bool:
    """超出窗口的旧消息累积到阈值时才生成摘要。"""
    return len(snapshot.older_messages) >= CHAT_SUMMARY_TRIGGER_MESSAGES


def save_summary(
    conversation_id: int | None, summary: str, covered_message_id: int
) -> None:
    """保存摘要并记录摘要已覆盖到的消息 ID。"""
    if conversation_id is None:
        return
    db = SessionLocal()
    try:
        conversation = db.get(Conversation, conversation_id)
        if conversation is None:
            return
        conversation.summary = summary[:CHAT_SUMMARY_MAX_LENGTH]
        conversation.summarized_message_id = covered_message_id
        db.commit()
    finally:
        db.close()


def persist_exchange(
    user_id: int,
    conversation_id: int | None,
    *,
    question: str,
    answer: str,
    turn_id: str,
) -> int:
    """保存一轮成功的问答并返回会话 ID；conversation_id 为空时新建会话。"""
    db = SessionLocal()
    try:
        if conversation_id is None:
            conversation = conversation_service.create_conversation(db, user_id)
        else:
            conversation = conversation_service.get_conversation(
                db, user_id, conversation_id
            )
        conversation_service.append_exchange(
            db,
            conversation,
            question=question,
            answer=answer,
            turn_id=turn_id,
        )
        return conversation.id
    finally:
        db.close()
