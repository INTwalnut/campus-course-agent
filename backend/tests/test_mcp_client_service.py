"""MCP 调试客户端与调试接口测试。"""

import json

import pytest

from app.common.exceptions import BusinessException
from app.services import mcp_client_service


class FakeTool:
    def __init__(self, name, result=None):
        self.name = name
        self.result = result
        self.payloads = []

    async def ainvoke(self, payload):
        self.payloads.append(payload)
        return self.result


async def test_call_get_my_schedules_success(monkeypatch):
    tool = FakeTool(
        "get_my_schedules",
        [{"text": json.dumps({"items": [{"course_name": "数据库原理"}], "count": 1})}],
    )
    captured = {}

    class FakeClient:
        def __init__(self, config):
            captured["config"] = config

        async def get_tools(self, server_name):
            captured["server_name"] = server_name
            return [FakeTool("other_tool"), tool]

    monkeypatch.setattr(mcp_client_service, "MultiServerMCPClient", FakeClient)

    result = await mcp_client_service.call_get_my_schedules("Bearer tk", "2026-12-15")

    assert result == {"items": [{"course_name": "数据库原理"}], "count": 1}
    assert tool.payloads == [{"date": "2026-12-15"}]
    headers = captured["config"]["campus"]["headers"]
    assert headers == {"Authorization": "Bearer tk"}
    assert captured["server_name"] == "campus"


async def test_call_get_my_schedules_without_date(monkeypatch):
    tool = FakeTool("get_my_schedules", [{"text": json.dumps({"items": [], "count": 0})}])

    class FakeClient:
        def __init__(self, config):
            pass

        async def get_tools(self, server_name):
            return [tool]

    monkeypatch.setattr(mcp_client_service, "MultiServerMCPClient", FakeClient)

    result = await mcp_client_service.call_get_my_schedules("Bearer tk")
    assert tool.payloads == [{}]
    assert result == {"items": [], "count": 0}


async def test_call_get_my_schedules_missing_tool(monkeypatch):
    class FakeClient:
        def __init__(self, config):
            pass

        async def get_tools(self, server_name):
            return [FakeTool("other_tool")]

    monkeypatch.setattr(mcp_client_service, "MultiServerMCPClient", FakeClient)
    with pytest.raises(BusinessException, match="未找到工具"):
        await mcp_client_service.call_get_my_schedules("Bearer tk")


async def test_mcp_debug_endpoint_passes_authorization(client, seeded, monkeypatch):
    captured = {}

    async def fake_call(authorization, date=None):
        captured["authorization"] = authorization
        captured["date"] = date
        return [{"date": "2026-12-15", "course_name": "数据库原理"}]

    monkeypatch.setattr(mcp_client_service, "call_get_my_schedules", fake_call)

    resp = await client.get(
        "/api/mcp/my-schedules",
        headers=seeded.aaa_headers,
        params={"date": "2026-12-15"},
    )
    body = resp.json()
    assert body["code"] == 200
    assert body["data"] == [{"date": "2026-12-15", "course_name": "数据库原理"}]
    assert captured["authorization"].startswith("Bearer ")
    assert captured["date"] == "2026-12-15"
