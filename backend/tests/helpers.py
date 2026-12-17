"""测试公共工具：SSE 解析、鉴权头、假 Agent 与假向量库。"""

import json


def parse_sse_events(body: str) -> list[dict]:
    """把 SSE 响应体解析成事件字典列表（每个 data: 行一个事件）。"""
    events = []
    for raw_line in body.splitlines():
        line = raw_line.strip()
        if line.startswith("data:"):
            events.append(json.loads(line[len("data:") :].strip()))
    return events


def auth_header(token: str) -> dict:
    """构造带 Bearer token 的请求头。"""
    return {"Authorization": f"Bearer {token}"}


class FakeChunk:
    """流式片段：只提供 stream_ask 读取的 text 属性。"""

    def __init__(self, text: str):
        self.text = text


class FakeDoc:
    """向量检索结果：模拟 LangChain Document 的 page_content / metadata。"""

    def __init__(self, content: str, metadata: dict | None = None):
        self.page_content = content
        self.metadata = metadata or {}


class FakeAgent:
    """可控的假 Agent：记录调用参数，按预设结果或异常响应。"""

    def __init__(self, *, result=None, events=None, error=None):
        self.result = result
        self.events = events or []
        self.error = error
        self.invoke_payload = None
        self.invoke_config = None
        self.stream_payload = None
        self.stream_config = None

    async def ainvoke(self, payload, config=None):
        self.invoke_payload = payload
        self.invoke_config = config
        if self.error is not None:
            raise self.error
        return self.result

    async def astream_events(self, payload, version="v2", config=None):
        self.stream_payload = payload
        self.stream_config = config
        if self.error is not None:
            raise self.error
        for event in self.events:
            yield event
