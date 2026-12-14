"""Hybrid policy search: BM25 + local embeddings (Chroma), merged with
reciprocal rank fusion. Filters by marketplace and policy type first."""
from __future__ import annotations

import json
import re
from functools import lru_cache

from rank_bm25 import BM25Okapi

from .config import Settings, get_settings
from .schemas import Chunk, Hit

_TOKEN = re.compile(r"[a-z0-9]+")
_STOP = set("""a an and are as at be by for from has have if in into is it its of on or
that the their them then there these this to was were will with you your we our
can may must not do does""".split())


def tokenize(text: str) -> list[str]:
    return [t for t in _TOKEN.findall(text.lower()) if t not in _STOP]


class DenseIndex:
    """Chroma collection with sentence-transformers embeddings (all local)."""

    COLLECTION = "policy_chunks"

    def __init__(self, settings: Settings, embedder=None):
        """embedder: optional callable(list[str]) -> list[list[float]], for tests."""
        import chromadb  # ImportError tells the caller dense search is off

        self.settings = settings
        if embedder is None:
            from sentence_transformers import SentenceTransformer

            model = SentenceTransformer(settings.embed_model)  # downloads once, then cached
            embedder = lambda texts: model.encode(texts, normalize_embeddings=True).tolist()  # noqa: E731
        self._embedder = embedder
        self._client = chromadb.PersistentClient(path=str(settings.index_dir / "chroma"))

    def _embed(self, texts: list[str], query: bool = False) -> list[list[float]]:
        if query and "bge" in self.settings.embed_model.lower():
            texts = ["Represent this sentence for searching relevant passages: " + t for t in texts]
        return self._embedder(texts)

    def rebuild(self, chunks: list[Chunk]) -> None:
        try:
            self._client.delete_collection(self.COLLECTION)
        except Exception:  # collection did not exist yet
            pass
        col = self._client.create_collection(self.COLLECTION, metadata={"hnsw:space": "cosine"})
        col.add(
            ids=[c.chunk_id for c in chunks],
            embeddings=self._embed([f"{c.title}\n{c.text}" for c in chunks]),
            metadatas=[{"marketplace": c.marketplace, "policy_type": c.policy_type} for c in chunks],
            documents=[c.text for c in chunks],
        )

    def search(self, query: str, k: int, where: dict | None) -> list[str]:
        col = self._client.get_collection(self.COLLECTION)
        res = col.query(query_embeddings=self._embed([query], query=True), n_results=k, where=where)
        return res["ids"][0] if res["ids"] else []


class PolicyIndex:
    def __init__(self, chunks: list[Chunk], settings: Settings | None = None, dense: DenseIndex | None = None):
        self.settings = settings or get_settings()
        self.chunks = chunks
        self.by_id = {c.chunk_id: c for c in chunks}
        self._bm25 = BM25Okapi([tokenize(f"{c.title} {c.text}") for c in chunks]) if chunks else None
        self.dense = dense

    @classmethod
    def load(cls, settings: Settings | None = None, use_dense: bool = True) -> "PolicyIndex":
        settings = settings or get_settings()
        path = settings.index_dir / "chunks.jsonl"
        if not path.exists():
            raise FileNotFoundError(f"{path} not found. Run: python -m caseback_agent.ingest")
        chunks = [Chunk.model_validate_json(line) for line in path.read_text(encoding="utf-8").splitlines() if line]
        dense = None
        info_path = settings.index_dir / "index_info.json"
        if use_dense and info_path.exists() and json.loads(info_path.read_text()).get("dense"):
            try:
                dense = DenseIndex(settings)
            except Exception as exc:  # library missing or model not downloadable
                print(f"[retrieve] dense search off ({type(exc).__name__}); using BM25 only")
                dense = None
        return cls(chunks, settings, dense)

    def _allowed(self, c: Chunk, marketplace: str | None, policy_type: str | None) -> bool:
        if marketplace and c.marketplace != marketplace:
            return False
        if policy_type and c.policy_type not in (policy_type, "general"):
            return False
        return True

    def _bm25_ranked(self, query: str, marketplace, policy_type) -> list[str]:
        if not self._bm25:
            return []
        scores = self._bm25.get_scores(tokenize(query))
        order = sorted(range(len(self.chunks)), key=lambda i: scores[i], reverse=True)
        return [self.chunks[i].chunk_id for i in order
                if scores[i] > 0 and self._allowed(self.chunks[i], marketplace, policy_type)]

    def search(self, query: str, marketplace: str | None = None, policy_type: str | None = None,
               k: int | None = None) -> list[Hit]:
        k = k or self.settings.top_k
        ranked: dict[str, list[str]] = {"bm25": self._bm25_ranked(query, marketplace, policy_type)[: k * 4]}
        if self.dense is not None:
            where = None
            conds = []
            if marketplace:
                conds.append({"marketplace": marketplace})
            if policy_type:
                conds.append({"policy_type": {"$in": [policy_type, "general"]}})
            if len(conds) == 1:
                where = conds[0]
            elif conds:
                where = {"$and": conds}
            ranked["dense"] = self.dense.search(query, k * 4, where)

        fused: dict[str, float] = {}
        via: dict[str, list[str]] = {}
        for name, ids in ranked.items():
            for rank, cid in enumerate(ids):
                fused[cid] = fused.get(cid, 0.0) + 1.0 / (60 + rank + 1)
                via.setdefault(cid, []).append(name)
        top = sorted(fused, key=fused.get, reverse=True)[:k]
        return [Hit(chunk=self.by_id[cid], score=round(fused[cid], 5), via=via[cid])
                for cid in top if cid in self.by_id]


@lru_cache(maxsize=1)
def default_index() -> PolicyIndex:
    return PolicyIndex.load()
