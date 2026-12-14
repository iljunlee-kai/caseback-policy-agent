from caseback_agent.checks import run_checks
from caseback_agent.ingest import chunk_text, parse_page
from caseback_agent.schemas import Draft, PolicyMatch
from caseback_agent.tools import snap_quote

import pytest


def test_chunking_keeps_heading_with_body():
    text = "# Title\n\n" + ("Sentence one is here. " * 30) + "\n\n# Next\n\nShort body."
    chunks = chunk_text(text, size=300, overlap=50)
    assert all(not c.strip().endswith("# Next") for c in chunks)
    assert any(c.startswith("# Title") for c in chunks)


def test_header_required(tmp_path):
    p = tmp_path / "x.md"
    p.write_text("---\ntitle: t\n---\nbody")
    with pytest.raises(ValueError, match="missing"):
        parse_page(p)


def test_search_filters_marketplace_and_type(index):
    hits = index.search("package never arrived tracking delivered", marketplace="demo", policy_type="inr")
    assert hits and hits[0].chunk.policy_type in {"inr", "general"}
    assert index.search("tracking", marketplace="ebay") == []


def _draft(index, quote, rebuttal):
    chunk = next(c for c in index.chunks if "delivered to the buyer's address" in c.text)
    return Draft(policy_matches=[PolicyMatch(chunk_id=chunk.chunk_id, quote=quote, why="w")],
                 rebuttal=rebuttal, missing=[]), {chunk.chunk_id: chunk}


def test_checks_pass_on_verbatim_quote(index, inr_case, settings):
    d, seen = _draft(index, "If tracking shows the item was delivered to the buyer's address on the order, "
                     "the case will be closed in the seller's favor.", "Delivered, see Exhibit E1.")
    assert run_checks(d, inr_case, seen, settings).passed


def test_checks_catch_problems(index, inr_case, settings):
    d, seen = _draft(index, "The seller is always protected no matter what happens.",
                     "Delivered, see Exhibit E9. You will definitely win.")
    codes = {i.code for i in run_checks(d, inr_case, seen, settings).issues}
    assert {"quote_not_verbatim", "unknown_exhibit", "outcome_promise"} <= codes


def test_program_name_is_not_a_promise(index, inr_case, settings):
    d, seen = _draft(index, "If tracking shows the item was delivered to the buyer's address on the order, "
                     "the case will be closed in the seller's favor.",
                     "Under the Money Back Guarantee the seller may respond with tracking (Exhibit E1).")
    assert run_checks(d, inr_case, seen, settings).passed


def test_snap_quote_fixes_small_changes():
    chunk = "Intro. If tracking shows the item was delivered to the buyer's address, the case is closed. End."
    fixed = snap_quote("If tracking shows that the item was delivered to the buyers address, the case is closed.", chunk)
    assert fixed == "If tracking shows the item was delivered to the buyer's address, the case is closed."
    assert snap_quote("Something entirely different about refunds.", chunk) is None
