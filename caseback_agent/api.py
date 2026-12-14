"""FastAPI service. Run: uvicorn caseback_agent.api:app --port 8000"""
from __future__ import annotations

from fastapi import FastAPI, HTTPException

from .agent import CaseAgent
from .config import get_settings
from .ingest import build_index
from .llm import OllamaClient
from .render import evidence_pack_sections
from .retrieve import PolicyIndex, default_index
from .schemas import AgentResult, Case

app = FastAPI(title="Caseback policy agent", version="0.1.0")


@app.get("/health")
def health() -> dict:
    s = get_settings()
    out: dict = {"provider": s.llm_provider,
                 "model": s.ollama_model if s.llm_provider == "ollama" else
                 s.anthropic_model if s.llm_provider == "anthropic" else str(s.replay_file.name)}
    try:
        idx = default_index()
        out["index"] = {"chunks": len(idx.chunks), "dense": idx.dense is not None}
    except FileNotFoundError as exc:
        out["index"] = {"error": str(exc)}
    if s.llm_provider == "ollama":
        try:
            out["ollama"] = OllamaClient(s).ping()
        except Exception as exc:
            out["ollama"] = {"server": False, "error": str(exc)[:200]}
    return out


@app.post("/reindex")
def reindex(dense: bool = True) -> dict:
    info = build_index(dense=dense)
    default_index.cache_clear()
    return info


@app.post("/search")
def search(query: str, marketplace: str | None = None, policy_type: str | None = None) -> list[dict]:
    hits = default_index().search(query, marketplace, policy_type)
    return [{"chunk_id": h.chunk.chunk_id, "score": h.score, "via": h.via,
             "title": h.chunk.title, "text": h.chunk.text} for h in hits]


@app.post("/analyze", response_model=AgentResult)
def analyze(case: Case, mode: str = "auto") -> AgentResult:
    if mode not in {"auto", "agent", "fixed"}:
        raise HTTPException(400, "mode must be auto, agent or fixed")
    try:
        return CaseAgent().run(case, mode=mode)
    except FileNotFoundError as exc:
        raise HTTPException(409, str(exc)) from exc


@app.post("/analyze/markdown")
def analyze_markdown(case: Case, mode: str = "auto") -> dict:
    result = analyze(case, mode)
    return {"markdown": evidence_pack_sections(result), "passed": result.checks.passed}


