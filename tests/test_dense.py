import hashlib

import pytest

from caseback_agent.ingest import load_chunks
from caseback_agent.retrieve import DenseIndex, PolicyIndex, tokenize

pytest.importorskip("chromadb")


def bag_of_words(texts):
    """Stand-in embedder: hashed word counts, normalised. Real runs use bge-small."""
    out = []
    for t in texts:
        v = [0.0] * 64
        for w in tokenize(t):
            v[int(hashlib.md5(w.encode()).hexdigest(), 16) % 64] += 1
        n = sum(x * x for x in v) ** 0.5 or 1
        out.append([x / n for x in v])
    return out


def test_hybrid_search_with_chroma(settings):
    from caseback_agent.config import ROOT

    chunks = load_chunks(ROOT / "data/demo_policies", settings)
    dense = DenseIndex(settings, embedder=bag_of_words)
    dense.rebuild(chunks)
    idx = PolicyIndex(chunks, settings, dense)
    hits = idx.search("photos show the item matched the listing", marketplace="demo", policy_type="snad")
    assert hits[0].chunk.doc_id == "demo-snad"
    assert "dense" in hits[0].via and "bm25" in hits[0].via
    assert all(h.chunk.policy_type in {"snad", "general"} for h in hits)
