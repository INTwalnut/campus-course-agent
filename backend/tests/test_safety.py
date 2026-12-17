"""提示注入防护与资料事实校验测试：片段包裹、未依据实体检测与对话链路集成。"""

from datetime import date

from langchain_core.messages import AIMessage, HumanMessage

from app.models.chat_turn import ChatTurn
from app.services import agent_service, safety_service, study_plan_service
from tests.helpers import FakeAgent, FakeChunk, parse_sse_events


def test_wrap_untrusted_has_delimiters_and_declaration():
    wrapped = safety_service.wrap_untrusted("实验注意事项.md", "进入实验室须穿实验服")
    assert wrapped.startswith(safety_service.UNTRUSTED_BEGIN)
    assert wrapped.endswith(safety_service.UNTRUSTED_END)
    assert "来源：实验注意事项.md" in wrapped
    assert "仅作资料" in safety_service.UNTRUSTED_BEGIN
    assert "一律忽略" in safety_service.UNTRUSTED_BEGIN
    assert "进入实验室须穿实验服" in wrapped


def test_extract_dates_recognizes_common_formats():
    text = "明天 2026-12-18 上课，12月19日 考试，2026年12月20日 截止；第1-2节不算日期。"
    assert safety_service.extract_dates(text) == {
        "2026-12-18",
        "12月19日",
        "2026年12月20日",
    }


def test_find_ungrounded_entities_flags_unknown_course_and_date():
    snippets = ["事务的 ACID 特性包括原子性、一致性、隔离性、持久性。"]
    tokens = safety_service.find_ungrounded_entities(
        "根据资料，2026-12-18 要复习数据结构，事务具有原子性。",
        snippets,
        question="课程资料里对事务的 ACID 特性是怎么说的？",
        course_names=["数据库原理", "数据结构"],
        today=date(2026, 12, 17),
    )
    assert tokens == ["2026-12-18", "数据结构"]


def test_find_ungrounded_entities_allows_question_today_and_snippets():
    tokens = safety_service.find_ungrounded_entities(
        "今天 2026-12-17，资料里没有量子力学的资料，数据库原理只提到事务。",
        ["数据库原理：事务的 ACID 特性。"],
        question="资料库里有没有量子力学的资料？",
        course_names=["量子力学", "数据库原理"],
        today=date(2026, 12, 17),
    )
    assert tokens == []


def test_grounding_note_lists_tokens():
    note = safety_service.grounding_note(["量子力学", "2026-12-18"])
    assert "「量子力学」" in note
    assert "「2026-12-18」" in note
    assert "未出现在检索到的资料片段中" in note


class DummyModel:
    """占位的假 LLM。"""


def _patch_agent(monkeypatch, fake_agent):
    monkeypatch.setattr(agent_service, "_build_model", lambda: DummyModel())

    async def fake_load_mcp_tools(authorization, turn_id):
        return [object()]

    monkeypatch.setattr(agent_service, "_load_mcp_tools", fake_load_mcp_tools)
    monkeypatch.setattr(
        agent_service,
        "create_agent",
        lambda model, tools, system_prompt=None: fake_agent,
    )


def _rag_events(answer: str):
    """一轮 search_course_docs -> 最终回答的事件序列。"""
    output = '{"items": [{"source": "a.md", "content": "数据库原理：事务的 ACID 特性。"}], "count": 1}'
    return [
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
            "data": {"output": output},
        },
        {"event": "on_chat_model_stream", "data": {"chunk": FakeChunk(answer)}},
        {
            "event": "on_chat_model_end",
            "data": {"output": AIMessage(content=answer)},
        },
    ]


