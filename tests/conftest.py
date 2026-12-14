from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from caseback_agent.config import Settings
from caseback_agent.ingest import build_index
from caseback_agent.llm import ChatReply, ToolCall
from caseback_agent.retrieve import PolicyIndex
from caseback_agent.schemas import Case

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture()
def settings(tmp_path) -> Settings:
    s = Settings()
    s.policy_dir = tmp_path / "no_real_pages"
    s.index_dir = tmp_path / "index"
    return s


@pytest.fixture()
def index(settings) -> PolicyIndex:
    build_index(settings, dense=False)
    return PolicyIndex.load(settings, use_dense=False)


def load_case(name: str) -> Case:
    data = json.loads((ROOT / "data/cases" / f"{name}.json").read_text())
    data.pop("expect", None)
    return Case.model_validate(data)


@pytest.fixture()
def inr_case() -> Case:
    return load_case("demo-inr-01")


def first_sentence_with(text: str, word: str) -> str:
    for s in re.split(r"(?<=[.!?])\s+|\n+", text):
        if word in s.lower() and len(s) > 25:
            return s.strip()
    return text.split(".")[0] + "."


GOOD_REBUTTAL = ("Tracking shows the item was delivered on 2026-11-06 to the city and postal code "
                 "on the order (Exhibit E1). It was shipped to the address on the order (Exhibit E2).")


class ToolUsingMock:
    """Behaves like a model that calls the tools correctly."""
    name = "mock:tools"

    def __init__(self, bad_first_quote: bool = False):
        self.calls = 0
        self.bad_first_quote = bad_first_quote
        self.submits = 0

    def chat(self, messages, tools=None, format=None):
        self.calls += 1
        last_tools = [m for m in messages if m["role"] == "tool"]
        names = [m["tool_name"] for m in last_tools]
        if "read_case" not in names:
            return ChatReply("", [ToolCall("read_case", {})])
        if "search_policy" not in names:
            return ChatReply("", [ToolCall("search_policy", {"query": "item not received tracking delivered", "policy_type": "inr"})])
        results = json.loads(next(m for m in last_tools if m["tool_name"] == "search_policy")["content"])
        chunk = next(r for r in results if "delivered" in r["text"])
        quote = first_sentence_with(chunk["text"], "delivered")
        self.submits += 1
        if self.bad_first_quote and self.submits == 1:
            quote = "The seller always wins whenever any tracking number exists at all."
        draft = {"policy_matches": [{"chunk_id": chunk["chunk_id"], "quote": quote, "why": "Tracking shows delivery."}],
                 "rebuttal": GOOD_REBUTTAL, "missing": []}
        return ChatReply("", [ToolCall("submit_draft", draft)])


class JsonOnlyMock:
    """A model that never calls tools; answers the fixed pipeline with JSON."""
    name = "mock:json"

    def __init__(self, first_bad: bool = False):
        self.first_bad = first_bad
        self.json_calls = 0

    def chat(self, messages, tools=None, format=None):
        if tools:
            return ChatReply("I think the seller should win.")
        self.json_calls += 1
        prompt = messages[1]["content"]
        blocks = dict(re.findall(r"\[([\w\-]+#\d+)\][^\n]*\n(.*?)(?=\n\n\[|\n\nWrite the draft)", prompt, re.S))
        cid = next(k for k, v in blocks.items() if "delivered" in v and k.startswith("demo-inr"))
        quote = first_sentence_with(blocks[cid], "delivered")
        rebuttal = GOOD_REBUTTAL
        if self.first_bad and self.json_calls == 1:
            rebuttal = GOOD_REBUTTAL + " You will definitely win this case."
        return ChatReply(json.dumps({"policy_matches": [{"chunk_id": cid, "quote": quote, "why": "Delivered."}],
                                     "rebuttal": rebuttal, "missing": []}))
