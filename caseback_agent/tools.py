"""The four tools the agent can call, plus the state they share."""
from __future__ import annotations

import difflib
import re
from dataclasses import dataclass, field
from typing import Any

from pydantic import ValidationError

from .checks import normalize, quote_in_chunk, run_checks
from .config import Settings
from .retrieve import PolicyIndex
from .schemas import Case, CheckReport, Chunk, Draft

POLICY_TYPES = ["inr", "snad", "returns", "seller_protection", "a_to_z", "general"]

DRAFT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "policy_matches": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "chunk_id": {"type": "string"},
                    "quote": {"type": "string"},
                    "why": {"type": "string"},
                },
                "required": ["chunk_id", "quote", "why"],
            },
        },
        "rebuttal": {"type": "string"},
        "missing": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["policy_matches", "rebuttal", "missing"],
}

TOOL_SPECS: list[dict[str, Any]] = [
    {"type": "function", "function": {
        "name": "read_case",
        "description": "Read the dispute case: order, buyer claim, seller facts and exhibit ids.",
        "parameters": {"type": "object", "properties": {}, "required": []}}},
    {"type": "function", "function": {
        "name": "search_policy",
        "description": ("Search the saved marketplace policy pages for this case's marketplace. "
                        "Returns chunks with chunk_id and text. Only these chunks can be cited."),
        "parameters": {"type": "object", "properties": {
            "query": {"type": "string", "description": "What policy rule to look for, in English"},
            "policy_type": {"type": "string", "enum": POLICY_TYPES,
                            "description": "Optional filter, e.g. inr for item not received"}},
            "required": ["query"]}}},
    {"type": "function", "function": {
        "name": "check_format",
        "description": "Check a rebuttal text alone: length, exhibit references, no outcome promises.",
        "parameters": {"type": "object", "properties": {"rebuttal": {"type": "string"}},
                       "required": ["rebuttal"]}}},
    {"type": "function", "function": {
        "name": "submit_draft",
        "description": ("Submit the final draft. Each quote must be copied word for word from the "
                        "cited chunk. Returns the check result; fix the issues and submit again if it fails."),
        "parameters": DRAFT_SCHEMA}},
]

_SENT = re.compile(r"(?<=[.!?])\s+|\n+")


def snap_quote(quote: str, chunk_text: str, threshold: float = 0.85) -> str | None:
    """If a quote is a near copy of one sentence in the chunk, return that exact
    sentence. Small models often change a word or two; the fix is logged."""
    target = normalize(quote)
    best, best_ratio = None, 0.0
    for sent in (s.strip() for s in _SENT.split(chunk_text)):
        if len(sent) < 15:
            continue
        r = difflib.SequenceMatcher(None, target, normalize(sent)).ratio()
        if r > best_ratio:
            best, best_ratio = sent, r
    return best if best is not None and best_ratio >= threshold else None


@dataclass
class ToolBox:
    case: Case
    index: PolicyIndex
    settings: Settings
    seen: dict[str, Chunk] = field(default_factory=dict)
    last_draft: Draft | None = None
    last_report: CheckReport | None = None
    notes: list[str] = field(default_factory=list)

    def search(self, query: str, policy_type: str | None = None) -> list[dict[str, Any]]:
        if policy_type not in POLICY_TYPES:
            policy_type = None
        hits = self.index.search(query, marketplace=self.case.marketplace, policy_type=policy_type)
        out = []
        for h in hits:
            self.seen[h.chunk.chunk_id] = h.chunk
            out.append({"chunk_id": h.chunk.chunk_id, "title": h.chunk.title,
                        "policy_type": h.chunk.policy_type, "text": h.chunk.text})
        return out

    def repair(self, draft: Draft) -> Draft:
        for m in draft.policy_matches:
            chunk = self.seen.get(m.chunk_id)
            if chunk and not quote_in_chunk(m.quote, chunk.text):
                fixed = snap_quote(m.quote, chunk.text)
                if fixed:
                    self.notes.append(f"quote in {m.chunk_id} snapped to the exact sentence")
                    m.quote = fixed
        return draft

    def evaluate(self, draft: Draft) -> CheckReport:
        draft = self.repair(draft)
        report = run_checks(draft, self.case, self.seen, self.settings)
        self.last_draft, self.last_report = draft, report
        return report

    def call(self, name: str, args: dict[str, Any]) -> dict[str, Any] | list:
        if name == "read_case":
            return self.case.model_dump()
        if name == "search_policy":
            return self.search(str(args.get("query", "")), args.get("policy_type"))
        if name == "check_format":
            probe = Draft(policy_matches=[], rebuttal=str(args.get("rebuttal", "")), missing=[])
            rep = run_checks(probe, self.case, self.seen, self.settings)
            issues = [i for i in rep.issues if i.code != "no_policy_match"]
            return {"passed": not issues, "issues": [i.model_dump() for i in issues]}
        if name == "submit_draft":
            try:
                draft = Draft.model_validate(args)
            except ValidationError as exc:
                return {"passed": False, "issues": [{"code": "bad_shape", "message": str(exc)[:400]}]}
            return self.evaluate(draft).model_dump()
        return {"error": f"unknown tool {name}"}
