"""可观测性测试：chat_turns / tool_calls 落库、token 与耗时统计、失败不影响对话。"""

import json
from datetime import date

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langgraph.errors import GraphRecursionError

from app.common.exceptions import BusinessException
from app.config import settings
from app.models.chat_turn import ChatTurn
from app.models.conversation import Conversation
from app.models.tool_call import ToolCall
from app.services import agent_service, conversation_service, observability_service
from tests.helpers import FakeAgent, FakeChunk, parse_sse_events


class DummyModel:
    """占位的假 LLM。"""


def _patch_agent_deps(monkeypatch, fake_agent):
    monkeypatch.setattr(agent_service, "_build_model", lambda: DummyModel())

    async def fake_load_mcp_tools(authorization, turn_id):
        return [object()]

    monkeypatch.setattr(agent_service, "_load_mcp_tools", fake_load_mcp_tools)
    monkeypatch.setattr(
        agent_service,
        "create_agent",
        lambda model, tools, system_prompt=None: fake_agent,
    )


def _stream_events(*, usage=None):
    """一轮「调工具 -> 看结果 -> 最终回答」的事件序列（带 run_id）。"""
    tool_call = {
        "name": "get_my_schedules",
        "args": {"date": "2026-12-16"},
        "id": "call_1",
        "type": "tool_call",
    }
    events = [
        {
            "event": "on_tool_start",
            "name": "get_my_schedules",
            "run_id": "run-tool-1",
            "data": {"input": {"date": "2026-12-16"}},
        },
        {
            "event": "on_tool_end",
            "name": "get_my_schedules",
            "run_id": "run-tool-1",
            "data": {"output": '{"items": [], "count": 0}'},
        },
        {
            "event": "on_chat_model_end",
            "data": {"output": AIMessage(content="", tool_calls=[tool_call])},
        },
        {"event": "on_chat_model_stream", "data": {"chunk": FakeChunk("明天没有课")}},
        {
            "event": "on_chat_model_end",
            "data": {
                "output": AIMessage(content="明天没有课", usage_metadata=usage)
            },
        },
    ]
    return events


async def _collect(async_generator):
    chunks = []
    async for chunk in async_generator:
        chunks.append(chunk)
    return parse_sse_events("".join(chunks))


# ---------------------------------------------------------------- 记录服务


def test_record_turn_persists_turn_and_tool_calls(db, seeded):
    turn = observability_service.record_turn(
        user_id=seeded.stu_a.id,
        conversation_id="conv-001",
        turn_id="a" * 32,
        question="明天有什么课",
        answer="明天没有课",
        tools_called=["get_my_schedules"],
        latency_ms=321,
        prompt_tokens=120,
        completion_tokens=15,
        status="success",
        tool_calls=[
            {
                "tool_name": "get_my_schedules",
                "args": {"date": "2026-12-16"},
                "ok": True,
                "latency_ms": 45,
                "error_message": None,
            },
            {
                "tool_name": "search_course_docs",
                "args": {"query": "事务"},
                "ok": False,
                "latency_ms": 10,
                "error_message": "x" * 800,
            },
        ],
    )
    assert turn.id is not None

    db.expire_all()
    row = db.query(ChatTurn).filter(ChatTurn.id == turn.id).one()
    assert row.user_id == seeded.stu_a.id
    assert row.conversation_id == "conv-001"
    assert row.turn_id == "a" * 32
    assert row.question == "明天有什么课"
    assert row.answer == "明天没有课"
    assert row.tools_called == ["get_my_schedules"]
    assert row.latency_ms == 321
    assert row.prompt_tokens == 120
    assert row.completion_tokens == 15
    assert row.status == "success"
    assert row.error_message is None

    calls = (
        db.query(ToolCall)
        .filter(ToolCall.chat_turn_id == row.id)
        .order_by(ToolCall.seq)
        .all()
    )
    assert [c.tool_name for c in calls] == ["get_my_schedules", "search_course_docs"]
    assert [c.seq for c in calls] == [0, 1]
    assert calls[0].args == {"date": "2026-12-16"}
    assert calls[0].ok is True
    assert calls[0].latency_ms == 45
    assert calls[1].ok is False
    assert len(calls[1].error_message) == 500


def test_record_turn_persists_guard_flags(db, seeded):
    turn = observability_service.record_turn(
        user_id=seeded.stu_a.id,
        conversation_id="conv-guard",
        turn_id="b" * 32,
        question="查资料",
        answer="回答",
        guard_flags=["量子力学", "2026-12-18"],
    )
    assert turn.guard_flags == "量子力学,2026-12-18"

    turn2 = observability_service.record_turn(
        user_id=seeded.stu_a.id,
        conversation_id="conv-guard",
        turn_id="c" * 32,
        question="查资料",
        answer="回答",
    )
    assert turn2.guard_flags is None


# ---------------------------------------------------------------- 非流式 ask


