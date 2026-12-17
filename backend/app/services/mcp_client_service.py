import json
from langchain_mcp_adapters.client import MultiServerMCPClient

from app.common.exceptions import BusinessException
from app.config import settings


async def call_get_my_schedules(authorization: str, date: str | None = None) -> dict:
    """调试入口：不经模型，用当前登录用户的身份直接调用 MCP 的 get_my_schedules 工具。"""
    # 1. 创建客户端：以 streamable HTTP 连接本地 MCP 服务，并透传当前用户的 Authorization
    client = MultiServerMCPClient(
        {
            "campus": {
                "transport": "streamable_http",
                "url": f"http://{settings.MCP_HOST}:{settings.MCP_PORT}{settings.MCP_PATH}",
                "headers": {"Authorization": authorization},
            }
        }
    )
    # 2. 从 MCP 服务加载工具定义，按名称取出目标工具
    tools = await client.get_tools(server_name="campus")
    tool = next((t for t in tools if t.name == "get_my_schedules"), None)
    if tool is None:
        raise BusinessException(
            message="未找到工具【get_my_schedules】，请确认 MCP 服务是否正常启动"
        )
    # 3. 调用工具：日期可选，不传则返回本周课表
    payload = {}
    if date:
        payload["date"] = date
    result = await tool.ainvoke(payload)

    return json.loads(result[0]["text"])
