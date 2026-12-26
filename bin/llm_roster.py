"""RAM recommendations and download-free mlx-lm readiness checks."""

from __future__ import annotations  # macOS ships Python 3.9; keep this module importable there

import json
import os
import platform
import re
import shutil
import subprocess
import sys
from pathlib import Path

from llm_common import NO_GPU_HINT, hub_cache, llm_home, no_gpu


def load_roster(path: Path | None = None) -> dict:
    if path is None:
        runtime = Path(__file__).with_name("llm-roster.json")
        checkout = Path(__file__).resolve().parents[1] / "skills/local-agent-tools/references/llm-roster.json"
        path = runtime if runtime.is_file() else checkout
    return json.loads(Path(path).read_text())


def recommend(ram_gb: int, task: str, roster: dict | None = None) -> dict:
    """RAM band -> model. Text tasks: 4B <24 GB, 8B <48 GB, else 14B. The "agent" task (UI agents,
    ask-local) uses the roster's agent model when RAM allows (36 GB: 26 and 24 of 30 hard questions against
    15 for the 8B), otherwise the text pick."""
    if task not in {"compact", "extract", "classify", "rewrite", "agent", "vision", "video"}:
        raise ValueError(f"unsupported task: {task}")
    models = (roster or load_roster())["models"]
    if task in {"vision", "video"}:
        # Seeing models have no smaller fallback that is good enough: below their RAM they are not used.
        pick = next((m for m in models if m.get("role") == task), None)
        if pick and ram_gb >= pick["min_ram_gb"]:
            return {"recommended": pick["hf_id"], "optional_quality": None}
        return {"recommended": None, "optional_quality": None,
                "note": f"{task} needs {pick['min_ram_gb'] if pick else '?'} GB of memory; this Mac has {ram_gb} GB"}
    index = 0 if ram_gb < 24 else 1 if ram_gb < 48 else 2
    result = {"recommended": models[index]["hf_id"],
              "optional_quality": models[3]["hf_id"] if ram_gb >= 64 else None}
    if task == "agent":
        agent = next((m for m in models if m.get("role") == "agent"), None)
        if agent and ram_gb >= agent["min_ram_gb"]:
            result["recommended"] = agent["hf_id"]
        else:
            result["note"] = (f"below {agent['min_ram_gb'] if agent else '?'} GB: using the text model; "
                              "UI agents are tuned on the larger model and may need more steps")
    return result


def recommended_set(ram_gb: int, roster: dict | None = None) -> list:
    """Every model this Mac should have: the text pick, the agent model and the seeing models its RAM allows."""
    roster = roster or load_roster()
    if ram_gb < 16:
        return []
    picks = [recommend(ram_gb, task, roster)["recommended"] for task in ("compact", "agent", "vision", "video")]
    return [m for i, m in enumerate(picks) if m and m not in picks[:i]]


def splash_entry(roster: dict | None = None, ram_gb: int | None = None) -> dict:
    """The Splash build for this Mac's memory, with its settings per job: the largest one whose min_ram_gb
    fits, else the smallest one (its download warns that it was tested on more memory)."""
    builds = sorted((m for m in (roster or load_roster())["models"] if m.get("engine") == "splash"),
                    key=lambda m: m["min_ram_gb"])
    ram = detect_ram_gb() if ram_gb is None else ram_gb
    fitting = [m for m in builds if ram >= m["min_ram_gb"]]
    return fitting[-1] if fitting else builds[0]


def splash_command(entry: dict, cache: Path, splash: str, port: str) -> list:
    """The command that serves ENTRY as it was tested. Raises when a file is not downloaded."""
    def snapshot(repo):
        return Path(cache) / f"models--{repo['hf_id'].replace('/', '--')}" / "snapshots" / repo["revision"]
    files, draft = [snapshot(entry) / name for name in entry["files"]], snapshot(entry["draft"])
    eyes = snapshot(entry) / entry["mmproj"] if entry.get("mmproj") else None
    if eyes and not eyes.is_file():  # an install from before images: keep text working
        print(f"no {eyes.name}: serving text only; scripts/local-sidekick.sh setup adds images", file=sys.stderr)
        eyes = None
    missing = [str(p.name) for p in [*files, draft / "model.safetensors"] if not p.is_file()]
    if missing:
        raise FileNotFoundError(f"not downloaded: {', '.join(missing)}; run scripts/local-sidekick.sh setup")
    # A client that names no thinking setting (the MCP bridge) gets none: this model's own default thinks at length.
    return [splash, "serve", "--model", entry["served_id"], "--model-dir", str(files[0]), "--draft-model", str(draft),
            "--offline", *(["--mmproj", str(eyes)] if eyes else ["--language-only"]), "--no-webui",
            "--max-context", entry.get("max_context", "64K"),
            *(["--max-memory", entry["max_memory"]] if entry.get("max_memory") else []),
            "--default-reasoning-effort", "none", "--host", "127.0.0.1", "--port", port]


