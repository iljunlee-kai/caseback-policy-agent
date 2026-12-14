"""Load hand-saved policy pages, split them into chunks, build the indexes.

Each policy page is a Markdown file with a small header, for example:

    ---
    title: Item not received - seller help
    marketplace: ebay
    policy_type: inr
    source_url: https://www.ebay.com/help/...
    checked_on: 2026-12-15
    ---
    (page text pasted here)

Pages are saved by hand on purpose: the marketplaces' terms do not allow
automated collection, and the page text stays out of the public repo.
"""
from __future__ import annotations

import hashlib
import json
import re
import sys
from pathlib import Path

import yaml

from .config import Settings, get_settings
from .schemas import Chunk

REQUIRED = ("title", "marketplace", "policy_type", "source_url", "checked_on")
_FRONT = re.compile(r"^---\s*\n(.*?)\n---\s*\n(.*)$", re.S)


def parse_page(path: Path) -> tuple[dict, str]:
    raw = path.read_text(encoding="utf-8")
    m = _FRONT.match(raw)
    if not m:
        raise ValueError(f"{path.name}: missing the --- header block")
    meta = yaml.safe_load(m.group(1)) or {}
    missing = [k for k in REQUIRED if not meta.get(k)]
    if missing:
        raise ValueError(f"{path.name}: header is missing {', '.join(missing)}")
    meta = {k: str(v) for k, v in meta.items()}
    return meta, m.group(2).strip()


def _paragraphs(text: str) -> list[str]:
    text = text.replace("\r\n", "\n")
    parts = [re.sub(r"[ \t]+", " ", p).strip() for p in re.split(r"\n\s*\n", text)]
    return [p for p in parts if p]


def chunk_text(text: str, size: int, overlap: int) -> list[str]:
    """Pack paragraphs into chunks of about `size` characters.

    A heading line stays with the paragraph after it. Paragraphs longer than
    `size` are cut on sentence ends, with `overlap` characters carried over.
    """
    pieces: list[str] = []
    for para in _paragraphs(text):
        if len(para) <= size:
            pieces.append(para)
            continue
        sentences = re.split(r"(?<=[.!?])\s+", para)
        buf = ""
        for s in sentences:
            if buf and len(buf) + 1 + len(s) > size:
                pieces.append(buf)
                buf = buf[-overlap:].lstrip() if overlap else ""
                buf = f"{buf} {s}".strip()
            else:
                buf = f"{buf} {s}".strip()
        if buf:
            pieces.append(buf)

    chunks: list[str] = []
    buf = ""
    for p in pieces:
        if buf and len(buf) + 2 + len(p) > size and not _ends_with_heading(buf):
            chunks.append(buf)
            buf = p
        else:
            buf = f"{buf}\n\n{p}".strip()
    if buf:
        chunks.append(buf)
    return chunks


def _is_heading(p: str) -> bool:
    return p.startswith("#") or (len(p) < 80 and not p.rstrip().endswith((".", ":", ")")))


def _ends_with_heading(buf: str) -> bool:
    return _is_heading(buf.split("\n\n")[-1])


def load_chunks(policy_dir: Path, settings: Settings) -> list[Chunk]:
    chunks: list[Chunk] = []
    for path in sorted(policy_dir.glob("*.md")):
        if path.name.lower() == "readme.md":
            continue
        meta, body = parse_page(path)
        doc_id = path.stem
        for i, text in enumerate(chunk_text(body, settings.chunk_chars, settings.chunk_overlap)):
            chunks.append(
                Chunk(
                    chunk_id=f"{doc_id}#{i:03d}",
                    doc_id=doc_id,
                    title=meta["title"],
                    marketplace=meta["marketplace"].lower(),
                    policy_type=meta["policy_type"].lower(),
                    source_url=meta["source_url"],
                    checked_on=meta["checked_on"],
                    text=text,
                )
            )
    return chunks


def _fingerprint(chunks: list[Chunk]) -> str:
    h = hashlib.sha256()
    for c in chunks:
        h.update(c.chunk_id.encode())
        h.update(c.text.encode())
    return h.hexdigest()[:16]


def build_index(settings: Settings | None = None, policy_dirs: list[Path] | None = None,
                dense: bool = True) -> dict:
    """Write chunks.jsonl and, when the libraries are installed, a Chroma index.

    By default it indexes the hand-saved pages (data/policies) and the made-up
    demo pages (data/demo_policies); the marketplace filter keeps them apart."""
    settings = settings or get_settings()
    policy_dirs = policy_dirs or [settings.policy_dir, settings.demo_policy_dir]
    chunks = [c for d in policy_dirs if d.exists() for c in load_chunks(d, settings)]
    if not chunks:
        raise SystemExit(f"No policy pages found in {policy_dirs}. See data/policies/README.md.")
    settings.index_dir.mkdir(parents=True, exist_ok=True)
    with (settings.index_dir / "chunks.jsonl").open("w", encoding="utf-8") as f:
        for c in chunks:
            f.write(c.model_dump_json() + "\n")

    info = {"chunks": len(chunks), "docs": len({c.doc_id for c in chunks}),
            "fingerprint": _fingerprint(chunks), "dense": False,
            "policy_dirs": [str(d) for d in policy_dirs],
            "marketplaces": sorted({c.marketplace for c in chunks})}
    if dense:
        from .retrieve import DenseIndex  # local import: heavy libraries are optional

        try:
            DenseIndex(settings).rebuild(chunks)
            info["dense"] = True
        except Exception as exc:  # library missing, or the model could not be downloaded
            info["dense_skipped"] = f"{type(exc).__name__}: {str(exc)[:200]}. Search runs on BM25 only."
    (settings.index_dir / "index_info.json").write_text(json.dumps(info, indent=2), encoding="utf-8")
    return info


def main(argv: list[str] | None = None) -> None:
    import argparse

    ap = argparse.ArgumentParser(description="Index saved policy pages")
    ap.add_argument("--policy-dir", type=Path, action="append", help="repeatable; default: data/policies + data/demo_policies")
    ap.add_argument("--no-dense", action="store_true", help="skip embeddings, BM25 only")
    args = ap.parse_args(argv)
    info = build_index(policy_dirs=args.policy_dir, dense=not args.no_dense)
    json.dump(info, sys.stdout, indent=2)
    print()


if __name__ == "__main__":
    main()
