"""Eyes for local agents: an on-device vision model served on loopback while a UI test runs.

`agentic-llm eyes start` loads the roster's vision model (picked by RAM) into mlx-vlm's
OpenAI-compatible server on 127.0.0.1 with downloads disabled; `stop` ends it, `status` reports
it. Agents send screenshots and get short text back (did the step work, what changed, where to
click), so screenshots never go to the cloud model. Nothing starts at login or install.
"""
from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

from llm_common import NO_GPU_HINT, hub_cache, llm_home, memory_gb, memory_guard, memory_users, model_need_gb, no_gpu
from llm_roster import detect_ram_gb, local_snapshot, model_present, recommend

DEFAULT_PORT = 8091


def _record() -> Path:
    return llm_home() / "eyes.json"


def url(port: int | None = None) -> str:
    return f"http://127.0.0.1:{port or int(os.environ.get('AGENTIC_EYES_PORT', DEFAULT_PORT))}/v1"


def _loaded(port: int, model: str) -> bool | None:
    """True when the model is loaded, False while loading, None when nothing answers."""
    try:
        with urllib.request.urlopen(url(port) + "/models", timeout=3) as reply:
            listing = json.load(reply).get("data", [])
    except (OSError, ValueError):
        return None
    return any(m.get("id") == model and m.get("loaded") for m in listing)


def _text_server_model() -> str | None:
    """The model the text server on 8080 serves when it reads images too: then no second model is needed."""
    try:
        with urllib.request.urlopen("http://127.0.0.1:8080/v1/models", timeout=3) as reply:
            return next((m["id"] for m in json.load(reply).get("data", []) if m.get("vision") is True), None)
    except (OSError, ValueError):
        return None


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def _memory() -> dict:
    available, swap = memory_gb()
    return {"available_gb": available, "swap_gb": swap, "users": memory_users()}


def status() -> dict:
    path = _record()
    if not path.is_file():
        return {"running": False, "url": url(), "memory": _memory()}
    info = json.loads(path.read_text())
    running = _alive(info["pid"]) and bool(_loaded(info["port"], info["model"]))
    return {"running": running, "url": url(info["port"]), "model": info["model"], "pid": info["pid"],
            "log": str(llm_home() / "eyes.log"), "memory": _memory(),
            "note": "Stop it when the visual checks are done: it holds its weights in memory."}


def start(model: str | None = None, port: int | None = None, wait: float = 600) -> dict:
    current = status()
    if current["running"]:
        return {**current, "started": False, "note": "already running"}
    shared = None if model or port or "AGENTIC_EYES_PORT" in os.environ else _text_server_model()
    if shared:
        return {"running": True, "started": False, "url": "http://127.0.0.1:8080/v1", "model": shared,
                "note": "the text server already reads images; nothing to start or stop"}
    port = port or int(os.environ.get("AGENTIC_EYES_PORT", DEFAULT_PORT))
    if _loaded(port, model or "") is not None:
        raise RuntimeError(f"port {port} is already in use by another server; set AGENTIC_EYES_PORT")
    ram = detect_ram_gb()
    pick = recommend(ram, "vision")
    model = model or pick["recommended"]
    if not model:
        raise RuntimeError(pick.get("note", "no vision model for this Mac"))
    if not model_present(model, hub_cache()):
        raise RuntimeError(f"Model absent from Hub cache: {model}. Run agentic-llm models --id {model} --apply")
    warning = memory_guard(model_need_gb(local_snapshot(model, hub_cache())), "the vision model")
    home = llm_home()
    home.mkdir(parents=True, exist_ok=True)
    env = {**os.environ, "HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1", "HF_HUB_CACHE": str(hub_cache())}
    with open(home / "eyes.log", "ab") as log:
        proc = subprocess.Popen([sys.executable, "-m", "mlx_vlm.server", "--host", "127.0.0.1", "--port", str(port),
                                 "--model", model], stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                                env=env, start_new_session=True)
    _record().write_text(json.dumps({"pid": proc.pid, "port": port, "model": model}))
    deadline = time.monotonic() + wait
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            _record().unlink(missing_ok=True)
            log = (home / "eyes.log").read_text(errors="replace")[-4000:]
            raise RuntimeError(NO_GPU_HINT if no_gpu(log) else
                               f"vision server exited ({proc.returncode}); see {home / 'eyes.log'}")
        if _loaded(port, model):
            return {**status(), "started": True, **({"warning": warning} if warning else {})}
        time.sleep(2)
    stop()
    raise RuntimeError(f"vision model did not load within {wait:.0f} s; see {home / 'eyes.log'}")


def stop() -> dict:
    path = _record()
    if not path.is_file():
        return {"stopped": False, "note": "not running"}
    info = json.loads(path.read_text())
    if _alive(info["pid"]):
        os.killpg(info["pid"], signal.SIGTERM)  # its own session: only the server we started
        for _ in range(20):
            if not _alive(info["pid"]):
                break
            time.sleep(0.25)
    path.unlink(missing_ok=True)
    return {"stopped": True, "model": info["model"]}
