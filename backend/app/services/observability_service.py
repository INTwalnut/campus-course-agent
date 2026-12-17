"""对话轮次与工具调用追踪落库。

每一轮问答（含失败）都会写一条 chat_turns，工具调用明细写 tool_calls，
用于离线评测、延迟与 token 统计、失败排查。
"""

from sqlalchemy.orm import Session

from app.database import SessionLocal
from app.models.chat_turn import ChatTurn
from app.models.tool_call import ToolCall

ERROR_MESSAGE_LIMIT = 500


def _truncate(text: str | None, limit: int = ERROR_MESSAGE_LIMIT) -> str | None:
    if text is None:
        return None
    return text[:limit]


def record_turn(
    *,
    user_id: int,
    conversation_id: str,
    turn_id: str,
    question: str,
    answer: str | None = None,
    tools_called: list[str] | None = None,
    latency_ms: int = 0,
    prompt_tokens: int | None = None,
    completion_tokens: int | None = None,
    status: str = "success",
    error_message: str | None = None,
    tool_calls: list[dict] | None = None,
    guard_flags: list[str] | None = None,
) -> ChatTurn:
    """写入一轮对话及其工具调用；数据库异常向上抛出，由调用方决定是否忽略。"""
    db: Session = SessionLocal()
    try:
        turn = ChatTurn(
            user_id=user_id,
            conversation_id=conversation_id,
            turn_id=turn_id,
            question=question,
            answer=answer,
            tools_called=list(tools_called or []),
            latency_ms=max(int(latency_ms), 0),
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            status=status,
            error_message=_truncate(error_message),
            guard_flags=(
                ",".join(guard_flags)[:255] if guard_flags else None
            ),
        )
        db.add(turn)
        # 先 flush 拿到自增主键，工具调用行需要引用它
        db.flush()
        for seq, call in enumerate(tool_calls or []):
            args = call.get("args")
            db.add(
                ToolCall(
                    chat_turn_id=turn.id,
                    seq=seq,
                    tool_name=str(call.get("tool_name") or "")[:64],
                    args=args if isinstance(args, dict) else {},
                    ok=bool(call.get("ok", True)),
                    latency_ms=call.get("latency_ms"),
                    error_message=_truncate(call.get("error_message")),
                )
            )
        db.commit()
        db.refresh(turn)
        return turn
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()
