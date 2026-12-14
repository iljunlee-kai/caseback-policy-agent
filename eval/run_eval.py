"""Evaluate on fictional cases.

Metrics:
  retrieval_hit   a top-k chunk of an expected policy type contains an expected keyword
  citation_exact  share of cited quotes found word for word in the cited chunk
  format_pass     all checks passed
  missing_ok      "missing" mentions what the case expects (only where set)

Usage:
  python -m eval.run_eval --retrieval-only          # no model needed
  python -m eval.run_eval                           # full run with the local model
  python -m eval.run_eval --cases data/cases        # the demo-marketplace cases
  LLM_PROVIDER=replay python -m eval.run_eval --markdown eval/baselines/claude-opus-5-5-report.md
                                                    # replay the recorded session baseline
"""
from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

from caseback_agent.agent import CaseAgent
from caseback_agent.checks import quote_in_chunk
from caseback_agent.render import evidence_pack_sections
from caseback_agent.retrieve import PolicyIndex
from caseback_agent.schemas import Case

ROOT = Path(__file__).resolve().parent.parent


def load_cases(folder: Path, only: set[str] | None = None) -> list[tuple[Case, dict]]:
    out = []
    for p in sorted(folder.glob("*.json")):
        data = json.loads(p.read_text(encoding="utf-8"))
        expect = data.pop("expect", {})
        case = Case.model_validate(data)
        if only and case.marketplace not in only:
            continue
        out.append((case, expect))
    return out


def retrieval_hit(index: PolicyIndex, case: Case, expect: dict) -> tuple[bool, list[str]]:
    query = f"{case.buyer_claim} {' '.join(case.seller_facts)}"
    hits = index.search(query, marketplace=case.marketplace)
    ids = [h.chunk.chunk_id for h in hits]
    types = set(expect.get("policy_types", []))
    kws = [k.lower() for k in expect.get("keywords_any", [])]
    for h in hits:
        if (not types or h.chunk.policy_type in types) and (not kws or any(k in h.chunk.text.lower() for k in kws)):
            return True, ids
    return False, ids


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--cases", type=Path, default=ROOT / "eval/cases")
    ap.add_argument("--retrieval-only", action="store_true")
    ap.add_argument("--mode", default="auto", choices=["auto", "agent", "fixed"])
    ap.add_argument("--marketplace", action="append", help="limit to ebay / amazon / demo")
    ap.add_argument("--out", type=Path, default=ROOT / "eval/results")
    ap.add_argument("--markdown", type=Path, help="also write sections 7-9 for every case to this file")
    args = ap.parse_args(argv)

    index = PolicyIndex.load()
    available = {c.marketplace for c in index.chunks}
    cases = load_cases(args.cases, set(args.marketplace) if args.marketplace else None)
    skipped = [c.case_id for c, _ in cases if c.marketplace not in available]
    cases = [(c, e) for c, e in cases if c.marketplace in available]
    if skipped:
        print(f"Skipped (no saved pages for that marketplace yet): {', '.join(skipped)}")
    if not cases:
        raise SystemExit("No cases to run.")

    agent = None if args.retrieval_only else CaseAgent(index=index)
    rows = []
    pages: list[str] = []
    for case, expect in cases:
        hit, ids = retrieval_hit(index, case, expect)
        row = {"case_id": case.case_id, "retrieval_hit": hit, "top_ids": ids}
        if agent:
            t0 = time.time()
            res = agent.run(case, mode=args.mode)
            matches = res.draft.policy_matches if res.draft else []
            by_id = {c.chunk_id: c for c in res.cited_chunks}
            exact = [m for m in matches if m.chunk_id in by_id and quote_in_chunk(m.quote, by_id[m.chunk_id].text)]
            row.update(
                mode=res.mode, format_pass=res.checks.passed,
                citation_exact=round(len(exact) / len(matches), 2) if matches else 0.0,
                issues=[i.code for i in res.checks.issues], seconds=round(time.time() - t0, 1),
            )
            pages.append(f"# {case.case_id}\n\n{case.buyer_claim}\n\n{evidence_pack_sections(res)}\n")
            want = expect.get("missing_should_mention")
            if want and res.draft:
                text = " ".join(res.draft.missing).lower() + " " + res.draft.rebuttal.lower()
                row["missing_ok"] = all(w in text for w in want)
        rows.append(row)
        print(json.dumps(row, ensure_ascii=False))

    n = len(rows)
    summary = {"cases": n, "retrieval_hit_rate": round(sum(r["retrieval_hit"] for r in rows) / n, 2)}
    if agent:
        summary["format_pass_rate"] = round(sum(r["format_pass"] for r in rows) / n, 2)
        summary["citation_exact_avg"] = round(sum(r["citation_exact"] for r in rows) / n, 2)
        summary["fallback_used"] = sum(r["mode"] == "fixed_pipeline" for r in rows)
        summary["avg_seconds"] = round(sum(r["seconds"] for r in rows) / n, 1)
        summary["model"] = agent.llm.name
        meta = getattr(agent.llm, "meta", None)
        if meta:  # replay: say plainly that no model ran in this evaluation
            summary["generation"] = meta.get("how_made", "recorded drafts")
            summary["fallback_used_note"] = "replay always uses the fixed pipeline; not a tool-calling failure"
    print(json.dumps(summary, indent=2))
    if args.markdown and pages:
        head = [f"# Evaluation report: {summary.get('model', '')}", "",
                "```json", json.dumps(summary, indent=2, ensure_ascii=False), "```", ""]
        args.markdown.write_text("\n".join(head) + "\n---\n\n".join(pages), encoding="utf-8")
    args.out.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    (args.out / f"eval-{stamp}.json").write_text(json.dumps({"summary": summary, "rows": rows}, indent=2))


if __name__ == "__main__":
    main()
