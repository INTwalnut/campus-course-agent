"""ReAct Agent：加载 MCP 工具、组织提示词、调用模型，并支持流式输出。"""

import json
import logging
from datetime import date
from uuid import uuid4

from langchain.agents import create_agent
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage
from langchain_mcp_adapters.client import MultiServerMCPClient
from langchain_openai import ChatOpenAI
from langgraph.errors import GraphRecursionError

from app.common.exceptions import BusinessException
from app.config import settings
from app.schemas.chat import ChatMessage

logger = logging.getLogger(__name__)

SYSTEM_PROMPT = """你是校园课程智能助手，使用中文回答。
今天是 {today}。用户说“明天”“下周三”等相对时间时，先按今天换算成具体日期（YYYY-MM-DD），
再作为 date 参数查询；不清楚课程或日期时不要猜，先追问。

回答流程：
1. 先判断是否需要查询课表；需要时调用 get_my_schedules（可按 date 过滤，也可取全部再筛选）。
2. 只依据本轮工具返回的数据回答，不编造课程、地点或时间。
3. 工具返回 error 时说明查询失败（例如 MCP 服务不可用），不要把它解释成没有课程。
4. 正常返回但没有符合条件的课程时，说明该日期没有课程安排。
5. 展示课程时给出日期、节次、课程名称与地点，并按日期、节次排序。

课程资料：
6. 学生问课程内容、实验要求、作业说明等资料类问题时，调用 search_course_docs 检索已上传的课程资料。
7. 检索返回 error 时说明资料检索失败；items 为空时说明资料库里没有相关内容，不能凭记忆回答。
8. 引用资料时标注来源文件名，不要编造片段里没有的内容。

学习计划：
9. 只有用户明确要求“保存”“记录”或“存下来”学习计划时，才调用 save_study_plan；只要求规划时仅返回计划文字。
10. 保存时把完整的计划正文交给工具，不要传用户 ID；工具成功后本轮不得再次调用。
11. 保存失败时如实说明失败；返回“保存状态不确定”时提醒用户到学习计划页面核对，不要在本轮重试。
最终回答要区分“已给出计划”与“已保存”。
"""


def _build_model() -> ChatOpenAI:
    """根据配置创建模型的客户端请求，此时尚未发送实际的对话请求。"""
    # 缺少密钥时立即提示配置问题，避免到远端调用时才失败
    if not settings.LLM_API_KEY.strip():
        raise BusinessException(message="未配置 LLM_API_KEY，请先填写模型密钥")

    return ChatOpenAI(
        model=settings.LLM_MODEL_NAME,
        base_url=settings.LLM_BASE_URL,
        api_key=settings.LLM_API_KEY,
        # 较低随机性，适合按查询结果组织回答
        temperature=0.3,
        # 显式关闭 DeepSeek 思考模式，保持纯文本历史格式适用
        extra_body={"thinking": {"type": "disabled"}},
    )


async def _load_mcp_tools(authorization: str, turn_id: str):
    """加载绑定本次 JWT 与本轮轮次 ID 的 MCP 工具。

    turn_id 随同一轮加载的工具一起传入，Agent 后续调用这些工具时继续使用
    该请求头；MCP 侧据此保证同一轮对话最多保存一条学习计划。
    """
    client = MultiServerMCPClient(
        {
            "campus": {  # 本地连接别名，必须与 get_tools 的 server_name 一致
                "transport": "streamable_http",
                "url": f"http://{settings.MCP_HOST}:{settings.MCP_PORT}{settings.MCP_PATH}",
                "headers": {
                    "Authorization": authorization,
                    "X-Chat-Turn-Id": turn_id,
                },
            }
        }
    )
    try:
        # 这里只加载工具定义；具体选哪个工具、传什么参数，交给 Agent 决定
        return await client.get_tools(server_name="campus")
    except Exception as exc:
        logger.exception("加载 campus MCP 工具失败")
        raise BusinessException(
            message="加载课程工具失败，请检查 MCP 服务和后端日志"
        ) from exc


def _build_messages(history: list[ChatMessage], question: str) -> list[BaseMessage]:
    """根据历史对话构建模型请求。"""
    # 接口角色已由 Literal 校验；按角色选择消息类，保留用户与助手的发言身份
    message_types = {"user": HumanMessage, "assistant": AIMessage}
    messages = [message_types[item.role](content=item.content) for item in history]
    # 当前问题必须排在历史之后，避免模型把旧问题当作本次需要处理的问题
    return [*messages, HumanMessage(content=question)]


def _read_result(messages: list[BaseMessage]) -> dict:
    """读取模型的最终回复，返回格式：
    {"answer": "你好，我是校园课程助手", "tools_used": ["get_my_schedules"]}
    """
    last_message = messages[-1] if messages else None
    # 只接受本轮最后一条无工具调用的助手消息，避免误取中间消息
    if not isinstance(last_message, AIMessage) or last_message.tool_calls:
        raise BusinessException(message="助手未生成最终回答，请重新提问")

    # text 兼容字符串正文与文本块；去掉首尾空白后再检查
    answer = last_message.text.strip()
    if not answer:
        raise BusinessException(message="助手未生成最终回答，请重新提问")

    # 同一工具可能被重复调用；按首次出现顺序去重，只返回名称清单
    tools_used = list(
        dict.fromkeys(
            call["name"]
            for message in messages
            if isinstance(message, AIMessage)
            for call in message.tool_calls
        )
    )
    return {"answer": answer, "tools_used": tools_used}


