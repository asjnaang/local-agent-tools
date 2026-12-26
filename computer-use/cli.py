#!/usr/bin/env python3
"""Local computer-use CLI: Cua Driver doctor, connect, and call. No second MCP."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TRIALS = ROOT / "computer-use" / "trials"
CUA = Path.home() / ".local/bin/cua-driver"
GROK_TOML = Path.home() / ".grok" / "config.toml"
CLIENTS = ("claude", "codex", "grok")
CUA_BLOCK = """
# BEGIN cua-driver
[mcp_servers.cua-driver]
command = "{command}"
args = [
    "mcp"
]
enabled = true
startup_timeout_sec = 45
tool_timeout_sec = 180
# END cua-driver
"""


def cua_bin() -> str | None:
    found = shutil.which("cua-driver")
    if found:
        return found
    if CUA.is_file() and os.access(CUA, os.X_OK):
        return str(CUA)
    return None


def run_cua(args: list[str], check: bool = False) -> subprocess.CompletedProcess[str]:
    binary = cua_bin()
    if not binary:
        raise SystemExit(json.dumps({"error": "cua-driver missing from PATH"}))
    return subprocess.run([binary, *args], text=True, capture_output=True, check=check)


def doctor() -> dict:
    binary = cua_bin()
    payload: dict = {
        "schema": "computer-use-doctor/v1",
        "cua_driver": binary,
        "present": binary is not None,
        "trials": str(TRIALS),
        "skill": str(ROOT / "skills/computer-use/SKILL.md"),
        "recipe": str(ROOT / "skills/local-agent-tools/references/computer-use.md"),
        "second_mcp": False,
    }
    if not binary:
        payload["status"] = "missing"
        return payload
    version = run_cua(["--version"])
    status = run_cua(["status"])
    payload["version_exit"] = version.returncode
    payload["version"] = (version.stdout or version.stderr).strip()
    payload["status_text"] = status.stdout.strip()
    payload["daemon_running"] = "daemon is running" in status.stdout.lower()
    return payload


def parse_json_payload(text: str) -> dict:
    text = (text or "").strip()
    if not text:
        return {}
    try:
        value = json.loads(text)
        return value if isinstance(value, dict) else {}
    except json.JSONDecodeError:
        start = text.find("{")
        end = text.rfind("}")
        if start < 0 or end <= start:
            return {}
        try:
            value = json.loads(text[start : end + 1])
            return value if isinstance(value, dict) else {}
        except json.JSONDecodeError:
            return {}


def screen_is_locked(payload: dict) -> bool:
    reason = str(payload.get("degraded_reason") or "")
    status = str(
        ((payload.get("background_input") or {}).get("exact_window") or {}).get("status") or ""
    )
    return "screen_locked" in reason or status == "screen_locked"


def wait_unlock(timeout: float, pid: int | None, window_id: int | None, interval: float) -> dict:
    TRIALS.mkdir(parents=True, exist_ok=True)
    result: dict = {
        "schema": "computer-use-wait-unlock/v1",
        "unlocked": False,
        "pid": pid,
        "window_id": window_id,
        "timeout": timeout,
    }
    if timeout <= 0:
        result["reason"] = "timeout"
        return result
    deadline = time.monotonic() + timeout
    last: dict = {}
    while time.monotonic() < deadline:
        target_pid, target_wid = pid, window_id
        if target_pid is None or target_wid is None:
            listed = run_cua(["call", "list_windows", json.dumps({"app": "Code"})])
            windows = parse_json_payload(listed.stdout).get("windows") or []
            if not windows:
                listed = run_cua(["call", "list_windows", "{}"])
                windows = parse_json_payload(listed.stdout).get("windows") or []
            if windows:
                target_pid = int(windows[0]["pid"])
                target_wid = int(windows[0]["window_id"])
                result["pid"] = target_pid
                result["window_id"] = target_wid
        if target_pid is None or target_wid is None:
            last = {"error": "no_windows"}
            time.sleep(max(0.2, interval))
            continue
        proc = run_cua(
            [
                "call",
                "get_window_state",
                json.dumps(
                    {
                        "pid": target_pid,
                        "window_id": target_wid,
                        "include_screenshot": False,
                        "max_elements": 5,
                        "timeout_ms": 2000,
                    }
                ),
            ]
        )
        payload = parse_json_payload(proc.stdout) or parse_json_payload(proc.stderr)
        last = {
            "exit": proc.returncode,
            "degraded": payload.get("degraded"),
            "degraded_reason": payload.get("degraded_reason"),
            "window_title": payload.get("window_title"),
        }
        if proc.returncode == 0 and payload and not screen_is_locked(payload):
            result["unlocked"] = True
            result["last"] = last
            return result
        time.sleep(max(0.2, interval))
    result["reason"] = "timeout"
    result["last"] = last
    return result


def grok_connected(text: str) -> bool:
    return "[mcp_servers.cua-driver]" in text and "cua-driver" in text


def installed_clients() -> list[str]:
    """Agents with a home folder on this machine, the ones `connect` can set up."""
    return [name for name in CLIENTS if (Path.home() / f".{name}").is_dir()]


def connect(apply: bool, clients: list[str]) -> dict:
    binary = cua_bin() or str(CUA)
    result: dict = {
        "schema": "computer-use-connect/v1",
        "apply": apply,
        "clients": clients,
        "command": binary,
        "grok_toml": str(GROK_TOML),
        "second_mcp": False,
    }
    if GROK_TOML.is_file():
        existing = GROK_TOML.read_text()
        result["grok_already_connected"] = grok_connected(existing)
    else:
        existing = ""
        result["grok_already_connected"] = False
    block = CUA_BLOCK.format(command=binary).lstrip("\n")
    if apply and "grok" in clients:
        GROK_TOML.parent.mkdir(parents=True, exist_ok=True)
        if result["grok_already_connected"]:
            result["grok_wrote"] = False
        else:
            prefix = existing if existing.endswith("\n") or not existing else existing + "\n"
            GROK_TOML.write_text(prefix + "\n" + block)
            result["grok_wrote"] = True
    planned = []
    if "claude" in clients:
        planned.append([binary, "connect", "--client", "claude"])
    if "codex" in clients:
        planned.append([binary, "connect", "--client", "codex"])
    result["external_connect"] = planned
    if apply:
        ran = []
        for cmd in planned:
            proc = subprocess.run(cmd, text=True, capture_output=True)
            ran.append({"cmd": cmd, "exit": proc.returncode, "stdout": proc.stdout[-500:], "stderr": proc.stderr[-500:]})
        result["external_results"] = ran
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("doctor")
    sub.add_parser("status")
    sub.add_parser("trial-dir")
    conn = sub.add_parser("connect")
    conn.add_argument("--apply", action="store_true")
    conn.add_argument("--client", action="append", dest="clients", choices=CLIENTS,
                      help="agent to connect, repeatable; the plan defaults to every agent found, --apply needs it named")
    call = sub.add_parser("call")
    call.add_argument("tool")
    call.add_argument("payload", nargs="?", default="{}")
    wait = sub.add_parser("wait-unlock", help="Poll Cua until AX is not screen_locked")
    wait.add_argument("--timeout", type=float, default=120)
    wait.add_argument("--pid", type=int)
    wait.add_argument("--window-id", dest="window_id", type=int)
    wait.add_argument("--interval", type=float, default=2)
    args = parser.parse_args()
    if args.command == "doctor":
        payload = doctor()
        print(json.dumps(payload, indent=2))
        return 0 if payload["present"] else 1
    if args.command == "status":
        proc = run_cua(["status"])
        sys.stdout.write(proc.stdout)
        sys.stderr.write(proc.stderr)
        return proc.returncode
    if args.command == "trial-dir":
        TRIALS.mkdir(parents=True, exist_ok=True)
        print(json.dumps({"trials": str(TRIALS)}))
        return 0
    if args.command == "connect":
        found = installed_clients()
        if args.apply and not args.clients:
            conn.error(f"--apply needs --client NAME (found here: {', '.join(found) or 'none'})")
        clients = args.clients or found
        print(json.dumps(connect(args.apply, clients), indent=2))
        return 0
    if args.command == "wait-unlock":
        payload = wait_unlock(args.timeout, args.pid, args.window_id, args.interval)
        print(json.dumps(payload, indent=2))
        return 0 if payload["unlocked"] else 2
    proc = run_cua(["call", args.tool, args.payload])
    sys.stdout.write(proc.stdout)
    sys.stderr.write(proc.stderr)
    return proc.returncode


if __name__ == "__main__":
    raise SystemExit(main())