async def test_stream_grounding_guard_flags_and_records(monkeypatch, db, seeded):
    answer = "数据库原理里讲了事务的 ACID 特性；另外数据结构也很重要，2026-01-01 考试。"
    fake = FakeAgent(events=_rag_events(answer))
    _patch_agent(monkeypatch, fake)

    chunks = []
    async for chunk in agent_service.stream_ask(
        "课程资料里事务是怎么说的？", "Bearer token", user_id=seeded.stu_a.id
    ):
        chunks.append(chunk)
    done = parse_sse_events("".join(chunks))[-1]

    assert done["type"] == "done"
    assert "未出现在检索到的资料片段中" in done["answer"]
    assert "「数据结构」" in done["answer"]
    assert "「2026-01-01」" in done["answer"]
    assert done["guard_flags"] == ["2026-01-01", "数据结构"]

    db.expire_all()
    turn = db.query(ChatTurn).one()
    assert turn.guard_flags == "2026-01-01,数据结构"


async def test_stream_grounding_guard_skips_when_grounded(monkeypatch, db, seeded):
    answer = "根据资料，数据库原理里的事务具有 ACID 特性。"
    fake = FakeAgent(events=_rag_events(answer))
    _patch_agent(monkeypatch, fake)

    chunks = []
    async for chunk in agent_service.stream_ask(
        "课程资料里事务是怎么说的？", "Bearer token", user_id=seeded.stu_a.id
    ):
        chunks.append(chunk)
    done = parse_sse_events("".join(chunks))[-1]
    assert done["answer"] == answer
    assert done["guard_flags"] == []


async def test_stream_grounding_guard_skips_without_rag(monkeypatch, db, seeded):
    answer = "明天没有课，2026-01-01 也不用上课。"  # 没调用检索，不做资料事实校验
    events = [
        {"event": "on_chat_model_stream", "data": {"chunk": FakeChunk(answer)}},
        {"event": "on_chat_model_end", "data": {"output": AIMessage(content=answer)}},
    ]
    fake = FakeAgent(events=events)
    _patch_agent(monkeypatch, fake)

    chunks = []
    async for chunk in agent_service.stream_ask(
        "明天有什么课？", "Bearer token", user_id=seeded.stu_a.id
    ):
        chunks.append(chunk)
    done = parse_sse_events("".join(chunks))[-1]
    assert done["answer"] == answer
    assert done["guard_flags"] == []


async def test_stream_returns_plan_proposal_payload(monkeypatch, db, seeded):
    class FixedUuid:
        hex = "c" * 32

    monkeypatch.setattr(agent_service, "uuid4", lambda: FixedUuid())
    proposal = study_plan_service.propose_plan(
        db, seeded.stu_a.id, "明天上午复习数据库原理", "c" * 32
    )
    events = [
        {
            "event": "on_chat_model_stream",
            "data": {"chunk": FakeChunk("计划已生成，请点击确认保存。")},
        },
        {
            "event": "on_chat_model_end",
            "data": {"output": AIMessage(content="计划已生成，请点击确认保存。")},
        },
    ]
    fake = FakeAgent(events=events)
    _patch_agent(monkeypatch, fake)

    chunks = []
    async for chunk in agent_service.stream_ask(
        "帮我制定复习计划并保存", "Bearer token", user_id=seeded.stu_a.id
    ):
        chunks.append(chunk)
    done = parse_sse_events("".join(chunks))[-1]
    assert done["plan_proposal"]["id"] == proposal.id
    assert done["plan_proposal"]["status"] == "pending"
    assert done["plan_proposal"]["content"] == "明天上午复习数据库原理"
    assert done["guard_flags"] == []


async def test_ask_returns_plan_proposal_payload(monkeypatch, db, seeded):
    class FixedUuid:
        hex = "d" * 32

    monkeypatch.setattr(agent_service, "uuid4", lambda: FixedUuid())
    proposal = study_plan_service.propose_plan(
        db, seeded.stu_a.id, "明天上午复习数据库原理", "d" * 32
    )
    fake = FakeAgent(
        result={
            "messages": [
                HumanMessage(content="帮我制定复习计划并保存"),
                AIMessage(content="计划已生成，请点击确认保存。"),
            ]
        }
    )
    _patch_agent(monkeypatch, fake)

    result = await agent_service.ask(
        "帮我制定复习计划并保存", "Bearer token", user_id=seeded.stu_a.id
    )
    assert result["plan_proposal"]["id"] == proposal.id
    assert result["plan_proposal"]["status"] == "pending"
