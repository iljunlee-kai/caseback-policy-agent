from caseback_agent.agent import CaseAgent
from caseback_agent.render import evidence_pack_sections

from .conftest import GOOD_REBUTTAL, JsonOnlyMock, ToolUsingMock, first_sentence_with


def test_agent_mode_with_tool_calls(index, settings, inr_case):
    res = CaseAgent(llm=ToolUsingMock(), index=index, settings=settings).run(inr_case)
    assert res.mode == "agent" and res.checks.passed
    assert [t.name for t in res.trace if t.kind == "tool_call"] == ["read_case", "search_policy", "submit_draft"]
    md = evidence_pack_sections(res)
    assert "## 7. Policy match" in md and "Checked on 2026-12-15" in md


def test_agent_fixes_bad_quote_after_feedback(index, settings, inr_case):
    mock = ToolUsingMock(bad_first_quote=True)
    res = CaseAgent(llm=mock, index=index, settings=settings).run(inr_case)
    assert res.checks.passed and mock.submits == 2


def test_fallback_when_model_does_not_call_tools(index, settings, inr_case):
    res = CaseAgent(llm=JsonOnlyMock(), index=index, settings=settings).run(inr_case)
    assert res.mode == "fixed_pipeline" and res.checks.passed


def test_fixed_pipeline_revises_once(index, settings, inr_case):
    mock = JsonOnlyMock(first_bad=True)
    res = CaseAgent(llm=mock, index=index, settings=settings).run(inr_case, mode="fixed")
    assert res.checks.passed and mock.json_calls == 2
    assert any(t.kind == "revision" for t in res.trace)


def test_replay_provider_plays_back_a_recorded_draft(index, settings, inr_case, tmp_path):
    """The replay provider skips the model but keeps searches and checks."""
    import json
    from caseback_agent.llm import ReplayClient
    box_hits = index.search("delivered tracking postal code", marketplace=inr_case.marketplace)
    chunk = box_hits[0].chunk
    quote = first_sentence_with(chunk.text, "deliver")
    bad = {"policy_matches": [{"chunk_id": "not-a-chunk", "quote": quote, "why": "x"}],
           "rebuttal": GOOD_REBUTTAL, "missing": []}
    rec = tmp_path / "rec.json"
    rec.write_text(json.dumps({"meta": {"label": "test"}, "drafts": {inr_case.case_id: bad}}))
    res = CaseAgent(llm=ReplayClient(settings, path=str(rec)), index=index, settings=settings).run(inr_case)
    assert res.mode == "fixed_pipeline"
    assert res.model == "replay:test"
    assert not res.checks.passed  # a recorded draft is checked like any other
    assert "unknown_chunk" in [i.code for i in res.checks.issues]