def model_present(hf_id: str, hub_cache: Path) -> bool:
    return local_snapshot(hf_id, hub_cache) is not None


def local_snapshot(hf_id: str, hub_cache: Path) -> Path | None:
    root = Path(hub_cache) / f"models--{hf_id.replace('/', '--')}" / "snapshots"
    if not root.is_dir():
        return None
    for snap in sorted(root.iterdir(), reverse=True):
        if not snap.is_dir() or not (snap / "config.json").is_file():
            continue
        if not any((snap / name).is_file() for name in ("tokenizer.json", "tokenizer.model", "vocab.json")):
            continue
        weights = list(snap.glob("*.safetensors"))
        if not weights or not all(path.is_file() for path in weights):
            continue
        numbered = [re.fullmatch(r"model-(\d+)-of-(\d+)\.safetensors", path.name) for path in weights]
        numbered = [match for match in numbered if match]
        if numbered and (len({int(m.group(1)) for m in numbered}) != int(numbered[0].group(2))
                         or len({m.group(2) for m in numbered}) != 1):
            continue
        index = snap / "model.safetensors.index.json"
        if index.exists():
            try:
                shards = set(json.loads(index.read_text())["weight_map"].values())
            except (OSError, ValueError, KeyError, TypeError):
                continue
            if not all((snap / name).is_file() for name in shards):
                continue
        return snap.resolve()
    return None


def detect_ram_gb() -> int:
    try:
        out = subprocess.run(["sysctl", "-n", "hw.memsize"], capture_output=True, text=True, timeout=5)
        if out.returncode == 0:
            return round(int(out.stdout.strip()) / 1024 ** 3)
    except (OSError, ValueError, subprocess.TimeoutExpired):
        pass
    # Sandboxed agents cannot run sysctl; sysconf needs no subprocess or permission.
    try:
        return round(os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / 1024 ** 3)
    except (OSError, ValueError, AttributeError):
        return 0


def doctor() -> dict:
    roster = load_roster()
    cache = hub_cache()
    ram = detect_ram_gb()
    venv_python = llm_home() / ".venv/bin/python"
    if not venv_python.is_file():
        venv_state = "missing"
    else:
        try:
            result = subprocess.run([str(venv_python), "-c", "import mlx_lm"], capture_output=True,
                                    text=True, timeout=10)
            venv_state = ("ok" if result.returncode == 0 else
                          "no_gpu_sandboxed" if no_gpu(result.stderr) else "import_error")
        except (OSError, subprocess.TimeoutExpired):
            venv_state = "import_error"
    unmanaged = shutil.which("mlx_lm")
    if unmanaged is None:
        unmanaged_state = "absent"
    else:
        try:
            result = subprocess.run([unmanaged, "--help"], capture_output=True, text=True, timeout=5)
            unmanaged_state = "ok" if result.returncode == 0 and "Traceback" not in result.stderr else "broken"
        except (OSError, subprocess.TimeoutExpired):
            unmanaged_state = "broken"
    return {"apple_silicon": sys.platform == "darwin" and platform.machine() == "arm64",
            "ram_gb": ram, "venv_python": str(venv_python) if venv_python.is_file() else None,
            "mlx_lm_venv": venv_state, "unmanaged_mlx_lm": unmanaged_state,
            **({"hint": NO_GPU_HINT} if venv_state == "no_gpu_sandboxed" else {}),
            "hub_cache": str(cache), "recommended": recommend(ram, "compact", roster),
            "models_present": {m["hf_id"]: model_present(m["hf_id"], cache) for m in roster["models"]},
            "note": "Model presence is not quality or runtime readiness; no model started or downloaded."}