async def test_ask_records_turn_with_tools_and_usage(monkeypatch, db, seeded):
    tool_call = {
        "name": "get_my_schedules",
        "args": {"date": "2026-12-16"},
        "id": "call_1",
        "type": "tool_call",
    }
    fake = FakeAgent(
        result={
            "messages": [
                HumanMessage(content="明天有什么课"),
                AIMessage(
                    content="",
                    tool_calls=[tool_call],
                    usage_metadata={
                        "input_tokens": 120,
                        "output_tokens": 10,
                        "total_tokens": 130,
                    },
                ),
                ToolMessage(
                    content='{"items": [], "count": 0}',
                    tool_call_id="call_1",
                    name="get_my_schedules",
                ),
                AIMessage(
                    content="明天没有课。",
                    usage_metadata={
                        "input_tokens": 150,
                        "output_tokens": 8,
                        "total_tokens": 158,
                    },
                ),
            ]
        }
    )
    _patch_agent_deps(monkeypatch, fake)

    conversation = conversation_service.create_conversation(db, seeded.stu_a.id)
    result = await agent_service.ask(
        "明天有什么课",
        "Bearer token",
        user_id=seeded.stu_a.id,
        conversation_id=conversation.id,
    )
    assert result == {
        "answer": "明天没有课。",
        "tools_used": ["get_my_schedules"],
        "conversation_id": conversation.id,
        "plan_proposal": None,
        "guard_flags": [],
    }

    db.expire_all()
    turn = db.query(ChatTurn).one()
    assert turn.user_id == seeded.stu_a.id
    assert turn.conversation_id == str(conversation.id)
    assert len(turn.turn_id) == 32
    assert turn.question == "明天有什么课"
    assert turn.answer == "明天没有课。"
    assert turn.tools_called == ["get_my_schedules"]
    assert turn.status == "success"
    assert turn.prompt_tokens == 270
    assert turn.completion_tokens == 18
    assert turn.latency_ms >= 0

    call = db.query(ToolCall).one()
    assert call.chat_turn_id == turn.id
    assert call.tool_name == "get_my_schedules"
    assert call.args == {"date": "2026-12-16"}
    assert call.ok is True
    assert call.latency_ms is None
    assert call.error_message is None


async def test_ask_records_failed_tool_message(monkeypatch, db, seeded):
    tool_call = {
        "name": "search_course_docs",
        "args": {"query": "事务"},
        "id": "call_9",
        "type": "tool_call",
    }
    fake = FakeAgent(
        result={
            "messages": [
                HumanMessage(content="查资料"),
                AIMessage(content="", tool_calls=[tool_call]),
                ToolMessage(
                    content='{"error": "资料检索服务异常", "items": []}',
                    tool_call_id="call_9",
                    name="search_course_docs",
                ),
                AIMessage(content="资料检索失败"),
            ]
        }
    )
    _patch_agent_deps(monkeypatch, fake)

    await agent_service.ask("查资料", "Bearer token", user_id=seeded.stu_a.id)

    db.expire_all()
    turn = db.query(ChatTurn).one()
    assert turn.tools_called == ["search_course_docs"]
    assert turn.prompt_tokens is None
    assert turn.completion_tokens is None
    call = db.query(ToolCall).one()
    assert call.ok is False
    assert call.error_message == "资料检索服务异常"


async def test_ask_records_error_turn_without_llm_key(monkeypatch, db, seeded):
    monkeypatch.setattr(settings, "LLM_API_KEY", "")
    try:
        await agent_service.ask("你好", "Bearer token", user_id=seeded.stu_a.id)
    except BusinessException:
        pass
    else:  # pragma: no cover - 缺密钥时必须抛业务异常
        raise AssertionError("缺少 LLM_API_KEY 时应抛出 BusinessException")

    db.expire_all()
    turn = db.query(ChatTurn).one()
    assert turn.status == "error"
    assert "未配置 LLM_API_KEY" in turn.error_message
    assert turn.answer is None
    assert turn.tools_called == []
    assert db.query(ToolCall).count() == 0


# ---------------------------------------------------------------- 流式 stream_ask


async def test_stream_ask_records_tool_latency_and_usage(monkeypatch, db, seeded):
    usage = {"input_tokens": 90, "output_tokens": 12, "total_tokens": 102}
    fake = FakeAgent(events=_stream_events(usage=usage))
    _patch_agent_deps(monkeypatch, fake)
    conversation = conversation_service.create_conversation(db, seeded.stu_a.id)

    events = await _collect(
        agent_service.stream_ask(
            "明天有什么课",
            "Bearer token",
            user_id=seeded.stu_a.id,
            conversation_id=conversation.id,
        )
    )
    assert events[-1]["type"] == "done"

    db.expire_all()
    turn = db.query(ChatTurn).one()
    assert turn.status == "success"
    assert turn.conversation_id == str(conversation.id)
    assert turn.answer == "明天没有课"
    assert turn.tools_called == ["get_my_schedules"]
    assert turn.prompt_tokens == 90
    assert turn.completion_tokens == 12

    call = db.query(ToolCall).one()
    assert call.tool_name == "get_my_schedules"
    assert call.args == {"date": "2026-12-16"}
    assert call.ok is True
    assert call.latency_ms is not None and call.latency_ms >= 0


