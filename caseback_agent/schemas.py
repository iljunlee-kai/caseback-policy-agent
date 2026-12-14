"""Data shapes shared by the pipeline, the API and the evaluation."""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

Marketplace = Literal["ebay", "amazon", "demo"]
PolicyType = Literal["inr", "snad", "returns", "seller_protection", "a_to_z", "general"]


class Exhibit(BaseModel):
    id: str = Field(description="Exhibit id used in the evidence pack, e.g. E1")
    kind: str = Field(description="tracking, photo, message, invoice, ...")
    description: str


class Case(BaseModel):
    case_id: str
    marketplace: Marketplace
    dispute_type: PolicyType
    order_summary: str
    buyer_claim: str
    seller_facts: list[str]
    exhibits: list[Exhibit] = Field(default_factory=list)


class Chunk(BaseModel):
    chunk_id: str
    doc_id: str
    title: str
    marketplace: str
    policy_type: str
    source_url: str
    checked_on: str
    text: str


class Hit(BaseModel):
    chunk: Chunk
    score: float
    via: list[str] = Field(default_factory=list, description="bm25 and/or dense")


class PolicyMatch(BaseModel):
    chunk_id: str
    quote: str = Field(description="Sentence copied word for word from the chunk")
    why: str = Field(description="Why this policy line helps the seller in this case")


class Draft(BaseModel):
    policy_matches: list[PolicyMatch]
    rebuttal: str
    missing: list[str] = Field(default_factory=list)


class CheckIssue(BaseModel):
    code: str
    message: str


class CheckReport(BaseModel):
    passed: bool
    issues: list[CheckIssue] = Field(default_factory=list)


class TraceStep(BaseModel):
    step: int
    kind: Literal["tool_call", "model_text", "fallback", "revision", "note"]
    name: str = ""
    detail: str = ""


class AgentResult(BaseModel):
    case_id: str
    mode: Literal["agent", "fixed_pipeline"]
    model: str
    draft: Draft | None
    checks: CheckReport
    cited_chunks: list[Chunk] = Field(default_factory=list)
    trace: list[TraceStep] = Field(default_factory=list)
    seconds: float = 0.0
