"""Render a result as sections 7-9 of the Caseback evidence pack."""
from __future__ import annotations

from .schemas import AgentResult


def evidence_pack_sections(result: AgentResult) -> str:
    d = result.draft
    if d is None:
        return "No draft was produced. See the checks and trace."
    by_id = {c.chunk_id: c for c in result.cited_chunks}
    lines = ["## 7. Policy match", ""]
    for i, m in enumerate(d.policy_matches, 1):
        ch = by_id.get(m.chunk_id)
        lines.append(f'{i}. "{m.quote}"')
        lines.append(f"   Why it applies: {m.why}")
        if ch:
            lines.append(f"   Source: {ch.title}, {ch.source_url}. Checked on {ch.checked_on}.")
        lines.append("")
    lines += ["## 8. Ready-to-submit response", "", d.rebuttal.strip(), "", "## 9. What's missing", ""]
    lines += [f"- {x}" for x in d.missing] or ["- Nothing flagged."]
    status = "passed" if result.checks.passed else "NOT passed: " + "; ".join(i.code for i in result.checks.issues)
    lines += ["", f"_Checks {status}. Model {result.model}, {result.mode}, {result.seconds}s._"]
    return "\n".join(lines)