async def test_stream_ask_records_tool_error_payload(monkeypatch, db, seeded):
    events_script = [
        {
            "event": "on_tool_start",
            "name": "search_course_docs",
            "run_id": "r1",
            "data": {"input": {"query": "事务"}},
        },
        {
            "event": "on_tool_end",
            "name": "search_course_docs",
            "run_id": "r1",
            "data": {"output": '{"error": "资料检索服务异常", "items": []}'},
        },
        {
            "event": "on_chat_model_end",
            "data": {"output": AIMessage(content="资料检索失败")},
        },
    ]
    fake = FakeAgent(events=events_script)
    _patch_agent_deps(monkeypatch, fake)

    await _collect(
        agent_service.stream_ask(
            "查一下资料", "Bearer token", user_id=seeded.stu_a.id
        )
    )

    db.expire_all()
    call = db.query(ToolCall).one()
    assert call.ok is False
    assert call.error_message == "资料检索服务异常"
    assert db.query(ChatTurn).one().tools_called == ["search_course_docs"]


async def test_stream_ask_records_recursion_error_turn(monkeypatch, db, seeded):
    fake = FakeAgent(error=GraphRecursionError("Recursion limit of 14 reached"))
    _patch_agent_deps(monkeypatch, fake)

    events = await _collect(
        agent_service.stream_ask(
            "帮我排计划", "Bearer token", user_id=seeded.stu_a.id
        )
    )
    assert events[-1]["type"] == "error"

    db.expire_all()
    turn = db.query(ChatTurn).one()
    assert turn.status == "error"
    assert turn.error_message == "本次处理的步骤过多，请缩小问题范围后重试"
    assert turn.answer is None


async def test_stream_ask_survives_observability_failure(monkeypatch, db, seeded):
    fake = FakeAgent(events=_stream_events())
    _patch_agent_deps(monkeypatch, fake)

    def boom(**kwargs):
        raise RuntimeError("database is down")

    monkeypatch.setattr(observability_service, "record_turn", boom)

    events = await _collect(
        agent_service.stream_ask(
            "明天有什么课", "Bearer token", user_id=seeded.stu_a.id
        )
    )
    assert events[-1]["type"] == "done"
    assert events[-1]["answer"] == "明天没有课"
    assert db.query(ChatTurn).count() == 0


# ---------------------------------------------------------------- HTTP 接口层


async def test_stream_endpoint_records_turn_with_conversation_id(
    client, seeded, db, monkeypatch
):
    fake = FakeAgent(events=_stream_events())
    _patch_agent_deps(monkeypatch, fake)
    conversation = conversation_service.create_conversation(db, seeded.stu_a.id)

    resp = await client.post(
        "/api/chat/stream",
        headers=seeded.aaa_headers,
        json={
            "question": "明天有什么课",
            "conversation_id": conversation.id,
        },
    )
    assert resp.status_code == 200
    assert parse_sse_events(resp.text)[-1]["type"] == "done"

    db.expire_all()
    turn = db.query(ChatTurn).one()
    assert turn.user_id == seeded.stu_a.id
    assert turn.conversation_id == str(conversation.id)
    assert turn.status == "success"


async def test_stream_endpoint_creates_conversation_when_missing(
    client, seeded, db, monkeypatch
):
    fake = FakeAgent(events=_stream_events())
    _patch_agent_deps(monkeypatch, fake)

    resp = await client.post(
        "/api/chat/stream",
        headers=seeded.aaa_headers,
        json={"question": "明天有什么课"},
    )
    done = parse_sse_events(resp.text)[-1]
    assert done["type"] == "done"

    db.expire_all()
    conversation = db.query(Conversation).one()
    assert conversation.user_id == seeded.stu_a.id
    assert conversation.title == "明天有什么课"
    assert done["conversation_id"] == conversation.id
    turn = db.query(ChatTurn).one()
    assert turn.conversation_id == str(conversation.id)


async def test_stream_endpoint_records_error_turn_when_llm_key_missing(
    client, seeded, db, monkeypatch
):
    monkeypatch.setattr(settings, "LLM_API_KEY", "")
    await client.post(
        "/api/chat/stream",
        headers=seeded.aaa_headers,
        json={"question": "你好"},
    )

    db.expire_all()
    turn = db.query(ChatTurn).one()
    assert turn.status == "error"
    assert "未配置 LLM_API_KEY" in turn.error_message


async def test_chat_conversation_id_validation(client, seeded):
    resp = await client.post(
        "/api/chat/stream",
        headers=seeded.aaa_headers,
        json={"question": "你好", "conversation_id": "not-a-number"},
    )
    assert resp.status_code == 422
