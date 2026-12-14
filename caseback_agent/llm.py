"""One interface for every model call, so the provider is a setting.

Default: Ollama on the local machine (free). "replay" plays back recorded
drafts (the session baseline in eval/baselines/). The Anthropic provider is a
placeholder for later; switching means writing AnthropicClient.chat and
setting LLM_PROVIDER=anthropic, with no change to the agent code.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

import httpx

from .config import Settings, get_settings

_THINK = re.compile(r"<think>.*?</think>", re.S)


@dataclass
class ToolCall:
    name: str
    arguments: dict[str, Any]


@dataclass
class ChatReply:
    content: str
    tool_calls: list[ToolCall] = field(default_factory=list)
    raw: dict[str, Any] = field(default_factory=dict)

    def as_message(self) -> dict[str, Any]:
        """The assistant turn to append to the conversation."""
        msg: dict[str, Any] = {"role": "assistant", "content": self.content}
        if self.tool_calls:
            msg["tool_calls"] = [{"function": {"name": t.name, "arguments": t.arguments}}
                                 for t in self.tool_calls]
        return msg


class LLMClient(Protocol):
    name: str

    def chat(self, messages: list[dict[str, Any]], tools: list[dict] | None = None,
             format: dict | None = None) -> ChatReply: ...


def tool_result_message(name: str, result: Any) -> dict[str, Any]:
    content = result if isinstance(result, str) else json.dumps(result, ensure_ascii=False)
    return {"role": "tool", "tool_name": name, "content": content}


class OllamaClient:
    def __init__(self, settings: Settings | None = None, model: str | None = None):
        self.settings = settings or get_settings()
        self.model = model or self.settings.ollama_model
        self.name = f"ollama:{self.model}"
        self._http = httpx.Client(base_url=self.settings.ollama_host,
                                  timeout=self.settings.ollama_timeout_s)

    def ping(self) -> dict[str, Any]:
        """Check the server is up and the model is pulled."""
        tags = self._http.get("/api/tags").json().get("models", [])
        names = [m.get("name", "") for m in tags]
        return {"server": True, "model_pulled": self.model in names, "models": names}

    def chat(self, messages, tools=None, format=None) -> ChatReply:
        body: dict[str, Any] = {"model": self.model, "messages": messages, "stream": False,
                                "options": {"temperature": 0}}
        if tools:
            body["tools"] = tools
        if format:
            body["format"] = format
        if self.settings.ollama_think is not None:
            body["think"] = self.settings.ollama_think
        resp = self._http.post("/api/chat", json=body)
        if resp.status_code >= 400:
            raise RuntimeError(f"Ollama error {resp.status_code}: {resp.text[:500]}")
        data = resp.json()
        msg = data.get("message", {})
        calls = []
        for tc in msg.get("tool_calls") or []:
            fn = tc.get("function", {})
            args = fn.get("arguments") or {}
            if isinstance(args, str):
                try:
                    args = json.loads(args)
                except json.JSONDecodeError:
                    args = {"_raw": args}
            calls.append(ToolCall(name=fn.get("name", ""), arguments=args))
        content = _THINK.sub("", msg.get("content") or "").strip()
        return ChatReply(content=content, tool_calls=calls, raw=data)


class AnthropicClient:
    """Placeholder. When a budget exists, implement chat() with the official
    `anthropic` SDK (model from ANTHROPIC_MODEL, default claude-opus-5-5),
    mapping tools and tool results to the Messages API. The agent loop and
    the checks stay the same."""

    def __init__(self, settings: Settings | None = None):
        self.settings = settings or get_settings()
        self.name = f"anthropic:{self.settings.anthropic_model}"

    def chat(self, messages, tools=None, format=None) -> ChatReply:
        raise NotImplementedError(
            "The Anthropic provider is not built yet. Use LLM_PROVIDER=ollama for the free local demo.")


_CASE_ID = re.compile(r'"case_id"\s*:\s*"([^"]+)"')


class ReplayClient:
    """Plays back recorded drafts instead of calling a model.

    Used for the session baseline in eval/baselines/: drafts that Claude wrote
    in the build environment from the same case and retrieved chunks. The
    agent runs its normal searches and Python checks; only the generation
    step is replaced. fixed_only tells the agent to use the fixed pipeline,
    since a recording has no tool calls to replay."""

    fixed_only = True

    def __init__(self, settings: Settings | None = None, path: str | None = None):
        self.settings = settings or get_settings()
        self.path = Path(path or self.settings.replay_file)
        data = json.loads(self.path.read_text(encoding="utf-8"))
        self.drafts: dict[str, Any] = data["drafts"]
        self.meta: dict[str, Any] = data.get("meta", {})
        self.name = f"replay:{self.meta.get('label', self.path.stem)}"

    def chat(self, messages, tools=None, format=None) -> ChatReply:
        text = "\n".join(str(m.get("content", "")) for m in messages if m.get("role") == "user")
        m = _CASE_ID.search(text)
        if not m or m.group(1) not in self.drafts:
            return ChatReply(content="{}")
        return ChatReply(content=json.dumps(self.drafts[m.group(1)], ensure_ascii=False))


def get_client(settings: Settings | None = None) -> LLMClient:
    settings = settings or get_settings()
    if settings.llm_provider == "ollama":
        return OllamaClient(settings)
    if settings.llm_provider == "replay":
        return ReplayClient(settings)
    if settings.llm_provider == "anthropic":
        return AnthropicClient(settings)
    raise ValueError(f"Unknown LLM_PROVIDER {settings.llm_provider!r}")