def _system_prompt() -> str:
    """注入当天的日期，供模型换算相对时间。"""
    return SYSTEM_PROMPT.format(today=date.today().isoformat())


async def ask(question: str, history: list[ChatMessage], authorization: str) -> dict:
    """非流式问答：一次性返回完整回答与用到的工具。"""
    model = _build_model()
    tools = await _load_mcp_tools(authorization, uuid4().hex)
    if not tools:
        raise BusinessException(
            message="MCP 未返回任何可用的工具，请检查 MCP 服务和后端日志"
        )
    agent = create_agent(model, tools, system_prompt=_system_prompt())
    input_messages = _build_messages(history, question)
    try:
        result = await agent.ainvoke(
            {"messages": input_messages},
            config={"recursion_limit": settings.AGENT_RECURSION_LIMIT},
        )
    except GraphRecursionError as exc:
        logger.exception("Agent 达到了图步骤上限")
        raise BusinessException(
            message="本次处理的步骤过多，请缩小问题范围后重试"
        ) from exc
    except BusinessException:
        raise
    except Exception as exc:
        logger.exception("模型调用失败")
        raise BusinessException(
            message="模型调用失败，请检查模型服务和后端日志"
        ) from exc

    new_messages = result["messages"][len(input_messages) :]
    return _read_result(new_messages)


# ---------------------------------------------------------------- 流式问答


def _sse(event_type: str, data: dict) -> str:
    """将事件类型和数据编码为一条 SSE 消息。"""
    # ensure_ascii=False 让中文直接以中文出现，末尾的 \n\n 表示一条事件结束
    payload = json.dumps({"type": event_type, **data}, ensure_ascii=False)
    return f"data: {payload}\n\n"


def _tool_payload(output):
    """取出工具返回的载荷：字符串/字典原样返回，对象则读 content（兼容文本块列表）。"""
    if isinstance(output, (str, dict)):
        return output
    content = getattr(output, "content", None)
    if isinstance(content, list):
        # 新版消息格式里 content 可能是 [{"type": "text", "text": "..."}] 之类的块列表
        content = "".join(
            block.get("text", "") if isinstance(block, dict) else str(block)
            for block in content
        )
    return content


def _tool_ok(output) -> bool:
    """工具自身返回 error 字段时视为失败，供前端区分成功与失败。

    先按 JSON 解析再检查顶层是否含 error 字段；正文里出现 "error" 字样
    （例如资料片段讨论错误处理）不算失败，非 JSON 文本也不当作失败。
    """
    payload = _tool_payload(output)
    if isinstance(payload, str):
        try:
            payload = json.loads(payload)
        except (TypeError, ValueError):
            return True
    if isinstance(payload, dict):
        return "error" not in payload
    return True


async def stream_ask(question: str, history: list[ChatMessage], authorization: str):
    """执行 Agent，并依次返回处理状态、工具过程和回答。"""
    try:
        yield _sse("status", {"message": "正在加载课程工具"})
        model = _build_model()
        tools = await _load_mcp_tools(authorization, uuid4().hex)
        if not tools:
            raise BusinessException(
                message="MCP 未返回任何可用的工具，请检查 MCP 服务和后端日志"
            )

        agent = create_agent(model, tools, system_prompt=_system_prompt())
        input_messages = _build_messages(history, question)
        collected: list[BaseMessage] = []
        yield _sse("status", {"message": "正在生成回答"})

        async for event in agent.astream_events(
            {"messages": input_messages},
            version="v2",
            config={"recursion_limit": settings.AGENT_RECURSION_LIMIT},
        ):
            kind = event["event"]
            if kind == "on_chat_model_stream":
                text = event["data"]["chunk"].text
                if text:
                    yield _sse("token", {"content": text})
            elif kind == "on_tool_start":
                yield _sse(
                    "tool_start",
                    {
                        "name": event["name"],
                        "args": event["data"].get("input") or {},
                    },
                )
            elif kind == "on_tool_end":
                yield _sse(
                    "tool_end",
                    {
                        "name": event["name"],
                        "ok": _tool_ok(event["data"].get("output")),
                    },
                )
            elif kind == "on_chat_model_end":
                output = event["data"].get("output")
                if isinstance(output, AIMessage):
                    collected.append(output)

        yield _sse("done", _read_result(collected))
    except BusinessException as exc:
        yield _sse("error", {"message": exc.message})
    except GraphRecursionError:
        logger.exception("Agent 达到了图步骤上限")
        yield _sse("error", {"message": "本次处理的步骤过多，请缩小问题范围后重试"})
    except Exception:
        logger.exception("流式对话失败")
        yield _sse("error", {"message": "对话失败，请查看后端日志"})
