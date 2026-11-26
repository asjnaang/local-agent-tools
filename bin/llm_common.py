"""Shared local LLM paths and conservative secret redaction."""

import os
import re
from pathlib import Path


def llm_home() -> Path:
    return Path(os.environ.get("AGENTIC_LLM_HOME", "~/.local/share/agentic-llm")).expanduser()


NO_GPU_HINT = ('MLX cannot see the GPU: this shell is sandboxed (Codex and Claude Code sandboxes block Metal and loopback). Re-run this command outside the sandbox (approve the escalation prompt), not a reinstall.')


def no_gpu(text: str) -> bool:
    """True when an MLX failure is the sandbox hiding the Metal GPU, not a broken install."""
    return "No Metal device available" in text or "MTLCompilerService" in text


def hub_cache() -> Path:
    cache = os.environ.get("HF_HUB_CACHE") or os.environ.get("HUGGINGFACE_HUB_CACHE")
    if cache is None:
        home = os.environ.get("HF_HOME")
        if home is None:
            xdg = os.environ.get("XDG_CACHE_HOME") or "~/.cache"
            home = str(Path(xdg).expanduser() / "huggingface")
        cache = str(Path(home) / "hub")
    return Path(os.path.expandvars(cache)).expanduser()


_SECRETS = [
    re.compile(r"-----BEGIN [^-\n]+-----[\s\S]*?-----END [^-\n]+-----"),
    re.compile(r"-----BEGIN[^\n]*"),
    re.compile(r"(?i)\b(?:api_key|password)\s*=\s*[^\s,;]+"),
    re.compile(r"\bsk-[A-Za-z0-9]{20,}\b"),
    re.compile(r"\bghp_[A-Za-z0-9]+\b"),
    re.compile(r"\bxox[a-zA-Z0-9-]+\b"),
]


def redact(text: str) -> tuple[str, bool]:
    changed = False
    for pattern in _SECRETS:
        text, count = pattern.subn("***", text)
        changed |= bool(count)
    return text, changed
