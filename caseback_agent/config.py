"""Settings, read from environment variables (see .env.example)."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _load_dotenv(path: Path) -> None:
    """Tiny .env reader so the demo needs no extra package."""
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip())


_load_dotenv(ROOT / ".env")


def _bool_or_none(raw: str | None) -> bool | None:
    if raw is None or raw.strip() == "":
        return None
    return raw.strip().lower() in {"1", "true", "yes", "on"}


@dataclass
class Settings:
    llm_provider: str = field(default_factory=lambda: os.getenv("LLM_PROVIDER", "ollama"))
    ollama_host: str = field(default_factory=lambda: os.getenv("OLLAMA_HOST", "http://localhost:11434"))
    ollama_model: str = field(default_factory=lambda: os.getenv("OLLAMA_MODEL", "qwen3.5:9b"))
    ollama_think: bool | None = field(default_factory=lambda: _bool_or_none(os.getenv("OLLAMA_THINK")))
    ollama_timeout_s: float = field(default_factory=lambda: float(os.getenv("OLLAMA_TIMEOUT_S", "300")))
    anthropic_model: str = field(default_factory=lambda: os.getenv("ANTHROPIC_MODEL", "claude-opus-5-5"))
    replay_file: Path = field(default_factory=lambda: ROOT / os.getenv("REPLAY_FILE", "eval/baselines/claude-opus-5-5.json"))
    embed_model: str = field(default_factory=lambda: os.getenv("EMBED_MODEL", "BAAI/bge-small-en-v1.5"))
    policy_dir: Path = field(default_factory=lambda: ROOT / os.getenv("POLICY_DIR", "data/policies"))
    demo_policy_dir: Path = field(default_factory=lambda: ROOT / "data/demo_policies")
    index_dir: Path = field(default_factory=lambda: ROOT / os.getenv("INDEX_DIR", "data/index"))
    chunk_chars: int = field(default_factory=lambda: int(os.getenv("CHUNK_CHARS", "900")))
    chunk_overlap: int = field(default_factory=lambda: int(os.getenv("CHUNK_OVERLAP", "150")))
    top_k: int = field(default_factory=lambda: int(os.getenv("TOP_K", "5")))
    max_agent_steps: int = field(default_factory=lambda: int(os.getenv("MAX_AGENT_STEPS", "8")))
    # Demo limit for the response box; not taken from any marketplace rule.
    max_rebuttal_chars: int = field(default_factory=lambda: int(os.getenv("MAX_REBUTTAL_CHARS", "2000")))
    min_quote_chars: int = field(default_factory=lambda: int(os.getenv("MIN_QUOTE_CHARS", "20")))


def get_settings() -> Settings:
    return Settings()
