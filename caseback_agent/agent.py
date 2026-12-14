"""Agent loop with a fixed-pipeline fallback.

1. Agent mode: the model calls read_case -> search_policy -> submit_draft
   and fixes its draft until the Python checks pass (max N steps).
2. Fixed pipeline: if the model's tool calling stalls (common with small
   local models), run search -> one structured JSON call -> checks ->
   up to two revisions. Same checks, same output shape.
"""
from __future__ import annotations

import json
import time
from typing import Any

from pydantic import ValidationError

from .config import Settings, get_settings
from .llm import LLMClient, get_client, tool_result_message
from .retrieve import PolicyIndex, default_index
from .schemas import AgentResult, Case, CheckIssue, CheckReport, Draft, TraceStep
from .tools import DRAFT_SCHEMA, TOOL_SPECS, ToolBox

SYSTEM = """You help an online seller answer a marketplace dispute (eBay or Amazon).
Work only from the case and from policy chunks returned by search_policy.

Rules:
- Cite policy only with chunk_ids you received from search_policy.
- Each quote must be ONE sentence copied word for word from that chunk.
- The rebuttal is in English, factual and polite, under {max_chars} characters.
- Refer to the seller's evidence as "Exhibit <id>" using only the case's exhibit ids.
- Never promise or predict the outcome (no "you will win", "guaranteed").
- List in "missing" any evidence the seller should still collect.

Steps: call read_case, then search_policy (one or more times), then submit_draft.
If submit_draft reports issues, fix exactly those and submit again."""

DRAFT_INSTRUCTIONS = """Write the draft as JSON with keys policy_matches, rebuttal, missing.
policy_matches: 1-3 items, each {{"chunk_id", "quote", "why"}}. The quote must be copied
word for word from the chunk text below. Use only these chunk_ids: {ids}."""


def _parse_draft(text: str) -> Draft | None:
    text = text.strip()
    if text.startswith("```"):
        text = text.strip("`")
        text = text[text.find("{"):]
    try:
        return Draft.model_validate(json.loads(text[text.find("{"): text.rfind("}") + 1]))
    except (ValueError, ValidationError):
        return None


def _issues_text(report: CheckReport) -> str:
    return "\n".join(f"- {i.code}: {i.message}" for i in report.issues)


class CaseAgent:
    def __init__(self, llm: LLMClient | None = None, index: PolicyIndex | None = None,
                 settings: Settings | None = None):
        self.settings = settings or get_settings()
        self.llm = llm or get_client(self.settings)
        self.index = index or default_index()

    # ---------- agent mode ----------
    def _agent_loop(self, box: ToolBox, trace: list[TraceStep]) -> bool:
        messages: list[dict[str, Any]] = [
            {"role": "system", "content": SYSTEM.format(max_chars=self.settings.max_rebuttal_chars)},
            {"role": "user", "content": f"Case {box.case.case_id}: prepare the policy match and rebuttal."},
        ]
        nudges = 0
        for step in range(1, self.settings.max_agent_steps + 1):
            reply = self.llm.chat(messages, tools=TOOL_SPECS)
            messages.append(reply.as_message())
            if not reply.tool_calls:
                trace.append(TraceStep(step=step, kind="model_text", detail=reply.content[:300]))
                draft = _parse_draft(reply.content)
                if draft is not None:  # model answered with JSON instead of calling the tool
                    report = box.evaluate(draft)
                    trace.append(TraceStep(step=step, kind="note", name="checks",
                                           detail="passed" if report.passed else _issues_text(report)))
                    if report.passed:
                        return True
                nudges += 1
                if nudges > 1:
                    return False
                messages.append({"role": "user", "content": "Use the tools. Finish by calling submit_draft."})
                continue
            for call in reply.tool_calls:
                result = box.call(call.name, call.arguments)
                trace.append(TraceStep(step=step, kind="tool_call", name=call.name,
                                       detail=json.dumps(call.arguments, ensure_ascii=False)[:300]))
                messages.append(tool_result_message(call.name, result))
                if call.name == "submit_draft" and isinstance(result, dict) and result.get("passed"):
                    return True
        return False

    # ---------- fixed pipeline ----------
    def _fixed_pipeline(self, box: ToolBox, trace: list[TraceStep], start: int) -> None:
        c = box.case
        queries = [f"{c.dispute_type} {c.buyer_claim}", " ".join(c.seller_facts)]
        for q in queries:
            box.search(q, c.dispute_type)
        box.search(c.buyer_claim)  # unfiltered, in case the page has another policy_type
        trace.append(TraceStep(step=start, kind="fallback", name="search_policy",
                               detail=f"{len(box.seen)} chunks: {', '.join(box.seen)}"))
        context = "\n\n".join(f"[{cid}] ({ch.title})\n{ch.text}" for cid, ch in box.seen.items())
        messages: list[dict[str, Any]] = [
            {"role": "system", "content": SYSTEM.format(max_chars=self.settings.max_rebuttal_chars)},
            {"role": "user", "content": (
                f"CASE\n{c.model_dump_json(indent=2)}\n\nPOLICY CHUNKS\n{context}\n\n"
                + DRAFT_INSTRUCTIONS.format(ids=", ".join(box.seen)))},
        ]
        for attempt in range(3):
            reply = self.llm.chat(messages, format=DRAFT_SCHEMA)
            draft = _parse_draft(reply.content)
            kind = "fallback" if attempt == 0 else "revision"
            if draft is None:
                trace.append(TraceStep(step=start + attempt + 1, kind=kind, name="draft",
                                       detail="model did not return valid JSON"))
                messages += [reply.as_message(),
                             {"role": "user", "content": "Return only the JSON object described above."}]
                continue
            report = box.evaluate(draft)
            trace.append(TraceStep(step=start + attempt + 1, kind=kind, name="draft",
                                   detail="checks passed" if report.passed else _issues_text(report)))
            if report.passed:
                return
            messages += [reply.as_message(),
                         {"role": "user", "content": "Fix only these issues and return the full JSON again:\n"
                          + _issues_text(report)}]

    def run(self, case: Case, mode: str = "auto") -> AgentResult:
        """mode: "auto" (agent, then fallback), "agent", or "fixed"."""
        t0 = time.time()
        box = ToolBox(case=case, index=self.index, settings=self.settings)
        trace: list[TraceStep] = []
        used = "agent"
        ok = False
        if mode == "auto" and getattr(self.llm, "fixed_only", False):
            mode = "fixed"  # a recording has no tool calls to replay
        if mode in ("auto", "agent"):
            try:
                ok = self._agent_loop(box, trace)
            except Exception as exc:  # model or connection trouble: try the fixed path
                trace.append(TraceStep(step=len(trace) + 1, kind="note", name="agent_error", detail=str(exc)[:300]))
        if not ok and mode in ("auto", "fixed"):
            used = "fixed_pipeline"
            self._fixed_pipeline(box, trace, start=len(trace) + 1)
        for n in box.notes:
            trace.append(TraceStep(step=len(trace) + 1, kind="note", name="repair", detail=n))
        report = box.last_report or CheckReport(passed=False, issues=[])
        if box.last_draft is None and not report.issues:
            report = CheckReport(passed=False, issues=[CheckIssue(code="no_draft", message="No draft was produced.")])
        cited = [box.seen[m.chunk_id] for m in (box.last_draft.policy_matches if box.last_draft else [])
                 if m.chunk_id in box.seen]
        return AgentResult(case_id=case.case_id, mode=used, model=self.llm.name, draft=box.last_draft,
                           checks=report, cited_chunks=cited, trace=trace,
                           seconds=round(time.time() - t0, 2))
