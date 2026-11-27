"""Shared local LLM paths and conservative secret redaction."""

from __future__ import annotations  # install.sh imports this through llm_roster with macOS Python 3.9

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


def memory_gb() -> tuple[float, float]:
    """(available, swap used) in GB. Available = free + inactive + speculative + purgeable pages,
    which macOS hands out without swapping. (0, 0) when vm_stat is unreadable (sandbox)."""
    import subprocess
    try:
        vm = subprocess.run(["vm_stat"], capture_output=True, text=True, timeout=5).stdout
        page = int(re.search(r"page size of (\d+)", vm).group(1))
        pages = sum(int(re.search(rf"Pages {k}:\s+(\d+)", vm).group(1))
                    for k in ("free", "inactive", "speculative", "purgeable"))
        swap = subprocess.run(["sysctl", "-n", "vm.swapusage"], capture_output=True, text=True, timeout=5).stdout
        used = re.search(r"used = ([\d.]+)M", swap)
        return round(pages * page / 1024 ** 3, 1), round(float(used.group(1)) / 1024 if used else 0, 1)
    except (OSError, ValueError, AttributeError, subprocess.SubprocessError):
        return 0.0, 0.0


def memory_users() -> str:
    """The big memory users an agent can act on: resident models and Android emulators.

    Sizes come from `top` (footprint including compressed/swapped pages); MLX weights do not show in RSS."""
    import subprocess
    try:
        ps = subprocess.run(["ps", "-axo", "pid=,command="], capture_output=True, text=True, timeout=5).stdout
        top = subprocess.run(["top", "-l", "1", "-stats", "pid,mem,cmprs"], capture_output=True, text=True,
                             timeout=10).stdout
    except (OSError, subprocess.SubprocessError):
        return ""
    unit = {"K": 1 / 1024 ** 2, "M": 1 / 1024, "G": 1.0, "B": 1 / 1024 ** 3}

    def gb(text):
        m = re.match(r"([\d.]+)([KMGB])", text)
        return float(m.group(1)) * unit[m.group(2)] if m else 0.0
    sizes = {}
    for line in top.splitlines():
        cols = line.split()
        if len(cols) >= 3 and cols[0].isdigit():
            sizes[cols[0]] = (gb(cols[1]), gb(cols[2]))
    found = []
    for line in ps.splitlines():
        pid, _, cmd = line.strip().partition(" ")
        name = ("Android emulator" if "qemu-system" in cmd else "resident text model (optiq serve)" if "optiq" in cmd
                else "eyes/vision server" if "mlx_vlm.server" in cmd else "")
        mem, cmprs = sizes.get(pid, (0.0, 0.0))
        if name and mem >= 1:
            found.append((mem, name + (f" {mem:.0f} GB, {cmprs:.0f} GB of it compressed or swapped" if cmprs >= 1
                                       else f" {mem:.0f} GB")))
    return ", ".join(text for _, text in sorted(found, reverse=True))


def model_need_gb(snapshot: Path | None) -> float:
    """Memory a model needs once loaded: its weight files plus ~15% and 2 GB for activations."""
    if snapshot is None:
        return 0.0
    size = sum(f.stat().st_size for f in Path(snapshot).iterdir() if f.suffix == ".safetensors")
    return round(size / 1024 ** 3 * 1.15 + 2, 1)


def memory_guard(need_gb: float, what: str) -> str | None:
    """Refuse to load a model that would push this Mac into swap; return a warning when it is tight.

    UI test runs share the Mac with emulators and the resident text model, and a swapping Mac makes
    every emulator and agent time out. AGENTIC_MEMORY_FORCE=1 skips the refusal."""
    available, swap = memory_gb()
    if not need_gb or not available:
        return None
    users = memory_users()
    detail = (f"{what} needs about {need_gb:.0f} GB; {available:.0f} GB is available"
              + (f" and {swap:.0f} GB is already in swap" if swap >= 1 else "")
              + (f" (in use: {users})" if users else ""))
    if need_gb > available and os.environ.get("AGENTIC_MEMORY_FORCE") != "1":
        raise RuntimeError(detail + ". Loading it would swap and slow every emulator and agent. Free memory "
                           "(close idle emulators, `agentic-llm eyes stop`), or set AGENTIC_MEMORY_FORCE=1.")
    return detail + ": tight, stop it when done." if need_gb > available * 0.8 else None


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
