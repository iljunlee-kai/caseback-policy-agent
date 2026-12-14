import json

import httpx
from fastapi.testclient import TestClient

from caseback_agent import llm as llm_mod
from caseback_agent.config import Settings


def test_ollama_request_and_parsing(monkeypatch):
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen.update(json.loads(request.content))
        return httpx.Response(200, json={"message": {
            "role": "assistant", "content": "<think>hmm</think>ok",
            "tool_calls": [{"function": {"name": "search_policy", "arguments": '{"query": "tracking"}'}}]}})

    s = Settings()
    s.ollama_think = False
    client = llm_mod.OllamaClient(s)
    client._http = httpx.Client(base_url="http://ollama", transport=httpx.MockTransport(handler))
    reply = client.chat([{"role": "user", "content": "hi"}], tools=[{"type": "function"}], format={"type": "object"})
    assert seen["model"] == "qwen3.5:9b" and seen["stream"] is False and seen["think"] is False
    assert "tools" in seen and seen["format"] == {"type": "object"}
    assert reply.content == "ok"
    assert reply.tool_calls[0].name == "search_policy" and reply.tool_calls[0].arguments == {"query": "tracking"}


def test_anthropic_is_a_placeholder():
    s = Settings()
    s.llm_provider = "anthropic"
    client = llm_mod.get_client(s)
    assert client.name == "anthropic:claude-opus-5-5"


def test_api_search(monkeypatch, index, settings):
    from caseback_agent import api, retrieve

    monkeypatch.setattr(retrieve, "default_index", lambda: index)
    monkeypatch.setattr(api, "default_index", lambda: index)
    r = TestClient(api.app).post("/search", params={"query": "tracking delivered", "marketplace": "demo"})
    assert r.status_code == 200 and r.json()[0]["chunk_id"].startswith("demo-")
