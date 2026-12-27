#!/usr/bin/env python3
"""Summarize local Claude Code, Codex, Grok and Gemini CLI session token usage without dependencies.

`summary` aggregates token totals per harness. `retro` reviews one session (default:
the latest) for avoidable cost and names the local tool that would have avoided it, and
for the large savings a local route measurably made (wins worth keeping). It accounts for the whole session first
(retro_ledger.py). `lessons` keeps each confirmed mistake once for every agent on this machine (retro_lessons.py).
`tools` estimates which commands and tools cost the most input: every tool output is re-sent on each later model request
until compaction, so it ranks outputs by size x remaining requests. Estimates use
chars/4 and about 1,500 tokens per image. Only counts, ids, command names, times and
working directories are printed, never message content.
`secrets` finds API keys and private keys in what sessions sent to the model, so you know what to rotate. It prints
where each one is (session, file, line, rule), never the key.
"""
import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import shlex
import statistics
import subprocess
import sys
import tempfile
from urllib.parse import unquote

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import retro_ledger  # noqa: E402
import retro_lessons  # noqa: E402

HARNESSES = ("claude", "codex", "grok", "gemini", "all")
METRICS = ("turns", "input", "cache_read", "cache_write", "output")


def records(path):
    """Yield JSON objects from a JSONL file, skipping malformed lines."""
    try:
        with path.open(encoding="utf-8", errors="replace") as stream:
            for line in stream:
                try:
                    item = json.loads(line)
                except ValueError:
                    continue
                if isinstance(item, dict):
                    yield item
    except OSError:
        return


def claude_sessions(directory):
    sessions = {}
    for path in sorted(directory.rglob("*.jsonl")):
        for item in records(path):
            message = item.get("message")
            if item.get("type") != "assistant" or not isinstance(message, dict):
                continue
            usage = message.get("usage")
            if not isinstance(usage, dict):
                continue
            key = item.get("sessionId") or path.stem
            session = sessions.setdefault(key, {
                "harness": "claude", "id": key, "start": item.get("timestamp", ""),
                "cwd": item.get("cwd", ""), "models": set(), "messages": {}})
            stamp = item.get("timestamp") or ""
            if stamp and (not session["start"] or stamp < session["start"]):
                session["start"] = stamp
            if message.get("model"):
                session["models"].add(message["model"])
            # Streaming writes several lines per message; keep the last usage per id.
            messages = session["messages"]
            messages[message.get("id") or len(messages)] = usage
    for session in sessions.values():
        usages = session.pop("messages").values()
        session.update(turns=len(usages),
                       input=sum(u.get("input_tokens") or 0 for u in usages),
                       cache_read=sum(u.get("cache_read_input_tokens") or 0 for u in usages),
                       cache_write=sum(u.get("cache_creation_input_tokens") or 0 for u in usages),
                       output=sum(u.get("output_tokens") or 0 for u in usages))
        yield session


def codex_sessions(directory):
    for path in sorted(directory.rglob("*.jsonl")):
        session = {"harness": "codex", "id": path.stem, "start": "", "cwd": "",
                   "models": set(), "turns": 0}
        total = None
        for item in records(path):
            payload = item.get("payload")
            if not isinstance(payload, dict):
                continue
            if item.get("type") == "session_meta":
                session["id"] = payload.get("id") or session["id"]
                session["start"] = payload.get("timestamp") or item.get("timestamp", "")
                session["cwd"] = payload.get("cwd", "")
            elif item.get("type") == "turn_context":
                session["turns"] += 1
                if payload.get("model"):
                    effort = payload.get("effort")
                    session["models"].add(payload["model"] + (f"/{effort}" if effort else ""))
            elif payload.get("type") == "token_count":
                info = payload.get("info")
                if isinstance(info, dict) and isinstance(info.get("total_token_usage"), dict):
                    total = info["total_token_usage"]
        if total is None:
            continue
        cached = total.get("cached_input_tokens") or 0
        session.update(input=max((total.get("input_tokens") or 0) - cached, 0),
                       cache_read=cached,
                       cache_write=total.get("cache_write_input_tokens") or 0,
                       output=total.get("output_tokens") or 0)
        yield session


def grok_sessions(directory):
    for usage_path in sorted(directory.glob("*/*/usage.json")):
        try:
            totals = json.loads(usage_path.read_text())["session"]
        except (OSError, ValueError, KeyError, TypeError):
            continue
        meta = {}
        try:
            meta = json.loads((usage_path.parent / "summary.json").read_text())
        except (OSError, ValueError):
            pass
        cached = totals.get("cachedReadTokens") or 0
        yield {"harness": "grok", "id": usage_path.parent.name, "start": meta.get("created_at") or "",
               "cwd": unquote(usage_path.parent.parent.name), "models": set(filter(None, [
                   totals.get("primaryModelId")])), "turns": totals.get("modelCalls") or 0,
               "input": max((totals.get("inputTokens") or 0) - cached, 0), "cache_read": cached,
               "cache_write": totals.get("cacheCreationTokens") or 0,
               "output": totals.get("outputTokens") or 0}


# ---- per-tool attribution -------------------------------------------------------------

IMAGE_TOKENS = 1500
SHELL_TOOLS = {"exec", "exec_command", "shell", "local_shell", "bash", "Bash", "run_terminal_cmd",
               "run_command", "terminal", "run_shell_command"}
SHELL_PREFIX = re.compile(r"^\s*(?:(?:cd|export|source|set)\b[^;&|\n]*(?:&&|;|\n)\s*|[A-Z_][A-Z0-9_]*=\S*\s+)*")
LOCAL_TOOLS = re.compile(r"(?:^|[\s;&|(\'\"/])(agentic-(?:run|code|media|llm|ask|tools|changelog|usage)|agent-browser|"
                         r"cua-driver)(?=\s|$)")


def output_tokens(value):
    text = value if isinstance(value, str) else json.dumps(value)
    images = text.count("data:image") + text.count('"type": "image"') + text.count('"type":"image"')
    text = re.sub(r"data:image[^\"\']+", "", text)
    # Claude image blocks carry raw base64 in "data" (no data: prefix); an image costs ~IMAGE_TOKENS, not chars/4.
    text = re.sub(r'"data":\s*"[A-Za-z0-9+/=]{200,}"', '""', text)
    return len(text) // 4 + images * IMAGE_TOKENS


def describe(tool, arguments):
    """Return (kind, command): the tool name, or for shell tools the command actually run."""
    text = arguments if isinstance(arguments, str) else json.dumps(arguments or {})
    # Codex code mode calls tools.view_image(...) from JavaScript; a shell command that merely
    # contains that text (a script, a test fixture) is not an image view.
    if tool == "view_image" or (tool not in SHELL_TOOLS and re.search(r"\btools\.view_image\(", text)):
        return "view_image", ""
    command = None
    if isinstance(arguments, dict):
        command = arguments.get("command") or arguments.get("cmd")
    if command is None and isinstance(arguments, str):
        try:
            parsed = json.loads(arguments)
            if isinstance(parsed, dict):
                command = parsed.get("command") or parsed.get("cmd")
        except ValueError:
            # Codex wraps calls in JavaScript: tools.exec_command({cmd:"sed -n ..."}).
            # The closing delimiter can be missing in a truncated transcript.
            match = re.search(r"""\b(?:cmd|command)\s*[:=]\s*(["'`])((?:\\.|(?!\1)[^\\])*)""",
                              arguments, re.DOTALL)
            if match:
                escapes = {"n": "\n", "r": "\r", "t": "\t"}
                command = re.sub(r"""\\([nrt"'`\\])""",
                                 lambda m: escapes.get(m[1], m[1]), match.group(2))
            else:
                wrapped = re.search(r"tools\.(\w+)\(", arguments)
                if wrapped:
                    return wrapped.group(1), ""
                command = arguments if tool in SHELL_TOOLS else None
    if isinstance(command, list):
        command = " ".join(map(str, command[2:] if command[:2] in (["bash", "-lc"], ["sh", "-c"],
                                                                    ["zsh", "-lc"]) else command))
    if not command:
        return tool or "unknown", ""
    command = str(command)
    run = HEREDOC.sub("", command)  # the kind comes from what runs, not text written into a script
    local = LOCAL_TOOLS.search(run)
    if local:
        return local.group(1), command
    inner = re.sub(r"^\s*\w+=\$\((.*)", r"\1", run)
    loop = re.match(r"^\s*(?:for|while)\b.*?;\s*do\s+(.*)", inner, re.S)
    if loop:
        inner = loop.group(1)
    words = SHELL_PREFIX.sub("", inner).split()
    if not words:
        return tool or "unknown", command
    head = os.path.basename(words[0])
    if head in ("git", "npm", "pnpm", "yarn", "cargo", "go", "docker", "gh") and len(words) > 1:
        return f"{head} {words[1]}", command
    return head, command


def command_kind(tool, arguments):
    return describe(tool, arguments)[0]


# Failures that belong to a local tool itself, read from the head of its output: a missing command
# or model, or a local runtime that refused. Permission denials, a wrapped test that failed under
# agentic-run, and errors from other commands in the same line are not the tool's fault.
OWN_FAILURES = (
    ("tool_unavailable", re.compile(r"command not found: (?:agentic-[\w-]+|agent-browser|cua-driver)\b|"
                                    r"\b(?:agentic-[\w-]+|agent-browser|cua-driver): command not found|"
                                    r"Model absent|No vision model|No on-device model runtime")),
    ("local_runtime_refused", re.compile(r"needs about \d+ GB; \d+ GB is available|No Metal device available|"
                                         r"no_gpu_sandboxed|/v1/v1/")),
)
REPORTS_STATE = re.compile(r"install\.sh|\bdoctor\b|agentic-ready|\bstatus\b")  # "No vision model" is a status line there
LOCAL_KIND = re.compile(r"^(?:agentic-[\w-]+|agent-browser|cua-driver|mcp__local-llm__\w+)$")


def invoked(kind, command):
    """True when a local tool is actually run, not merely named (rg "agentic-run" file)."""
    if not command:
        return kind.startswith("mcp__local-llm__")
    for part in re.split(r"&&|\|\||;|\||\n|\$\(", command):
        words = SHELL_PREFIX.sub("", part).split()
        while words and (words[0] in ("timeout", "time", "env", "exec", "command") or words[0].isdigit()):
            words = words[1:]
        if words and os.path.basename(words[0]) == kind:
            return True
    return False


CONTENT_KEYS = {"text", "hits", "content", "answer", "a", "excerpt", "snippet", "lines", "matches"}


def without_content(text, command):
    """The tool's own report: JSON minus what it recognized or found; a display command's text minus
    quoted lines. Other plain text stays whole: agentic-run numbers the error lines of what it ran."""
    try:
        data = json.loads(text)
    except ValueError:
        parts = segments(command)
        if not (parts and all(SHOWS_CONTENT.match(part) for part in parts)):
            return text
        return "\n".join(line for line in text.splitlines() if not QUOTED_LINE.match(line))

    def strip(value):
        if isinstance(value, dict):
            return {k: strip(v) for k, v in value.items() if k not in CONTENT_KEYS}
        return [strip(v) for v in value] if isinstance(value, list) else value
    return json.dumps(strip(data))


def own_failure(kind, command, text):
    if not LOCAL_KIND.match(kind) or not invoked(kind, command) or REPORTS_STATE.search(command):
        return ""
    head = without_content(text, command)[:600]  # whole output: cut JSON does not parse
    return next((name for name, pattern in OWN_FAILURES if pattern.search(head)), "")


REPORTED_TIME = re.compile(r'exit=\d+ ([\d.]+)s|"elapsed_ms": ([\d.]+)|"elapsed_s": ([\d.]+)')


def reported_secs(text):
    """Run time the local tool printed itself (agentic-run, agentic-media), or None. Log timestamps
    are not used: they also count permission prompts and the user's reply."""
    found = REPORTED_TIME.search(text[:2000])
    if not found:
        return None
    ran, ms, secs = found.groups()
    return float(ms) / 1000 if ms else float(ran or secs)


# Commands whose output is file, diff or search text. An error phrase there is quoted, not something
# that happened (a fixture read with sed, a diff, source shown by agentic-code, an rg hit).
SHOWS_CONTENT = re.compile(r"(?:cat|sed|head|tail|less|nl|rg|grep|wc|jq|cut|sort|uniq|tr|column|"
                           r"git\s+(?:-C\s+\S+\s+)?(?:diff|show|log|blame|grep)|agentic-code|"
                           r"agentic-media\s+(?:pages|search))\b")
CONTENT_TOOLS = ("Read", "read_file", "view", "open_file", "Grep", "Glob")
QUOTED_LINE = re.compile(r"^(?:(?!\(eval\):|(?:-?z?sh|bash|sh):)\S+:\d+[:-]|[+-]|\s*\d+(?:\t|:\s|\s{2}))")  # rg hits, diff lines, numbered listings; a shell's own `zsh:1:` error stays


DENIAL = re.compile(r"(?:^|:\s*)Operation not permitted\b", re.M)  # "ls: /x: Operation not permitted"


def segments(command):
    """The simple commands of a shell line, prefixes stripped; echo/printf/cd are dropped."""
    parts = [SHELL_PREFIX.sub("", part).strip(" )") for part in re.split(r"&&|\|\||;|\||\n|\$\(", command or "")]
    return [part for part in parts if part and not re.match(r"(?:echo|printf|cd|true|do|done)\b|[A-Za-z_]\w*=\S*$", part)]


def reported(tool, command, text):
    """Output lines that report what this call did, without file text it only displayed."""
    if tool in CONTENT_TOOLS:
        return ""
    parts = segments(command)
    if parts and all(SHOWS_CONTENT.match(part) for part in parts):
        # Only the reader's own complaints ("cat: /x: Operation not permitted", "fatal: ...") count.
        own = {part.split()[0] for part in parts}
        if "git" in own:  # git words its own failures "fatal:" / "error:"; a displayed file may too, other readers never
            own |= {"fatal", "error"}
        return "\n".join(line for line in text[:20000].splitlines()
                         if line.split(":", 1)[0] in own and ":" in line)
    return "\n".join(line for line in text[:20000].splitlines() if not QUOTED_LINE.match(line))


def event(index, tool, arguments, output):
    kind, command = describe(tool, arguments)
    text = output if isinstance(output, str) else json.dumps(output)
    args = arguments if isinstance(arguments, dict) else {}
    if isinstance(arguments, str):
        try:
            parsed = json.loads(arguments)
            args = parsed if isinstance(parsed, dict) else {}
        except ValueError:
            args = {}
    if kind == "view_image" and not args.get("path"):  # Codex: tools.view_image({path: "..."}) in JavaScript
        found = re.search(r"\bpath[\"']?\s*[:=]\s*[\"'`]([^\"'`]+)", arguments if isinstance(arguments, str) else "")
        args = {**args, "path": found.group(1)} if found else args
    if isinstance(arguments, str) and "*** " in arguments:  # Codex apply_patch: files named in the patch headers
        args = {**args, "patch_files": PATCH_FILE.findall(arguments)}
    log = re.search(r'(?:\blog=|"log":\s*")([^\s"]+)', text[:4000]) if kind == "agentic-run" else None
    said = reported(tool, command, without_content(text, command) if LOCAL_KIND.match(kind) else text)
    return {"i": index, "kind": kind, "tool": tool or "", "command": command, "args": args,
            "tokens": output_tokens(output), "denied": bool(DENIAL.search(said)),
            "error": next((name for name, pattern in ERRORS if pattern.search(said)), ""),
            "log": log.group(1) if log else "", "secs": reported_secs(text),
            "own_failure": own_failure(kind, command, text)}


def finish(session):
    """Each output is re-sent on every later request until the next compaction."""
    compactions = sorted(session["compactions"])
    for item in session["events"]:
        end = next((c for c in compactions if c > item["i"]), session["requests"])
        item["reread"] = item["tokens"] * max(end - item["i"], 1)
    return session


def new_session(harness, path, name, **known):
    return {"harness": harness, "path": str(path), "id": name, "start": "", "cwd": "", "events": [], "compactions": [],
            "requests": 0, "peak": 0, "contexts": [], "calls": [], "turns": [], "parent": None, **known}


def content_text(content):
    """The text of a message: a string, or its text blocks."""
    if isinstance(content, str):
        return content
    blocks = content if isinstance(content, list) else [content]
    return "\n".join(b if isinstance(b, str) else b["text"] for b in blocks
                     if isinstance(b, str) or isinstance(b, dict) and isinstance(b.get("text"), str))


# Text a harness sends in the user's name.
HARNESS_NOTE = re.compile(r"\s*(?:<(?:task-notification|local-command|system-reminder|environment_context|user_info|"
                          r"user_instructions|turn_aborted|bash-|subagent_notification|hook|cross-session-message|"
                          r"relay|wake)\b|\[auto-continue\]|# AGENTS\.md instructions|"
                          r"This session is being continued from a previous conversation|Caveat: The messages below)")


def add_turn(session, text, stamp, auto=False):
    if text.strip():
        session["turns"].append({"i": session["requests"], "time": stamp or "", "text": text,
                                 "auto": auto or bool(HARNESS_NOTE.match(text))})


def timed(made, started, ended):
    made["time"], made["wait"] = ended or started or "", retro_ledger.seconds(started, ended)
    return made


def codex_tool_sessions(directory):
    for path in sorted(directory.rglob("*.jsonl")):
        session, spent = new_session("codex", path, path.stem), None
        calls = {}
        for item in records(path):
            payload = item.get("payload") if isinstance(item.get("payload"), dict) else {}
            kind = payload.get("type")
            if item.get("type") == "session_meta":
                session.update(start=payload.get("timestamp") or "", cwd=payload.get("cwd") or "",
                               id=payload.get("id") or session["id"])
                source = payload.get("source")  # a sub-agent's thread names the thread that started it
                spawn = source.get("subagent") if isinstance(source, dict) else None
                spawn = spawn.get("thread_spawn") if isinstance(spawn, dict) else None
                session["parent"] = (spawn or {}).get("parent_thread_id") or payload.get("parent_thread_id")
            elif item.get("type") == "turn_context" and payload.get("model"):
                session.setdefault("models", set()).add(payload["model"])
            elif item.get("type") == "compacted":
                session["compactions"].append(session["requests"])
            elif kind == "token_count":
                info = payload.get("info") if isinstance(payload.get("info"), dict) else {}
                total = info.get("total_token_usage")
                if total is not None and total == spent:
                    continue  # logged again because only the rate limits changed: not a second request
                spent = total
                session["requests"] += 1
                last = info.get("last_token_usage") if isinstance(info.get("last_token_usage"), dict) else {}
                session["peak"] = max(session["peak"], last.get("input_tokens") or 0)
                session["contexts"].append(last.get("input_tokens") or 0)
                if isinstance(info.get("model_context_window"), int) and info["model_context_window"] > 0:
                    session["window"] = info["model_context_window"]
                if last:
                    session["calls"].append({"i": session["requests"], "sent": last.get("input_tokens") or 0,
                                             "read": last.get("cached_input_tokens") or 0,
                                             "out": last.get("output_tokens") or 0, "time": item.get("timestamp")})
            elif kind == "message" and payload.get("role") == "user":
                add_turn(session, content_text(payload.get("content")), item.get("timestamp"))
            elif kind in ("custom_tool_call", "function_call", "local_shell_call"):
                calls[payload.get("call_id")] = (payload.get("name") or "shell", payload.get("input")
                                                 or payload.get("arguments") or payload.get("action"),
                                                 item.get("timestamp"))
            elif kind in ("custom_tool_call_output", "function_call_output"):
                tool, arguments, started = calls.get(payload.get("call_id"), ("unknown", None, None))
                session["events"].append(timed(event(session["requests"], tool, arguments, payload.get("output") or ""),
                                               started, item.get("timestamp")))
        if session["events"] or session["parent"]:
            yield finish(session)


def claude_tool_sessions(directory):
    for path in sorted(directory.rglob("*.jsonl")):
        session = new_session("claude", path, path.stem)
        # Sub-agents: <session>/subagents/agent-*.jsonl, or beside the session with every record a sidechain.
        side = path.parent.name == "subagents" or path.stem.startswith("agent-")
        calls, seen, calls_branch, calls_cwd, calls_time, usages = {}, set(), {}, {}, {}, {}
        for item in records(path):
            if side and not session["parent"]:
                session["parent"] = path.parent.parent.name if path.parent.name == "subagents" else item.get("sessionId")
            if not session["cwd"] and item.get("cwd"):
                session.update(start=item.get("timestamp") or "", cwd=item.get("cwd"))
            if item.get("isCompactSummary") or item.get("subtype") == "compact_boundary":
                session["compactions"].append(len(seen))
            message = item.get("message") if isinstance(item.get("message"), dict) else {}
            content = message.get("content") if isinstance(message.get("content"), list) else []
            if item.get("type") == "assistant":
                seen.add(message.get("id") or len(seen))
                usage = message.get("usage") if isinstance(message.get("usage"), dict) else {}
                size = sum(usage.get(k) or 0 for k in ("input_tokens", "cache_read_input_tokens",
                                                       "cache_creation_input_tokens"))
                if not item.get("isSidechain"):  # a sub-agent's size and model are not the main window's
                    session["peak"] = max(session["peak"], size)
                    session["contexts"].append(size)
                    if message.get("model"):
                        session.setdefault("models", set()).add(message["model"])
                if usage and (side or not item.get("isSidechain")):  # one message is logged several times; the last is final
                    if side and message.get("model"):
                        session.setdefault("models", set()).add(message["model"])
                    first = usages.get(message.get("id"))
                    usages[message.get("id") or len(usages)] = {
                        "i": first["i"] if first else len(seen), "sent": size, "read": usage.get("cache_read_input_tokens") or 0,
                        "out": usage.get("output_tokens") or 0, "time": item.get("timestamp")}
                for block in content:
                    if isinstance(block, dict) and block.get("type") == "tool_use":
                        calls[block.get("id")] = (block.get("name"), block.get("input"))
                        calls_branch[block.get("id")] = item.get("gitBranch") or ""
                        calls_cwd[block.get("id")] = item.get("cwd") or ""
                        calls_time[block.get("id")] = item.get("timestamp")
            elif item.get("type") == "attachment":  # typed while the agent was working
                queued = item.get("attachment") if isinstance(item.get("attachment"), dict) else {}
                if queued.get("type") == "queued_command":
                    session["requests"] = len(seen)
                    add_turn(session, content_text(queued.get("prompt") or ""), item.get("timestamp"))
            elif item.get("type") == "user":
                session["requests"] = len(seen)
                if not item.get("isMeta") and not item.get("isSidechain"):
                    add_turn(session, content_text(message.get("content") or ""), item.get("timestamp"),
                             auto=bool(item.get("isCompactSummary")))
                for block in content:
                    if isinstance(block, dict) and block.get("type") == "tool_result":
                        tool, arguments = calls.get(block.get("tool_use_id"), ("unknown", None))
                        made = timed(event(len(seen), tool, arguments, block.get("content") or ""),
                                     calls_time.get(block.get("tool_use_id")), item.get("timestamp"))
                        made["branch"] = item.get("gitBranch") or calls_branch.get(block.get("tool_use_id"), "")
                        made["cwd"] = item.get("cwd") or calls_cwd.get(block.get("tool_use_id"), "")
                        session["events"].append(made)
        session["requests"], session["calls"] = len(seen), list(usages.values())
        if session["events"] or session["parent"]:
            yield finish(session)


def grok_details(folder):
    """What chat_history.jsonl lacks: context size and start time per call, seconds per call, session totals."""
    sizes, started, took = {}, {}, {}
    for item in records(folder / "updates.jsonl"):
        params = item.get("params") if isinstance(item.get("params"), dict) else {}
        update = params.get("update") if isinstance(params.get("update"), dict) else {}
        meta = params.get("_meta") if isinstance(params.get("_meta"), dict) else {}
        if update.get("sessionUpdate") == "tool_call":
            sizes[update.get("toolCallId")] = meta.get("totalTokens")
            if isinstance(meta.get("agentTimestampMs"), (int, float)):
                started[update.get("toolCallId")] = datetime.fromtimestamp(
                    meta["agentTimestampMs"] / 1000, timezone.utc).isoformat()
    for item in records(folder / "events.jsonl"):
        if item.get("type") == "tool_completed" and isinstance(item.get("duration_ms"), (int, float)):
            took[item.get("tool_call_id")] = item["duration_ms"] / 1000
    totals = {}
    try:
        usage = json.loads((folder / "usage.json").read_text())["session"]
        cached = usage.get("cachedReadTokens") or 0
        totals = {"sent": usage["inputTokens"], "read": cached, "new": max(usage["inputTokens"] - cached, 0),
                  "out": usage.get("outputTokens")}
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return sizes, started, took, totals


def grok_tool_sessions(directory):
    for path in sorted(directory.glob("*/*/chat_history.jsonl")):
        session = new_session("grok", path, path.parent.name, cwd=unquote(path.parent.parent.name))
        try:
            summary = json.loads((path.parent / "summary.json").read_text())
            session["start"] = summary.get("created_at") or ""
            session["parent"] = summary.get("parent_session_id")
        except (OSError, ValueError, AttributeError):
            pass
        sizes, started, took, session["totals"] = grok_details(path.parent)
        calls, last = {}, 0
        for item in records(path):
            if item.get("type") == "assistant":
                session["requests"] += 1
                made = item.get("tool_calls") or []
                for call in made:
                    function = call.get("function") if isinstance(call.get("function"), dict) else call
                    calls[call.get("id")] = (function.get("name"), function.get("arguments"))
                if item.get("model_id"):
                    session.setdefault("models", set()).add(item["model_id"])
                size = next((sizes[c.get("id")] for c in made if sizes.get(c.get("id"))), None)
                if size:
                    session["contexts"].append(size)
                    session["peak"] = max(session["peak"], size)
                    last = size
                if last:  # a reply without a tool call has no size of its own: carry the one before it
                    # The log has no written count per request: estimate it from the reply; "totals" has the real sum.
                    wrote = len(content_text(item.get("content") or "")) + sum(len(json.dumps(c)) for c in made)
                    session["calls"].append({"i": session["requests"], "sent": last, "read": None, "out": wrote // 4,
                                             "time": next((started[c.get("id")] for c in made if c.get("id") in started), None)})
            elif item.get("type") == "user":
                text = content_text(item.get("content"))
                typed = re.search(r"<user_query>(.*?)</user_query>", text, re.S)
                add_turn(session, typed.group(1) if typed else text, None, auto=bool(item.get("synthetic_reason")))
            elif item.get("type") == "tool_result":
                name = item.get("tool_call_id")
                tool, arguments = calls.get(name, ("unknown", None))
                made = timed(event(session["requests"], tool, arguments, item.get("content") or ""), started.get(name), None)
                made["wait"] = took.get(name)
                session["events"].append(made)
        for turn in session["turns"]:  # the chat log has no times: use the first call the message led to
            turn["time"] = next((c["time"] for c in session["calls"] if c["i"] > turn["i"] and c["time"]), "")
        if session["events"] or session["parent"]:
            yield finish(session)


def gemini_records(path):
    """The session's header and its messages, each once, in its last version. A rewound message was still paid for."""
    head, messages = {}, {}

    def take(item):
        if isinstance(item, dict) and item.get("id") and item.get("type"):
            messages[item["id"]] = item

    whole = None
    if path.suffix == ".json":
        try:
            whole = json.loads(path.read_text(encoding="utf-8", errors="replace"))
        except (OSError, ValueError):
            pass
    for item in [whole] if isinstance(whole, dict) else records(path):
        changed = item.get("$set") if isinstance(item.get("$set"), dict) else {}
        for part in (item, changed):
            head.update({k: part[k] for k in ("sessionId", "startTime", "kind", "subagentMetadata") if part.get(k)})
            for message in part.get("messages") or []:
                take(message)
        take(item)
    return head, list(messages.values())


def gemini_tool_sessions(directory):
    """Gemini CLI: ~/.gemini/tmp/PROJECT/chats/session-*.json(l), a sub-agent in chats/PARENT/."""
    for path in sorted(p for p in directory.glob("*/chats/**/*") if p.suffix in (".json", ".jsonl")):
        head, messages = gemini_records(path)
        project = directory / path.relative_to(directory).parts[0]
        try:
            cwd = (project / ".project_root").read_text().strip()
        except OSError:
            cwd = ""
        session = new_session("gemini", path, head.get("sessionId") or path.stem, cwd=cwd, start=head.get("startTime") or "")
        if head.get("kind") == "subagent" or path.parent.name != "chats":
            meta = head.get("subagentMetadata") if isinstance(head.get("subagentMetadata"), dict) else {}
            session["parent"] = meta.get("parentSessionId") or path.parent.name
        for item in messages:
            if item["type"] == "user":
                add_turn(session, content_text(item.get("content") or ""), item.get("timestamp"))
            elif item["type"] == "gemini":
                session["requests"] += 1
                if item.get("model"):
                    session.setdefault("models", set()).add(item["model"])
                used = item.get("tokens") if isinstance(item.get("tokens"), dict) else {}
                size = used.get("input") or 0
                if size:
                    if session["contexts"] and size < session["contexts"][-1] / 2:  # no marker: a sudden drop is one
                        session["compactions"].append(session["requests"] - 1)
                    session["contexts"].append(size)
                    session["peak"] = max(session["peak"], size)
                    session["calls"].append({"i": session["requests"], "sent": size, "read": used.get("cached") or 0,
                                             "out": (used.get("output") or 0) + (used.get("thoughts") or 0),
                                             "time": item.get("timestamp")})
                for call in item.get("toolCalls") or []:
                    made = event(session["requests"], call.get("name"), call.get("args"), call.get("result") or "")
                    session["events"].append(timed(made, call.get("timestamp"), None))
        if session["events"] or session["parent"]:
            yield finish(session)


def log_session(path):
    """Any other agent: one JSON object per line, in order (docs/ALL-AGENTS.md):
    session {id, cwd, start}, user {text, time}, request {sent, cached, written, model, time},
    tool {name, args, output, seconds, time}, compacted {}, sub_agent {id, model, requests, sent, cached, written}."""
    session, helpers = new_session("other", path, path.stem), []
    for item in records(path):
        kind, stamp = item.get("type"), item.get("time")
        if kind == "session":
            session.update({k: item[k] for k in ("id", "cwd", "start") if isinstance(item.get(k), str)})
        elif kind == "user":
            add_turn(session, content_text(item.get("text") or ""), stamp)
        elif kind == "request":
            session["requests"] += 1
            if item.get("model"):
                session.setdefault("models", set()).add(item["model"])
            if item.get("sent"):
                session["contexts"].append(item["sent"])
                session["peak"] = max(session["peak"], item["sent"])
                session["calls"].append({"i": session["requests"], "sent": item["sent"], "read": item.get("cached"),
                                         "out": item.get("written"), "time": stamp})
        elif kind == "tool":
            made = timed(event(session["requests"], item.get("name"), item.get("args"), item.get("output") or ""), stamp, None)
            made["wait"] = item.get("seconds")
            session["events"].append(made)
        elif kind == "compacted":
            session["compactions"].append(session["requests"])
        elif kind == "sub_agent":
            sent, cached = item.get("sent"), item.get("cached")
            helpers.append({"id": item.get("id") or "", "models": sorted(filter(None, [item.get("model")])),
                            "requests": item.get("requests") or 0, "sent": sent, "read": cached, "out": item.get("written"),
                            "new": sent - cached if sent is not None and cached is not None else None})
    return finish(session), helpers


def helpers_of(session, sessions):
    """Usage and findings of the sub-agents this session started, and of those they started."""
    found, parents = [], {session["id"]}
    while True:
        more = [s for s in sessions if s["parent"] in parents and s["id"] not in {f["id"] for f in found}
                and s["harness"] == session["harness"] and s["id"] != session["id"]]
        if not more:
            return [{"id": s["id"], "models": sorted(s.get("models", ())), **retro_ledger.spend(s),
                     "findings": retro(s)["findings"] if s["events"] else []} for s in found]
        found += more
        parents = {s["id"] for s in more}


def in_folder(session, cwd):
    return not cwd or session["cwd"] == cwd or session["cwd"].startswith(cwd.rstrip("/") + "/")


def tool_sessions(args, cwd=None, helpers=False):
    def keep(session):
        if not session["events"] and not helpers:  # a sub-agent that called no tool only matters to its parent
            return False
        if getattr(args, "since", None) and (session["start"] or "")[:10] < args.since:
            return False
        return in_folder(session, cwd)

    sources = (("claude", args.claude_dir, claude_tool_sessions),
               ("codex", args.codex_dir, codex_tool_sessions),
               ("grok", args.grok_dir, grok_tool_sessions),
               ("gemini", args.gemini_dir, gemini_tool_sessions))
    for name, directory, parse in sources:
        if args.harness in (name, "all") and directory.is_dir():
            yield from (s for s in parse(directory) if keep(s))


def tools_report(args, cwd):
    sessions = list(tool_sessions(args, cwd))
    merged = {}
    for session in sessions:
        for item in session["events"]:
            row = merged.setdefault(item["kind"], [0, 0, 0])
            row[0] += 1
            row[1] += item["tokens"]
            row[2] += item["reread"]
    total = sum(r[2] for r in merged.values()) or 1
    rows = [{"kind": k, "calls": c, "avg_tokens": e // c, "emitted": e, "reread": r,
             "share": round(r / total, 4)}
            for k, (c, e, r) in sorted(merged.items(), key=lambda kv: -kv[1][2])]
    return {"sessions": len(sessions), "reread_total": total if merged else 0, "rows": rows}


# ---- retro: one session's avoidable cost --------------------------------------------------

TEST_OR_BUILD = re.compile(r"\b(pytest|unittest|npm (?:run )?test|pnpm test|yarn test|gradlew?|"
                           r"cargo (?:test|build)|go (?:test|build)|xcodebuild|make|mvn|"
                           r"swift (?:test|build)|tsc|jest|vitest|ruff|mypy|eslint)\b")
# A test or build piped into tail/head (exit status lost) whose result gates a following `&&` command.
HEREDOC = re.compile(r"<<-?\s*['\"]?(\w+)['\"]?[^\n]*\n.*?^\s*\1\s*$", re.S | re.M)
_SEG = r"(?:[^;&\n]|&(?!&))*"  # within one command of an && chain (2>&1 allowed)
MASKED_GATE = re.compile(r"(?:^|(?<=;))[^;\n]*?" + TEST_OR_BUILD.pattern + _SEG + r"\|\s*(?:tail|head)\b"
                         + _SEG + r"&&", re.M)
PIPEFAIL = re.compile(r"\bset\s+(?:-[A-Za-z]+\s+)*-[A-Za-z]*o\s+pipefail\b")  # set -o / -euo pipefail


def masked_gate(command):
    """A gated test or build whose exit status a pipe lost; pipefail counts only if set before it."""
    run = re.sub(r"(?:^|(?<=\s))#[^\n]*", "", HEREDOC.sub("", command or ""))  # script text and comments do not run
    found = MASKED_GATE.search(run)
    return bool(found) and not PIPEFAIL.search(run[:found.start()])


RUNNER = re.compile(r"(?:\S*python[\d.]*\s+-m\s+|uv\s+run\s+|npx\s+|poetry\s+run\s+|\./|time\s+|timeout\s+\d+\s+)*")


# A quoted argument, and the -c before it when it is a command of its own (bash -lc "npm test").
QUOTED_ARGUMENT = re.compile(r"(-\w*c\s+)?('[^']*'|\"(?:\\.|[^\"\\])*\")", re.S)
# Files an agent is told to read in full.
INSTRUCTIONS = {"SKILL.md", "AGENTS.md", "CLAUDE.md", "GEMINI.md"}


def runs_test_or_build(command):
    """A test or build is run as the command itself, not named inside a pattern or path ("make-demo", grep 'java\\|gradle')."""
    command = QUOTED_ARGUMENT.sub(lambda m: m.group(0) if m.group(1) else re.sub(r"[|;&\n]", " ", m.group(2)),
                                  HEREDOC.sub("", command or ""))
    return any(re.match(RUNNER.pattern + "(?:" + TEST_OR_BUILD.pattern + r")(?![-\w.])", part)
               for part in segments(command))


IMAGE_FILE = re.compile(r"\.(png|jpe?g|gif|webp|heic|tiff?)$", re.I)
RANGED = ("offset", "limit", "start_line", "end_line", "line_start", "view_range", "lines")
WEB_TOOLS = {"WebFetch", "web__run", "fetch", "web_fetch", "read_url", "browse"}
# Tool-output errors worth a lesson; first match wins. Names only reach the report, never the text.
ERRORS = (
    ("sandbox_gpu", re.compile(r"No Metal device available|no_gpu_sandboxed|MTLCompilerService")),
    ("sandbox_adb", re.compile(r"daemon (?:still )?not running|cannot connect to daemon")),
    ("memory", re.compile(r"needs about \d+ GB; \d+ GB is available")),
    ("missing", re.compile(r"Model absent|No vision model|No on-device model runtime|command not found|"
                           r"not installed|No such file or directory: '[^']*agentic")),
    ("bad_url", re.compile(r"/v1/v1/")),
    ("timeout", re.compile(r"timed out|TimeoutExpired")),
)
# Raw commands that a local-agent-tools command does better (finding, pattern).
RAW_MEDIA = (
    ("raw_device_capture", re.compile(r"\badb\b.*\bscreencap\b|\bsimctl\s+io\b.*\bscreenshot\b")),
    ("raw_video", re.compile(r"\bffmpeg\b.*(?:-vf\s+\S*(?:fps|select|thumbnail|tile)|-frames:v|-vframes)|"
                             r"\bffprobe\b.*\.(?:mp4|mov|webm|mkv)\b")),
    ("raw_pdf", re.compile(r"\b(?:pdftotext|pdftoppm|pdfimages|mutool|qpdf)\b|\bimport (?:fitz|pypdf|PyPDF2)\b")),
    ("raw_ocr", re.compile(r"\btesseract\b")),
    ("duplicate_model", re.compile(r"\bmlx_(?:lm|vlm)[._](?:server|generate)\b|\boptiq\s+serve\b|\bollama\s+run\b")),
)
# The image and scanned-table skills use these narrow, offline second-reading recipes.
OCR_FALLBACK = re.compile(
    r'^[ \t]*tesseract (?:[^\s;&|]+\.png|"[^"\n]+\.png") stdout --psm 6[ \t]*$'
    r'|^[ \t]*HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 "\$python" -m mlx_vlm\.generate '
    r'--model "\$hub/models--mlx-community--Unlimited-OCR-2-4bit/snapshots/[a-f0-9]{40}" '
    r'--image "\$page" --prompt \'Multi page parsing\.\' --max-tokens 1200 --temperature 0 '
    r'> "\$evidence/page\.txt" 2> "\$evidence/diagnostics\.txt"[ \t]*$',
    re.MULTILINE,
)
CAPTURE = re.compile(r"\bscreencap\b|\bsimctl\s+io\b.*\bscreenshot\b|\bagent-browser\b.*\bscreenshot\b|"
                     r"\bagentic-media\s+device\b")
INSPECT = re.compile(r"\bagentic-media\s+(?:info|text|crop|look|sheet|diff|device|frames)\b")
# Restart advice (`restart_advice`). Each value and why, from 121 real sessions (peak context, requests):
# QUALITY_SHARE is the owner's working rule: answers degrade past about 60% of the window.
# CONTEXT_WINDOWS: 40 sessions peaked above 200,000 tokens, so a 1,000,000 window is in real use and a
# session's own peak is the lowest window it can have; AGENTIC_CONTEXT_WINDOW declares the real one.
# MIN_RESTART_SAVING is provisional: 20,000 is below the smallest peak context among the 92 real sessions
# that record one (23,002; their first quartile is 62,955), so a restart saving less is not worth a handoff.
# FRESH_SEED_TOKENS is provisional (a compact handoff plus a few re-read files); no session records it.
# PHASE_MIN_EVENTS is provisional: fewer tool calls in a new repo are a stray read, not a new phase.
QUALITY_SHARE = 0.60
CONTEXT_WINDOWS = (200_000, 1_000_000)
MIN_RESTART_SAVING = 20_000
FRESH_SEED_TOKENS = 4_000
BASELINE_REQUESTS = 3
PHASE_MIN_EVENTS = 3
# COSTLY_PEAK: sessions peaking above 200,000 tokens are past the common 200K window. On 121 real
# sessions the 40 above it hold 80% of re-read; AGENTIC_COSTLY_PEAK overrides it.
COSTLY_PEAK = 200_000
PATH_ARGS = ("file_path", "path", "notebook_path", "cwd", "workdir")
ABSOLUTE_PATH = re.compile(r"(?<![\w./~$-])/(?:[\w.@+-]+/)+[\w.@+-]*")
ADVICE = {
    "masked_gate": "A check piped into tail/head returns tail's exit status, so the `&&` action after it ran "
                   "even if the check failed: `cmd > log; rc=$?; tail -5 log; exit $rc`, or `agentic-run -- cmd`, "
                   "then act only after reading the result.",
    "whole_file_reads": "Use `agentic-code outline FILE` or `agentic-code symbol NAME PATH`, or "
                        "`rg -n` then `sed -n 'a,bp'` on the hit.",
    "repeated_reads": "Read a file once; keep a note of the lines that matter instead of re-reading.",
    "raw_test_build": "Run through `agentic-run -- CMD`; read more of the saved log with `rg`.",
    "large_outputs": "Bound output: `agentic-run`, `| head`, `rg -m`, `--json` plus `jq` projections.",
    "web_pages": "Fetch the specific reference page or anchor, prefer installed docs, and ask the "
                 "fetch for the exact keys only.",
    "images": "Before viewing a screenshot, ask `agentic-media text IMG` (OCR) or `agentic-media look IMG \"question\"` "
              "(on-device vision); view only a crop (`agentic-media crop`) when you must see pixels.",
    "raw_device_capture": "Use `agentic-media device DIR --serial S --launch ID --motion 2` (waits past splash, "
                          "diffs, writes a small preview), or ask `agentic-media text|look` about the screencap.",
    "raw_video": "Use `agentic-media frames VIDEO` (distinct screens only), `index` + `search \"words\"` to find a "
                 "moment, or `watch VIDEO \"question\"` for what happened, instead of hand-run ffmpeg.",
    "raw_pdf": "Use `agentic-media index PDF`, then `search` and `pages` (cached, page-cited).",
    "raw_ocr": "Use `agentic-media text IMG` (native OCR, cached) instead of tesseract.",
    "duplicate_model": "Reuse the resident text model (local-llm MCP, `agentic-llm generate`) and "
                       "`agentic-llm eyes` / `agentic-media watch` for vision: each checks memory; a second "
                       "hand-started model swaps the Mac and times out emulators.",
    "local_tool_errors": "Act on the error class the first time: sandbox_gpu/sandbox_adb mean re-run unsandboxed; "
                         "missing means `agentic-ready --repair` or `agentic-llm models --id ID`; memory means "
                         "`agentic-llm eyes stop` or close idle emulators; bad_url means `agentic-ready`.",
    "timeouts": "Run long work in the background (`agentic-run`) and wait for it; do not rerun an unchanged "
                "command that timed out.",
    "repeated_doctor": "Run `agentic-llm doctor` / `agentic-media doctor` / `agentic-ready` once per session.",
    "eyes_left_running": "`agentic-llm eyes stop` when the visual checks end: the model holds ~19 GB.",
    "screenshot_polling": "Record once (`adb shell screenrecord`, `agentic-media frames|watch`) or read the "
                          "accessibility tree / `agentic-web-agent --eyes` instead of a screenshot per step.",
    "large_local_outputs": "Bound local tools too: `--limit`, `--json | jq` projections, and read the paths "
                           "they return instead of dumping everything.",
    "listings": "Use `rg --files -g PATTERN` or a scoped path instead of broad `ls -la`/`find`.",
    "retries": "After a failure, read the error and change the hypothesis before rerunning.",
    "sandbox_denials": "Recognize sandbox denials on the first occurrence and choose the "
                       "sanctioned route (narrower path, approved escalation) once.",
}


def read_target(item):
    """Path and whether a read was ranged, for shell reads and file-read tools."""
    args, command = item["args"], item["command"]
    if item["tool"] in ("Read", "read_file", "view", "open_file"):
        path = args.get("file_path") or args.get("target_file") or args.get("path") or ""
        return path, any(k in args for k in RANGED)
    first = re.split(r"\s(?:\||&&|;|>|<)|;\s", SHELL_PREFIX.sub("", command), maxsplit=1)[0]
    words = [w.strip("'\";") for w in first.split()]
    if not words:
        return "", True
    head = os.path.basename(words[0])
    if head == "cat":
        files = [w for w in words[1:] if w and not w.startswith("-")]
        return (files[0] if files else ""), False
    if head == "sed" and "-n" in words:
        span = re.search(r"(\d+),(\d+)p", command)
        files = [w for w in words[1:] if not w.startswith("-") and not re.match(r"^'?\d", w)]
        wide = bool(span) and int(span.group(2)) - int(span.group(1)) > 200
        return (files[-1].strip("'\"") if files else ""), not wide
    return "", True


def subcommand(item):
    match = re.search(r"\b(agentic-[\w-]+)\s+(\w[\w-]*)(?:\s+(start|stop|status))?", HEREDOC.sub("", item["command"]))
    return " ".join(w for w in match.groups() if w) if match else item["kind"]


# Commands that only read or search text: words like "screencap" or "timed out" in them are data.
READERS = {"rg", "grep", "sed", "awk", "cat", "echo", "printf", "jq", "head", "tail", "wc", "less", "diff",
           "git log", "git diff", "git show", "git grep"}


def media_findings(events, add, developing=False):
    """Media and local-model use cases: screenshots, device capture, video, PDFs, eyes, errors.

    `developing`: the session works on local-agent-tools itself, where hand-run ffmpeg or mlx
    commands are how the tools get built and tested, so those are not flagged."""
    inspected, doctors, eyes, captures = set(), [], [], []
    for item in events:
        command = item["command"].split("<<", 1)[0]  # a heredoc body is a script's text, not a command run
        if item["kind"] in READERS:
            continue
        path = item["args"].get("file_path") or item["args"].get("path") or ""
        if item["kind"] == "view_image" or (path and IMAGE_FILE.search(path)):
            if os.path.basename(path) not in inspected:
                add("images", item, os.path.basename(path) or "view_image")
        if not command:
            continue
        if INSPECT.search(command):
            inspected.update(os.path.basename(w.strip("'\"")) for w in command.split() if IMAGE_FILE.search(w.strip("'\"")))
        local = item["kind"].startswith("agentic-")
        if not local and not developing:
            raw = OCR_FALLBACK.sub("", re.sub(r'\\\n[ \t]*', '', command))
            for name, pattern in RAW_MEDIA:
                if pattern.search(raw):
                    add(name, item, item["kind"])
                    break
        if CAPTURE.search(command):
            captures.append(item)
        sub = subcommand(item) if local else item["kind"]
        if re.match(r"agentic-(?:llm|media) doctor|agentic-ready", sub):
            doctors.append(item)
        if sub in ("agentic-llm eyes start", "agentic-llm eyes stop"):
            eyes.append((sub.endswith("start"), item))
        if item["error"] == "timeout":
            add("timeouts", item, sub)
        elif item["error"] and (local or item["kind"] in ("adb", "agent-browser", "python", "python3")):
            add("local_tool_errors", item, f"{sub}: {item['error']}")
        if local and item["tokens"] >= 8000:
            add("large_local_outputs", item, sub)
    for item in doctors[1:]:
        add("repeated_doctor", item, f"{subcommand(item)} x{len(doctors)}")
    if eyes and eyes[-1][0]:
        add("eyes_left_running", eyes[-1][1], "eyes start without stop")
    if len(captures) >= 20:
        for item in captures[19:]:
            add("screenshot_polling", item, f"{len(captures)} captures")


# ---- wins: large savings a local route measurably made ---------------------------------------

# A win keeps at least this much out of context (~100 KB of text, an eighth of a 200K window).
# Lower, routine `rg` + `sed -n` ranges qualified in a third of real sessions; this is for standouts.
WIN_MIN_TOKENS = 25000
WIN_MIN_SOURCE = 4000   # a partial read of a smaller file or log is routine, not a win
PDF_PAGE = re.compile(rb"/Type\s*/Page\b")
KEEP = {
    "targeted_reads": "Read big files by outline, symbol or line range instead of whole.",
    "run_logs": "Ran builds and tests through `agentic-run` and read only the summary.",
    "pdf_pages": "Asked `agentic-media` about PDFs instead of reading their pages.",
    "image_checks": "Asked `agentic-media text|look` about screenshots instead of viewing them.",
}


def source(path, cwd):
    """A file the session named, resolved against its working directory, if it still exists."""
    full = Path(cwd or ".", path.strip("'\"")).expanduser()
    try:
        return full if full.is_file() else None
    except OSError:
        return None


def pdf_tokens(path):
    """What reading every page would cost (about one image per page); 0 when pages are not countable."""
    try:
        if path.stat().st_size > 200 * 2**20:
            return 0
        return len(PDF_PAGE.findall(path.read_bytes())) * IMAGE_TOKENS
    except OSError:
        return 0


def savings(session, events, top=3):
    """What each local route kept out of context, measured against the raw route on the same files
    (their current size): one whole read of each file, every PDF page, each image viewed, each
    run's full log. A file also read whole or viewed earns nothing."""
    cwd = session.get("cwd") or ""
    uses, whole = {}, set()

    def use(win, key, raw, item):
        entry = uses.setdefault((win, key), {"raw": raw, "used": 0})
        entry["used"] += item["tokens"]

    for item in events:
        if item["kind"] == "view_image":
            path = source(item["args"].get("path") or "", cwd)
            whole.update([str(path)] if path else [])
            continue
        command = re.split(r"<<|\||;|&&", SHELL_PREFIX.sub("", item["command"]))[0]
        words = command.split()
        if item["kind"] == "agentic-run" and item.get("log"):
            log = source(item["log"], cwd)
            if log:
                use("run_logs", f"{log}#{item['i']}", log.stat().st_size // 4, item)
        elif item["kind"] == "agentic-code" and re.search(r"\bagentic-code\s+(?:outline|symbol)\b", command):
            path = next((p for p in map(lambda w: source(w, cwd), reversed(words)) if p), None)
            if path:
                use("targeted_reads", str(path), path.stat().st_size // 4, item)
        elif item["kind"] == "agentic-media":
            for word in words:
                path = source(word, cwd)
                if path and path.suffix.lower() == ".pdf":
                    use("pdf_pages", str(path), pdf_tokens(path), item)
                elif path and IMAGE_FILE.search(word.strip("'\"")) and re.search(r"\bagentic-media\s+(?:text|look)\b", command):
                    use("image_checks", str(path), IMAGE_TOKENS, item)
        else:
            name, ranged = read_target(item)
            path = source(name, cwd) if name else None
            if path and ranged:
                use("targeted_reads", str(path), path.stat().st_size // 4, item)
            elif path:
                whole.add(str(path))
    totals = {}
    for (win, key), entry in uses.items():
        if key in whole or (win in ("targeted_reads", "run_logs") and entry["raw"] < WIN_MIN_SOURCE):
            continue
        saved = entry["raw"] - entry["used"]
        if saved <= 0:
            continue
        row = totals.setdefault(win, {"win": win, "count": 0, "saved": 0, "examples": []})
        row["count"] += 1
        row["saved"] += saved
        name = os.path.basename(key.split("#")[0])
        if name not in row["examples"] and len(row["examples"]) < top:
            row["examples"].append(name)
    return totals


def wins(totals, top=3):
    """Routes that kept at least WIN_MIN_TOKENS out of context."""
    rows = [{**row, "keep": KEEP[row["win"]]} for row in totals.values() if row["saved"] >= WIN_MIN_TOKENS]
    return sorted(rows, key=lambda row: -row["saved"])[:top]


# ---- costs: where a local route measurably hurt the session ----------------------------------

INSPECT_FILE = re.compile(r"\bagentic-code\s+(?:outline|symbol)\b|"
                          r"\bagentic-media\s+(?:text|look|info|search|index|pages|crop|sheet)\b")
SLOW_SECS = 60          # a local step this slow costs the user a visible wait ...
SLOW_RAW_TOKENS = 5000  # ... worth it only when the raw route would have cost more than this
COST_FIX = {
    "tool_unavailable": "Run `agentic-ready --repair` (or install the missing helper) before relying on it; "
                        "until then use the raw route.",
    "local_runtime_refused": "The local model could not run here (memory, GPU sandbox or URL): free memory or run "
                             "outside the sandbox, or take the raw route for this step.",
    "redone_raw": "The local step was followed by a raw read of the same file, so it only added cost: when "
                  "you will need the whole file anyway, read it once directly.",
    "costlier_than_raw": "The local output was larger than the file: read small files directly.",
    "slow_for_little": "A local step took a minute or more to save a few thousand tokens at most: for small "
                       "inputs the raw route is faster.",
}


def raw_cost(path):
    if IMAGE_FILE.search(str(path)):
        return IMAGE_TOKENS
    if path.suffix.lower() == ".pdf":
        return pdf_tokens(path)
    return path.stat().st_size // 4


def costs(session, events, top=3):
    """Measured harm from local tools, counted as plainly as wins: the tool's own failures, local
    steps redone the raw way, outputs larger than the raw route and slow steps on small inputs.
    Unattributable errors, permission denials and wrapped commands that failed count for nothing."""
    cwd = session.get("cwd") or ""
    rows = {}

    def add(name, item, tokens, example):
        row = rows.setdefault(name, {"cost": name, "count": 0, "tokens": 0, "secs": 0.0, "examples": []})
        row["count"] += 1
        row["tokens"] += tokens
        row["secs"] += item.get("secs") or 0
        if example and example not in row["examples"] and len(row["examples"]) < top:
            row["examples"].append(example)

    inspected = []
    for item in events:
        if item.get("own_failure"):
            add(item["own_failure"], item, item["tokens"], item["kind"])
            continue
        if not LOCAL_KIND.match(item["kind"]) or not INSPECT_FILE.search(item["command"]) \
                or not invoked(item["kind"], item["command"]):
            continue
        words = re.split(r"<<|\||;|&&", SHELL_PREFIX.sub("", item["command"]))[0].split()
        path = next((p for p in map(lambda w: source(w, cwd), reversed(words)) if p), None)
        if path:
            inspected.append((item, path))
    position = {id(e): n for n, e in enumerate(events)}  # "i" counts requests; parallel calls share one
    for item, path in inspected:
        later = events[position[id(item)] + 1:]
        later = [e for e in later if not LOCAL_KIND.match(e["kind"]) and e["i"] != item["i"]]  # same message: chosen together
        redone = False
        for other in later:
            if other["kind"] == "view_image":
                target, ranged = other["args"].get("path") or "", False
            else:
                target, ranged = read_target(other)
            hit = source(target, cwd) if target else None
            if hit and not ranged and hit.resolve() == path.resolve():
                redone = True
                break
        raw = raw_cost(path)
        name = os.path.basename(str(path))
        if redone:
            add("redone_raw", item, item["tokens"], name)
        elif raw and item["tokens"] > raw:
            add("costlier_than_raw", item, item["tokens"] - raw, name)
        elif (item.get("secs") or 0) >= SLOW_SECS and raw < SLOW_RAW_TOKENS:
            add("slow_for_little", item, 0, f"{name} {round(item['secs'])}s")
    out = [{**row, "secs": round(row["secs"]), "fix": COST_FIX[row["cost"]]} for row in rows.values()]
    return sorted(out, key=lambda row: (-row["tokens"], -row["secs"]))


def net(totals, cost_rows, local_calls):
    """Tokens the local routes saved against what they lost, and the seconds lost. Time is not
    converted to tokens: a session that saved tokens but lost a minute or more is "mixed"."""
    saved = sum(row["saved"] for row in totals.values())
    lost = sum(row["tokens"] for row in cost_rows)
    secs = sum(row["secs"] for row in cost_rows)
    if not local_calls:
        verdict = "no_local_use"
    elif lost > saved:
        verdict = "net_negative"
    elif secs >= SLOW_SECS:
        verdict = "mixed"  # tokens saved, but the user waited a minute or more on failed or slow steps
    elif saved > lost:
        verdict = "net_positive"
    else:
        verdict = "no_measured_effect"
    return {"saved": saved, "lost": lost, "lost_secs": secs, "verdict": verdict}


# Windows by model id, only where a public report says so: Claude 5.x ids run at 1M as recorded, 4.x ids
# at 200K unless the id carries a [1m] suffix. An id not listed falls back to the peak.
MODEL_WINDOWS = ((re.compile(r"claude-(?:opus|sonnet|haiku|fable)-5(?:[.-]|$)"), 1_000_000),
                 (re.compile(r"claude-(?:opus|sonnet|haiku|fable)-4(?:[.-]|$)"), 200_000))
WINDOW_SUFFIX = re.compile(r"\[(\d+)([mk])\]", re.I)


def model_window(models):
    """The window the session's model id states or is known for, else None."""
    found = set()
    for model in models:
        suffix = WINDOW_SUFFIX.search(model)
        if suffix:
            found.add(int(suffix.group(1)) * (1_000_000 if suffix.group(2).lower() == "m" else 1_000))
            continue
        for pattern, window in MODEL_WINDOWS:
            if pattern.search(model):
                found.add(window)
    return max(found) if found else None


MIN_WINDOW = 8_000
SETTING_SIZE = re.compile(r"^(\d+(?:\.\d+)?)\s*([km])?$", re.I)


def parse_size(text):
    """A token count: 200000, 200k, 1m, 258400. None when it is not a size of at least MIN_WINDOW."""
    match = SETTING_SIZE.match((text or "").strip())
    if not match:
        return None
    value = float(match.group(1)) * {None: 1, "k": 1_000, "m": 1_000_000}[
        match.group(2).lower() if match.group(2) else None]
    return int(value) if value >= MIN_WINDOW else None


def context_window(session):
    """(window, source): recorded (Codex model_context_window), declared (AGENTIC_CONTEXT_WINDOW, for logs
    that record none), model (the model id), else peak (inferred: the smallest known window the peak fits).
    The recorded window wins: a retro of an older session must not use today's setting."""
    if session.get("window"):
        return session["window"], "recorded"
    declared = os.environ.get("AGENTIC_CONTEXT_WINDOW") or user_setting("AGENTIC_CONTEXT_WINDOW")
    if declared:
        size = parse_size(declared)
        if size:
            return size, "declared"
        print(f"agentic-usage: ignoring AGENTIC_CONTEXT_WINDOW={declared!r}: use a size like 200000, 200k or 1m",
              file=sys.stderr)
    known = model_window(session.get("models", ()))
    if known:
        return known, "model"
    peak = session["peak"]
    return next((window for window in CONTEXT_WINDOWS if peak <= window), CONTEXT_WINDOWS[-1]), "peak"


READ_ONLY = re.compile(r"^\s*(?:rg|grep|egrep|fgrep|ls|find|fd|tree)\b")
QUOTED_PATH = re.compile(r"""(?:"(/[^"]+)"|'(/[^']+)')""")
CD_COMMAND = re.compile(r"""(?:^|[;&|(]\s*)cd\s+(?:"([^"]+)"|'([^']+)'|([^\s;&|]+))""")
PACKAGE_MARKERS = ("package.json", "pyproject.toml", "Cargo.toml", "go.mod", "setup.py", "build.gradle",
                   "build.gradle.kts")
LOOKBACK_SHARE = 0.10


def shell_words(command):
    try:
        return shlex.split(command)
    except ValueError:
        return command.split()


PATCH_FILE = re.compile(r"^\*\*\* (?:Update|Add|Delete) File: (\S+)", re.M)


def named_paths(item, base=None):
    """Paths a call names: path arguments and patch headers (relative ones joined to base, the working
    folder), quoted paths, then bare absolute paths."""
    def full(path):
        path = os.path.expanduser(path)
        return path if path.startswith("/") else os.path.normpath(os.path.join(base, path)) if base else None
    named = [v for k, v in item["args"].items() if k in PATH_ARGS and isinstance(v, str) and v]
    found = [p for p in map(full, named + list(item["args"].get("patch_files") or ())) if p]
    command = HEREDOC.sub("", item["command"] or "")
    found += [a or b for a, b in QUOTED_PATH.findall(command)]
    found += ABSOLUTE_PATH.findall(QUOTED_PATH.sub(" ", command))[:8]
    return list(dict.fromkeys(found))


def is_read_only(item):
    return item["tool"] in ("Grep", "Glob", "LS") or bool(READ_ONLY.match(item["command"] or ""))


def ancestor_with(path, markers, stop=None):
    folder = os.path.normpath(path)
    while True:
        if any(os.path.exists(os.path.join(folder, m)) for m in markers):
            return folder
        parent = os.path.dirname(folder)
        if parent == folder or folder == stop:
            return None
        folder = parent


UNRESOLVED_PATH = re.compile(r"[$`|*?]")
TEMP_ROOTS = ("/tmp", "/private/tmp", "/var/folders", "/private/var/folders")
AGENT_STATE = (".claude", ".codex", ".grok", ".gemini", "Library/Application Support/Claude")


def scratch_place(path):
    """Harness scratch, temp output and agent state: where an agent keeps notes, not where the work is."""
    home = os.path.expanduser("~")
    roots = TEMP_ROOTS + tuple(os.path.join(home, d) for d in AGENT_STATE)
    return any(path == r or path.startswith(r + "/") for r in roots)


def usable_place(path):
    """A path that says where the work is: resolved, and not scratch unless it is inside a repo."""
    return not UNRESOLVED_PATH.search(path) and not (scratch_place(path) and not ancestor_with(path, (".git",)))


def event_places(events, session_cwd=None):
    """Per tool call that works somewhere: request, git root, package folder, topic folder, cwd, branch."""
    places = []
    cwd = None
    session_cwd = session_cwd or next((e.get("cwd") for e in events if e.get("cwd")), None)
    for item in events:
        command = HEREDOC.sub("", item["command"] or "")
        moved = CD_COMMAND.search(command)
        if moved:
            target = os.path.expanduser(next(g for g in moved.groups() if g))
            cwd = os.path.normpath(target if target.startswith("/") else os.path.join(cwd or session_cwd or "/", target))
        if item.get("cwd") and item["cwd"] != session_cwd:
            cwd = item["cwd"]
        paths = [p for p in named_paths(item, cwd or session_cwd) if usable_place(p)]
        if is_read_only(item):
            paths = []
        known_cwd = cwd if cwd and usable_place(cwd) else None
        anchor = next(iter(paths), None)
        if not anchor and known_cwd and not item.get("cwd_is_session"):
            anchor = known_cwd
        root = ancestor_with(anchor, (".git",)) if anchor and anchor.startswith("/") else None
        if not anchor or not anchor.startswith("/"):
            if item.get("branch") in (None, "", "HEAD"):
                continue
            anchor, paths = "", []
        branch = item.get("branch") if item.get("branch") not in (None, "", "HEAD") else None
        if not root:
            files = [p for p in paths if os.path.splitext(p)[1]]
            places.append({"i": item["i"], "root": None, "branch": branch,
                           "topic": os.path.dirname(os.path.normpath(files[0])) if files else None})
            continue
        package = ancestor_with(anchor, PACKAGE_MARKERS, stop=root)
        files = [p for p in paths if os.path.splitext(p)[1]]
        places.append({"i": item["i"], "root": root, "package": package if package != root else None,
                       "topic": os.path.dirname(os.path.normpath(files[0])) if files else None,
                       "cwd": known_cwd if known_cwd and known_cwd.startswith(root) and known_cwd != root else None,
                       "branch": branch})
    return places


def phase_change(labels):
    """The latest start after which the calls are in labels the earlier work never used, allowing
    look-backs of up to LOOKBACK_SHARE of the later calls. labels: [(request, label)]. One pass each way.

    later_first[j] = the smallest first-occurrence index among labels[j:]; it never decreases with j, so
    the starts whose later calls are all new (later_first[start] >= start) form a suffix of starts."""
    n = len(labels)
    if n < 2 * PHASE_MIN_EVENTS:
        return None
    first = {}
    for index, (_, label) in enumerate(labels):
        first.setdefault(label, index)
    later_first = [n] * (n + 1)
    for j in range(n - 1, -1, -1):
        later_first[j] = min(later_first[j + 1], first[labels[j][1]])
    for start in range(n - PHASE_MIN_EVENTS, PHASE_MIN_EVENTS - 1, -1):
        if later_first[start] >= start:
            before = labels[start - 1][1]
            return {"request": labels[start][0], "from": os.path.basename(before),
                    "to": os.path.basename(labels[start][1])}
    return None


def phase_change_tolerant(labels):
    """phase_change, and when a strict split finds nothing, again with the look-backs removed: calls to a
    label of the earlier work that reappear inside a later run of another label, if they are at most
    LOOKBACK_SHARE of the calls after the switch."""
    found = phase_change(labels)
    if found or len(labels) < 2 * PHASE_MIN_EVENTS:
        return found
    names = [label for _, label in labels]
    for start in range(len(labels) - PHASE_MIN_EVENTS, PHASE_MIN_EVENTS - 1, -1):
        earlier = set(names[:start])
        later = names[start:]
        if names[start] in earlier:
            continue
        old_calls = sum(1 for label in later if label in earlier)
        if old_calls and old_calls <= LOOKBACK_SHARE * len(later):
            kept = labels[:start] + [pair for pair in labels[start:] if pair[1] not in earlier]
            found = phase_change(kept)
            if found:
                return found
    return None


def areas_of(places, key):
    return [(p["i"], p[key]) for p in places if p.get(key)]


def restart_advice(session, events):
    """Stay, /compact or start fresh, with the tokens per request each way. Restart when the work
    changes or the context passes the quality ceiling, not at a request count."""
    sizes = [size for size in session.get("contexts", []) if size]
    now = sizes[-1] if sizes else None
    baseline = min(sizes[:BASELINE_REQUESTS]) if sizes else None
    window, window_source = context_window(session)
    ceiling = int(window * QUALITY_SHARE)
    fresh = baseline + FRESH_SEED_TOKENS if baseline else None
    saving = now - fresh if now is not None else None
    places = event_places(events, session.get("cwd") or None)
    phase = None
    for kind in ("repo", "package", "branch", "cwd", "topic"):
        key = "root" if kind == "repo" else kind
        switched = phase_change_tolerant(areas_of(places, key))
        if switched and (phase is None or switched["request"] > phase["request"]):
            phase = {**switched, "kind": kind}
    resolved = any(p.get("root") or p.get("topic") or p.get("branch") for p in places)
    phase_check = "ok" if resolved else "unavailable"
    advice = {"move": "stay", "reason": "", "window": window, "window_source": window_source, "ceiling": ceiling, "context_now": now,
              "restart_estimate": fresh, "saving_per_request": saving,
              "from": None, "to": None, "request": None, "phase_check": phase_check}
    if phase and saving is not None and saving >= MIN_RESTART_SAVING:
        advice.update(phase, move="fresh",
                      reason=(f"unrelated work: {phase['kind'] + ' ' if phase['kind'] != 'repo' else ''}"
                              f"{phase['from']} to {phase['to']} at request {phase['request']}"))
    elif now is not None and now >= ceiling:
        advice.update(move="compact", reason=f"context {now:,} is past {QUALITY_SHARE:.0%} of a {window:,} window")
    if phase and advice["move"] == "stay":
        advice.update({k: phase[k] for k in ("from", "to", "request")})
        where = f"unrelated work: {phase['kind']} {phase['from']} to {phase['to']} at request {phase['request']}"
        if saving is None:
            advice["phase_unpriced"] = True
            advice["reason"] = where + "; the saving is unknown, no context sizes recorded"
        else:
            advice["reason"] = where + f"; a fresh start saves only {max(saving, 0):,} tokens per request"
    return advice


def costly_check(session, restart, reread_total):
    """A costly session that context_restart left alone: a big context on a window large enough that
    the quality ceiling is far away, so only the cost argues for a fresh start."""
    declared = os.environ.get("AGENTIC_COSTLY_PEAK") or user_setting("AGENTIC_COSTLY_PEAK")
    threshold = int(declared) if declared and declared.isdigit() and int(declared) > 0 else COSTLY_PEAK
    peak = session["peak"]
    return {"flagged": restart["move"] == "stay" and peak > threshold, "peak": peak, "threshold": threshold,
            "reread_total": reread_total, "saving_per_request": restart["saving_per_request"]}


def costly_text(costly):
    saving = (f"a fresh start saves about {costly['saving_per_request']:,} tokens per request"
              if costly["saving_per_request"] is not None else "the per-request saving is unknown")
    return (f"Costly, consider a fresh session: peak context {costly['peak']:,} is above {costly['threshold']:,}; "
            f"re-read ~{costly['reread_total'] / 1e6:.1f}M tokens; {saving}. Write the handoff (local-compact) "
            "and start fresh when the work allows.")


def restart_text(restart):
    cost = ""
    if restart["context_now"] is not None:
        cost = (f" Each request re-sends {restart['context_now']:,} tokens now against about "
                f"{restart['restart_estimate']:,} after a fresh start.")
    if restart.get("phase_unpriced"):
        return ("The work changed, and this log records no context sizes, so the cost of the old context is "
                "unknown: if it is large, write the handoff (local-compact) and start a fresh session.")
    if restart["move"] == "fresh":
        return ("The work changed but the old context rides along: write the handoff (local-compact) and "
                "start a fresh session." + cost)
    return "One task has outgrown the quality ceiling: /compact, or write the handoff and start fresh." + cost


# About the session's length, which a sub-agent does not choose.
SESSION_ADVICE = {"context_restart", "costly_session"}


def retro(session, top=3, helpers=(), possible=()):
    events = session["events"]
    findings, flagged = {}, set()

    def add(name, item, example):
        entry = findings.setdefault(name, {"count": 0, "tokens": 0, "reread": 0, "examples": []})
        entry["count"] += 1
        entry["tokens"] += item["tokens"]
        entry["reread"] += item["reread"]
        flagged.add(id(item))
        if example and example not in entry["examples"] and len(entry["examples"]) < top:
            entry["examples"].append(example)

    reads = {}
    commands = {}
    for item in events:
        if masked_gate(item["command"]):
            add("masked_gate", item, item["kind"])
        if item["kind"].startswith("agentic-"):
            continue
        path, ranged = read_target(item)
        if path:
            reads.setdefault(path, []).append(item)
            if not ranged and item["tokens"] >= 1500 and os.path.basename(path) not in INSTRUCTIONS:
                add("whole_file_reads", item, os.path.basename(path))
        if runs_test_or_build(item["command"]) and item["tokens"] >= 800:
            add("raw_test_build", item, item["kind"])
        if item["tokens"] >= 5000:
            add("large_outputs", item, item["kind"])
        if (item["tool"] in WEB_TOOLS or item["kind"] in WEB_TOOLS) and item["tokens"] >= 3000:
            add("web_pages", item, item["kind"])
        if item["kind"] in ("ls", "find", "tree") and item["tokens"] >= 1500:
            add("listings", item, item["kind"])
        if item["denied"]:
            add("sandbox_denials", item, item["kind"])
        if item["command"]:
            commands.setdefault(" ".join(item["command"].split()), []).append(item)
    for path, items in reads.items():
        if len(items) >= 3:
            for item in items[1:]:
                add("repeated_reads", item, f"{os.path.basename(path)} x{len(items)}")
    for command, items in commands.items():
        if len(items) >= 3:
            for item in items[1:]:
                add("retries", item, f"{items[0]['kind']} x{len(items)}")
    developing = os.path.isfile(os.path.join(session.get("cwd") or "", "bin/media_video.py"))
    media_findings(events, add, developing)
    for name in ("sandbox_denials", "timeouts"):
        if name in findings and findings[name]["count"] < 2:
            del findings[name]
    total = sum(e["reread"] for e in events) or 1
    restart = restart_advice(session, events)
    rows = [{"finding": name, **data, "share": round(data["reread"] / total, 4), "advice": ADVICE[name]}
            for name, data in sorted(findings.items(), key=lambda kv: -kv[1]["reread"])]
    if restart["move"] != "stay" or restart.get("phase_unpriced"):
        rows.insert(0, {"finding": "context_restart", "count": 1, "tokens": restart["context_now"] or 0,
                        "reread": 0, "share": None, "examples": [restart["reason"]],
                        "advice": restart_text(restart)})
    turns = retro_ledger.requests_by_turn(session)
    for row in retro_ledger.session_findings(session, helpers, turns, top, possible):
        flagged.update(row.pop("events"))
        rows.append({**row, "share": round(row["reread"] / total, 4) if row["reread"] else None,
                     "advice": retro_ledger.ADVICE[row["finding"]]})
    for row in rows:
        row.setdefault("certainty", "measured")
        row.setdefault("cost", row["reread"] or None)
    # Largest cost first; a correction by the user has no size and still matters most.
    rows.sort(key=lambda row: (row["finding"] not in ("owner_corrections", "possible_corrections", "context_restart"), -(row["cost"] or 0)))
    costly = costly_check(session, restart, total)
    if costly["flagged"]:
        rows.insert(0, {"finding": "costly_session", "count": 1, "tokens": costly["peak"], "reread": total,
                        "share": None, "examples": [f"peak context {costly['peak']:,}"],
                        "certainty": "measured", "cost": None,
                        "advice": costly_text(costly)})
    inside = {}
    for found in (f for h in helpers for f in h.get("findings", ())):
        if found["finding"] not in SESSION_ADVICE:
            inside[found["finding"]] = inside.get(found["finding"], 0) + found["count"]
    local = {}
    for item in events:
        if LOCAL_KIND.match(item["kind"]) and invoked(item["kind"], item["command"]):
            local[item["kind"]] = local.get(item["kind"], 0) + 1
    raw_reads = sum(1 for items in reads.values() for _ in items)
    totals, cost_rows = savings(session, events, top), costs(session, events, top)
    return {"session": {k: session[k] for k in ("harness", "id", "start", "cwd", "requests", "peak")},
            "tool_calls": len(events), "reread_total": total, "reread_per_request":
            round(total / max(session["requests"], 1)), "findings": rows,
            "sub_agent_findings": inside, "above_fresh_start": retro_ledger.above_fresh_start(
                session, restart["restart_estimate"], restart["ceiling"]),
            "ledger": retro_ledger.ledger(session, helpers, turns, flagged),
            "restart": restart, "costly": costly, "local_tools": local, "raw_reads": raw_reads, "wins": wins(totals, top), "costs": cost_rows,
            "net": net(totals, cost_rows, sum(local.values()))}


FIELD_REPORT_TEMPLATE = """# Field reports

What agents found when using local-agent-tools in real sessions: misses, gaps, broken tools
and what would have helped. Written by the token-retro skill or by hand. Newest first.
Private to this machine: share an item upstream only after reviewing and removing project
details (`agentic-usage state` prints where this file lives). End a fixed `Broken:`/`Gap:`
line with `fixed: <commit>`; `scripts/improve.sh` counts lines without it as open.

Every entry says where it happened and how far a fix should reach, so a fix for one agent
or one repository is not forced on all of them. `agentic-usage where` prints the `Where:` line.
Scope: `all-agents` (shared rules or the tools; use it once two harnesses show the same
problem), `<harness>-only` (that agent's own file: CLAUDE.md, Codex AGENTS.md, GEMINI.md, Grok
rules), `<project kind>-only` (that repository's AGENTS.md, docs or scripts). A working repo is
named only by a generic kind (`agentic-usage where --kind "an Android exploration launcher"`),
never by its name, path or branch.

Template (keep each entry under ~12 lines):

```
## YYYY-MM-DD — <harness> — <generic project kind, never its name>: <one-line task>
Where: <the line agentic-usage where prints: an improvement repo's name, ~/path and branch, or a working repo's generic kind> · <harness>.
Scope: <all-agents | harness-only | project-kind-only> — <why: which harnesses or projects showed it>.
Measured: requests N, peak context N, re-read/request N (agentic-usage retro).
Missed: <rule or tool that applied but was not used, and why>.
Broken: <tool, exact command, what it returned, what was expected>.
Gap: <task with no local tool; concrete case; proposed command or recipe>.
Process: <the question or check that would have saved the biggest cost>.
Would have helped: <one line from the agent's perspective>.
```
"""
IMPROVEMENTS_HEADER = "date\tcommit\tscore_tokens\tcorrect\tstatus\tdescription\n"
INSTINCTS_TEMPLATE = """# Instincts

Habits agents learned from real sessions on this machine: a trigger, what to do instead, and
the evidence. Written by the token-retro skill (step 3) or by hand. A candidate becomes
`accepted` only after it helped in two separate sessions; delete ones that stop helping.

Template:

```
## <short name> (candidate | accepted, YYYY-MM-DD)
Trigger: <the moment it applies>
Action: <exact command or step>
Evidence: <retro numbers or the case that taught it>
```
"""
NOTES_README = """# local-agent-tools notes

What your AI agents learned while using local-agent-tools on this machine. Private: nothing
here is uploaded or committed by the tools. Any agent can read and append to these files.

- `field-reports.md`: tools that failed, were missing or could be better (token-retro writes it).
- `instincts.md`: habits worth keeping, with evidence.
- `improvements.tsv`: what each improvement pass kept or discarded (`scripts/improve.sh`).
- `retros.jsonl`: one line per session retro, for trends (`agentic-usage retro --save`).

Move it anywhere by setting `AGENTIC_STATE_DIR` (or a line in `~/.config/local-agent-tools/env`).
To help others, open an issue or PR with a reviewed, de-identified case from these notes.
"""


def user_setting(key):
    """KEY=VALUE from ~/.config/local-agent-tools/env (also sourced by the shell scripts)."""
    path = Path(os.environ.get("LOCAL_AGENT_TOOLS_ENV") or Path.home() / ".config/local-agent-tools/env").expanduser()
    try:
        for line in path.read_text().splitlines():
            name, sep, value = line.strip().removeprefix("export ").partition("=")
            if sep and name.strip() == key:
                return os.path.expandvars(value.strip().strip("'\""))
    except OSError:
        pass
    return None


def state_dir():
    """One visible, machine-local notes folder for everything agents record about using these
    tools (default ~/local-agent-tools-notes). Outside any checkout, so re-cloning never loses it
    and it can't slip into a commit."""
    base = os.environ.get("AGENTIC_STATE_DIR") or user_setting("AGENTIC_STATE_DIR")
    return Path(base or Path.home() / "local-agent-tools-notes").expanduser()


def state_paths(create=False):
    root = state_dir()
    paths = {"state_dir": root, "retros": retro_store(), "field_reports": root / "field-reports.md",
             "instincts": root / "instincts.md", "improvements": root / "improvements.tsv",
             "lessons": root / "lessons.json"}
    if create:
        root.mkdir(parents=True, exist_ok=True)
        for key, text in (("field_reports", FIELD_REPORT_TEMPLATE), ("instincts", INSTINCTS_TEMPLATE),
                          ("improvements", IMPROVEMENTS_HEADER)):
            if not paths[key].exists():
                paths[key].write_text(text)
        if not (root / "README.md").exists():
            (root / "README.md").write_text(NOTES_README)
    return {k: str(v) for k, v in paths.items()}


def current_harness():
    """The agent running this command, from the variables each harness sets; '' when unknown."""
    for name, variables in (("claude", ("CLAUDECODE",)), ("codex", ("CODEX_THREAD_ID", "CODEX_SANDBOX")),
                            ("gemini", ("GEMINI_CLI",))):
        if any(os.environ.get(v) for v in variables):
            return name
    return ""


GENERIC_KIND = "<generic project kind>"


def improvement_roots():
    """Checkouts whose name and path may appear in the notes: this tool's own repo plus the paths
    in AGENTIC_IMPROVEMENT_REPOS (':'-separated; environment or ~/.config/local-agent-tools/env),
    such as your shared rules and skills. Every other checkout counts as a working repo."""
    listed = os.environ.get("AGENTIC_IMPROVEMENT_REPOS") or user_setting("AGENTIC_IMPROVEMENT_REPOS") or ""
    here = Path(__file__).resolve().parents[1]
    roots = [here]
    try:  # an installed copy runs from the runtime folder; install writes the checkout path here
        roots += [Path(line.strip()) for line in (here / "source-repo").read_text().splitlines() if line.strip()]
    except OSError:
        pass
    roots += [Path(p).expanduser() for p in listed.split(":") if p]
    found = set()
    for root in roots:
        try:
            found.add(root.resolve())
        except OSError:
            pass
    return found


def where(path=None, harness=None, kind=None):
    """Where a field report or fix happened. An improvement repo gets its name, home-relative path
    and branch; any other folder is a working repo and gets only a generic kind, because its
    name, path and branch can identify the product. The remote is never read: it names the owner."""
    folder = Path(path or os.getcwd()).expanduser().resolve()

    def git(*args):
        try:
            done = subprocess.run(["git", "-C", str(folder), *args], capture_output=True, text=True, timeout=10)
        except (OSError, subprocess.SubprocessError):
            return ""
        return done.stdout.strip() if done.returncode == 0 else ""

    top = git("rev-parse", "--show-toplevel")
    harness = harness or current_harness()
    root = Path(top).resolve() if top else None
    roots = improvement_roots()
    if root is None:  # not a checkout: an improvement folder (such as a skills folder) is named by itself
        root = next((r for r in sorted(roots, key=lambda r: len(r.parts), reverse=True)
                     if folder == r or r in folder.parents), None)
    if root is None or not any(root == r or r in root.parents for r in roots):
        return {"improvement": False, "kind": kind or GENERIC_KIND, "repo": "", "path": "", "subdir": "",
                "branch": "", "harness": harness}
    home = Path.home().resolve()

    def short(item):
        try:
            return "~/" + str(item.relative_to(home)) if item != home else "~"
        except ValueError:
            return str(item)

    sub = str(folder.relative_to(root)) if folder != root else ""
    return {"improvement": True, "kind": "", "repo": root.name, "path": short(root), "subdir": sub,
            "branch": git("branch", "--show-current") or git("rev-parse", "--short", "HEAD"),
            "harness": harness}


def where_line(info):
    if not info["improvement"]:
        return "Where: " + " · ".join([info["kind"], info["harness"] or "<harness>"])
    parts = [info["repo"], info["path"] + (f" (in {info['subdir']})" if info["subdir"] else "")]
    if info["branch"]:
        parts.append(f"branch {info['branch']}")
    parts.append(info["harness"] or "<harness>")
    return "Where: " + " · ".join(parts)


# Findings whose lesson depends on what happened; the agent words it with `lessons --add`.
NOT_LESSONS = {"owner_corrections", "possible_corrections"}
# Advice that quotes the session's own numbers; the lesson must hold for the next one too.
SESSION_KEY = 13  # a time-ordered id differs only after its first 12 digits (Codex, Grok)
START_FRESH = "When the goal is met or the work changes, write the handoff (local-compact) and start a fresh session."
LESSON_TEXT = {"context_restart": START_FRESH, "costly_session": START_FRESH}


def local_model():
    """Ask the local model that is already running, on this machine only. Raises when there is none."""
    import llm_client
    url = llm_client.base_url()
    if not llm_client.is_loopback(url):
        raise ValueError("the configured model server is not on this machine")
    if not llm_client.served_models(url):
        raise ValueError("no local model server is running")
    model = llm_client.pick_model()

    def ask(prompt):
        return llm_client.chat([{"role": "user", "content": prompt}], model, url=url, max_tokens=300,
                               allow_remote=False)["text"]
    return ask


def learn(session, report, names):
    """Record confirmed findings, and count this session as clean for the lessons it did not repeat."""
    advice, name_of = {f["finding"]: f["advice"] for f in report["findings"]}, session["id"][:SESSION_KEY]
    with retro_lessons.changing(state_paths()["lessons"]) as lessons:
        for name in names:
            first = LESSON_TEXT.get(name) or re.split(r"(?<=[.!])\s+(?=[A-Z])", advice[name], maxsplit=1)[0]
            state = retro_lessons.record(lessons, name, first, name_of, session["harness"], session["start"])
            step = retro_lessons.next_step(lessons[name])
            print(f"lesson {state}: {name}" + (f" ({step})" if step else ""))
        checked = {*ADVICE, *retro_ledger.ADVICE} - NOT_LESSONS - retro_ledger.unseen_findings(session)
        retro_lessons.note_clean(lessons, name_of, session["start"], session["requests"],
                                 {*advice, *report["sub_agent_findings"]}, checked)


def lessons_command(args, parser):
    path = state_paths()["lessons"]
    try:
        if args.add:
            if not args.do or not re.fullmatch(r"[a-z0-9][a-z0-9_-]{2,59}", args.add):
                parser.error("--add needs a short name in lower case (stop-at-the-goal) and --do TEXT")
            if str(Path.home()) in args.do or len(args.do) > 300:
                parser.error("--do is one sentence of up to 300 characters, without personal paths")
            if not args.session:
                parser.error("--add needs --session ID, so that one session is never counted twice")
            same = [s for s in tool_sessions(args) if s["id"].startswith(args.session)]
            if len({s["id"] for s in same}) > 1:
                parser.error(f"several sessions start with {args.session}: give more of the id")
            seen = same[0] if same else {"id": args.session, "start": "", "harness": current_harness()}
            with retro_lessons.changing(path) as lessons:
                like = None if args.add in lessons or args.new else retro_lessons.same_lesson(lessons, args.do)
                if like:
                    print(f"not added: {like} may already say this: {lessons[like]['do']}\n"
                          f"The same mistake: repeat with --add {like}. Another one: add --new.")
                    return 1
                state = retro_lessons.record(lessons, args.add, args.do, seen["id"][:SESSION_KEY],
                                             args.harness if args.harness != "all" else seen["harness"], seen["start"])
                step = retro_lessons.next_step(lessons[args.add])
            print(f"lesson {state}: {args.add}" + (f" ({step})" if step else ""))
        elif args.guard or args.drop:
            key = args.drop or args.guard[0]
            with retro_lessons.changing(path) as lessons:
                if key not in lessons:
                    parser.error(f"no lesson named {key}")
                if args.drop:
                    del lessons[key]
                else:
                    lessons[key]["guard"] = args.guard[1]
            print(f"lesson {'dropped' if args.drop else 'guarded'}: {key}")
        else:
            lessons = retro_lessons.load(path)
            print(json.dumps(lessons, indent=2, ensure_ascii=False) if args.json else "\n".join(retro_lessons.lines(lessons)))
    except (OSError, ValueError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    return 0


def retro_store():
    override = os.environ.get("AGENTIC_USAGE_DIR") or user_setting("AGENTIC_USAGE_DIR")
    return (Path(override).expanduser() if override else state_dir()) / "retros.jsonl"


def print_retro(report, previous):
    s = report["session"]
    print(f"{s['harness']} session {s['id'][:SESSION_KEY]} {s['start'][:16]} {s['cwd']}")
    print(f"requests={s['requests']} peak_context={s['peak']:,} tool_calls={report['tool_calls']} "
          f"re-read≈{report['reread_total'] / 1e6:.1f}M ({report['reread_per_request']:,}/request)")
    for line in retro_ledger.ledger_lines(report["ledger"]):
        print(line)
    r = report["restart"]
    if r["context_now"] is not None:
        print(f"context {r['context_now']:,} now, about {r['restart_estimate']:,} after a fresh start; "
              f"quality ceiling {r['ceiling']:,} ({r['window']:,} window): {r['move']}")
        if report["above_fresh_start"]:
            print(f"requests past that ceiling sent {retro_ledger.short(report['above_fresh_start'])} more than "
                  "from a fresh start (upper bound, mostly cached)")
    if previous:
        print(f"previous retro {previous['date'][:10]}: {previous['reread_per_request']:,}/request, "
              f"{previous['findings']} findings")
    if not report["findings"]:
        print("No avoidable-cost patterns found.")
    else:
        print("findings, largest first (check = may be needed work; costs overlap):")
    for row in report["findings"]:
        cost = f", ~{retro_ledger.short(row['cost'])} tokens" if row.get("cost") else ""
        cost += f", {retro_ledger.minutes(row['secs'])}" if row.get("secs") else ""
        examples = ", ".join(row["examples"])
        check = " (check)" if row["certainty"] == "check" else ""
        print(f"- {row['finding']}: {row['count']}x{cost}{check} [{examples}]")
        print(f"  fix: {row['advice']}")
    if report["sub_agent_findings"]:
        print("inside sub-agents: " + ", ".join(f"{k} {v}x" for k, v in sorted(report["sub_agent_findings"].items())))
    if report["wins"]:
        print("worked well (measured against the raw route; keep doing):")
    for row in report["wins"]:
        print(f"+ {row['win']}: {row['count']}x, ~{row['saved']:,} tokens kept out of context "
              f"[{', '.join(row['examples'])}]")
        print(f"  keep: {row['keep']}")
    if report["costs"]:
        print("cost the session (measured; only the tool's own failures and redone or slower steps):")
    for row in report["costs"]:
        spent = ", ".join(x for x in (f"~{row['tokens']:,} tokens" if row["tokens"] else "",
                                      f"{row['secs']}s" if row["secs"] else "") if x) or "no measured size"
        print(f"- {row['cost']}: {row['count']}x, {spent} [{', '.join(row['examples'])}]")
        print(f"  fix: {row['fix']}")
    n = report["net"]
    if n["verdict"] != "no_local_use":
        print(f"local tools net: ~{n['saved']:,} tokens saved, ~{n['lost']:,} lost, {n['lost_secs']}s lost "
              f"-> {n['verdict'].replace('_', ' ')}")
    used = ", ".join(f"{k} {v}" for k, v in sorted(report["local_tools"].items())) or "none"
    print(f"local tools used: {used}; raw file reads: {report['raw_reads']}")


def select(sessions, since=None, cwd=None):
    for session in sessions:
        if since and session["start"][:10] < since:
            continue
        if cwd and not (session["cwd"] == cwd or session["cwd"].startswith(cwd.rstrip("/") + "/")):
            continue
        yield session


def summarize(sessions):
    groups = {}
    for session in sessions:
        groups.setdefault(session["harness"], []).append(session)
    result = {}
    for harness, items in sorted(groups.items()):
        result[harness] = {"sessions": len(items)}
        for metric in METRICS:
            values = [item[metric] for item in items]
            result[harness][metric] = {"total": sum(values), "median": statistics.median(values)}
    return result


TRIVIAL = {"ls", "cat", "cd", "pwd", "echo", "true", "sleep", "which", "git status", "git diff",
           "git log", "git add", "git commit", "rg", "grep", "sed", "head", "tail", "wc", "find",
           "Read", "Edit", "Write", "Glob", "Grep", "TodoWrite", "unknown", "read_file",
           "search_replace", "list_dir", "write_file", "apply_patch", "edit_file", "update_plan",
           "nl", "jq", "printf", "write_stdin", "ToolSearch", "send_message", "ps", "mkdir", "cp", "mv", "rm", "chmod", "touch", "diff", "sort"}
# Inline one-off scripts (heredocs, -c) and interpreters are how agents edit and probe; not jobs.
AD_HOC = re.compile(r"^\S*(?:python\d?(?:\.\d+)?|node|ruby|perl|bash|sh|zsh)$|<<|\s-c\s")


def shape(command):
    """A command with paths, quoted text and numbers abstracted, so repeats of one job match."""
    text = re.sub(r"'[^']*'|\"[^\"]*\"", "S", " ".join(command.split()))
    text = re.sub(r"(?:~|\.{0,2})?/[\w./@+-]+", "P", text)
    text = re.sub(r"\b\d+(?:\.\d+)?\b", "N", text)
    return " | ".join(" ".join(part.split()[:6]) for part in text.split("|"))[:160]


def repeats_report(args, cwd, min_sessions=2, min_calls=4, limit=10):
    """Shell jobs and 3-step tool sequences that keep recurring across sessions: script candidates."""
    singles, triples = {}, {}
    for session in tool_sessions(args, cwd):
        sid = f"{session['harness']}:{session['id']}"
        kinds = []
        for item in session["events"]:
            command = item["command"] or ""
            if item["kind"] in TRIVIAL or LOCAL_TOOLS.search(command) or AD_HOC.search(item["kind"]) \
                    or "<<" in command or re.search(r"\s-c\s", command):
                continue
            kinds.append(item["kind"])
            if item["command"]:
                row = singles.setdefault(shape(item["command"]), {"calls": 0, "sessions": set(),
                                                                  "reread": 0, "example": item["command"]})
                row["calls"] += 1
                row["sessions"].add(sid)
                row["reread"] += item["reread"]
        for triple in {tuple(kinds[i:i + 3]) for i in range(len(kinds) - 2) if len(set(kinds[i:i + 3])) > 1}:
            triples.setdefault(" -> ".join(triple), set()).add(sid)

    def rows(table):
        out = [{"pattern": k, "calls": v["calls"], "sessions": len(v["sessions"]), "reread": v["reread"],
                "example": v["example"][:200]} for k, v in table.items()
               if v["calls"] >= min_calls and len(v["sessions"]) >= min_sessions]
        return sorted(out, key=lambda r: (-r["sessions"], -r["reread"]))[:limit]
    sequences = sorted(({"sequence": k, "sessions": len(v)} for k, v in triples.items()
                        if len(v) >= max(3, min_sessions)), key=lambda r: -r["sessions"])[:limit]
    return {"commands": rows(singles), "sequences": sequences,
            "advice": "Each recurring job is a candidate for a project script or an agentic-* command; "
                      "record the best one in your field reports (path: agentic-usage state)."}



# --- secrets: keys that went to a model -------------------------------------------------------------------------
CLOUD_MODELS = re.compile(r"^(?:claude|anthropic|gpt|chatgpt|o[1-9]|codex|grok|gemini|xai)", re.I)
LOCAL_MODELS = re.compile(r"(?:^mlx|gguf|\d-?bit|qwen|llama|gemma|gpt-oss|holo\d|inkling)", re.I)  # open weights people run locally
LOCAL_PROVIDERS = {"ollama", "lmstudio", "oss"}


def sent_to(models, provider=None):
    """Where a session's text went. A custom provider or a model name we do not know is never called local: the log
    does not say where that server runs, and hosted services serve open-weight models too."""
    if provider and not isinstance(provider, str):
        return "unrecognized model"
    if provider:
        return ("local model" if provider.lower() in LOCAL_PROVIDERS else
                "cloud model" if provider.lower() == "openai" else "unrecognized model")
    if any(not isinstance(m, str) for m in models):
        return "unrecognized model"
    if not models or any(CLOUD_MODELS.match(m) for m in models):
        return "cloud model"
    return "likely local model" if all(LOCAL_MODELS.search(m) for m in models) else "unrecognized model"


def secret_rules():
    """Item 1's key patterns plus private keys, from agentic_leaks (one source of truth)."""
    here = str(Path(__file__).resolve().parent)
    if here not in sys.path:
        sys.path.insert(0, here)
    import agentic_leaks
    # A key header alone is common in docs and tool output (both real-log private-key hits on the owner's Mac were
    # headers only), so here a private key needs at least 40 characters of its base64 body after the header.
    body = agentic_leaks.PATTERNS["private key"] + r"(?:\s|\\n)*[A-Za-z0-9+/=]{40}"
    return [("token", re.compile(agentic_leaks.PATTERNS["token"])), ("private key", re.compile(body))]


def strings(value):
    """Every string inside a message part, skipping inline images and documents (base64 is not text)."""
    if isinstance(value, str):
        yield value
    elif isinstance(value, list):
        for item in value:
            yield from strings(item)
    elif isinstance(value, dict) and value.get("type") not in ("image", "document", "input_image"):
        for item in value.values():
            yield from strings(item)


def sent_parts(harness, item):
    """(where, value) pairs of what this log line sent to the model; nothing for bookkeeping lines."""
    if harness == "claude":
        if item.get("type") not in ("user", "assistant"):
            return []
        message = item.get("message") if isinstance(item.get("message"), dict) else {}
        content = message.get("content")  # toolUseResult and snapshots are local copies: not read
        role = "user" if item["type"] == "user" else "assistant"
        if not isinstance(content, list):
            return [(role, content)]
        kinds = {"tool_use": "tool input", "tool_result": "tool result"}
        return [(kinds.get(b.get("type"), role) if isinstance(b, dict) else role, b) for b in content]
    if harness == "codex":
        payload = item.get("payload") if isinstance(item.get("payload"), dict) else {}
        kind = payload.get("type") if item.get("type") == "response_item" else None
        if kind == "message":
            return [(payload.get("role") or "message", payload.get("content"))]
        if kind in ("custom_tool_call", "function_call", "local_shell_call"):
            return [("tool input", payload.get("input") or payload.get("arguments") or payload.get("action"))]
        if kind in ("custom_tool_call_output", "function_call_output"):
            return [("tool result", payload.get("output"))]
        return []
    if item.get("type") == "tool_result":  # grok chat_history.jsonl
        return [("tool result", item.get("content"))]
    if item.get("type") in ("user", "assistant"):
        return [(item["type"], item.get("content")), ("tool input", item.get("tool_calls"))]
    return []


def secret_files(args):
    sources = (("claude", args.claude_dir, "*.jsonl", True), ("codex", args.codex_dir, "*.jsonl", True),
               ("grok", args.grok_dir, "*/*/chat_history.jsonl", False))
    for harness, directory, pattern, deep in sources:
        if args.harness in (harness, "all") and directory.is_dir():
            for path in sorted(directory.rglob(pattern) if deep else directory.glob(pattern)):
                yield harness, path


def scan_secrets(args, cwd=None):
    rules, findings, scanned = secret_rules(), [], 0
    for harness, path in secret_files(args):
        try:  # a file last written before --since cannot hold a session that started after it
            if args.since and datetime.fromtimestamp(path.stat().st_mtime).strftime("%Y-%m-%d") < args.since:
                continue
        except OSError:
            continue
        meta = {"id": path.parent.name if harness == "grok" else path.stem, "start": "", "cwd": "",
                "models": set()}
        if harness == "grok":
            meta["cwd"] = unquote(path.parent.parent.name)
        hits = []
        try:
            stream = path.open(encoding="utf-8", errors="replace")
        except OSError:
            continue
        with stream:
            for number, line in enumerate(stream, 1):
                try:
                    item = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(item, dict):
                    continue
                payload = item.get("payload") if isinstance(item.get("payload"), dict) else {}
                message = item.get("message") if isinstance(item.get("message"), dict) else {}
                if harness == "codex" and item.get("type") == "session_meta":
                    meta.update(id=payload.get("id") or meta["id"], start=payload.get("timestamp") or "",
                                cwd=payload.get("cwd") or "", provider=payload.get("model_provider"))
                model = message.get("model") or (payload.get("model") if item.get("type") == "turn_context" else None)
                if model:
                    meta["models"].add(model if isinstance(model, (str, int, float)) else 0)
                if harness == "claude":
                    meta["id"] = item.get("sessionId") or meta["id"]
                    if not meta["start"] and item.get("timestamp"):
                        meta.update(start=item["timestamp"], cwd=item.get("cwd") or "")
                for where, value in sent_parts(harness, item):
                    for text in strings(value):
                        for label, rx in rules:
                            if rx.search(text):
                                hits.append({"line": number, "where": where, "rule": label})
        if harness == "grok":
            try:
                meta["start"] = json.loads((path.parent / "summary.json").read_text()).get("created_at") or ""
            except (OSError, ValueError):
                pass
        scanned += 1
        if args.since and (meta["start"] or "")[:10] < args.since and meta["start"]:
            continue
        if cwd and not (meta["cwd"] == cwd or meta["cwd"].startswith(cwd.rstrip("/") + "/")):
            continue
        unique = {(h["line"], h["where"], h["rule"]) for h in hits}
        for line_no, where, rule in sorted(unique):
            findings.append({"harness": harness, "session": meta["id"], "date": (meta["start"] or "")[:10],
                             "file": str(path), "line": line_no, "where": where, "rule": rule,
                             "sent": sent_to(meta["models"], meta.get("provider"))})
    return {"since": args.since, "files_scanned": scanned, "findings": findings}


def secrets_text(result):
    found = result["findings"]
    sent = [f for f in found if f["sent"] == "cloud model"]
    if not found:
        return (f"No keys found in what {result['files_scanned']} session file(s) sent to a model"
                f"{' since ' + result['since'] if result['since'] else ''}.")
    unknown = sum(f["sent"] in ("unrecognized model", "likely local model") for f in found)
    lines = [f"{len(sent)} key(s) sent to a cloud model, {len(found) - len(sent) - unknown} to a local model"
             f"{f', {unknown} to a model whose location the log does not show (check where it runs)' if unknown else ''} "
             f"(since {result['since']}; {result['files_scanned']} session files):"]
    for f in found[:60]:
        lines.append(f"  {f['harness']} {f['session']} {f['date'] or '?'} {f['file']}:{f['line']} "
                     f"{f['where']}, {f['rule']}{'' if f['sent'] == 'cloud model' else ' (' + f['sent'] + ')'}")
    if len(found) > 60:
        lines.append(f"  ... {len(found) - 60} more (--json lists all)")
    lines.append("Rotate each key at its provider: it was in the model's context. The session file still holds it;"
                 " delete or redact the file if you keep these logs. Keys only, never values, are shown.")
    return "\n".join(lines)

def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    summary = commands.add_parser("summary", help="aggregate usage per harness")
    summary.add_argument("--since", help="earliest session start date, YYYY-MM-DD")
    summary.add_argument("--cwd", help="only sessions started in this directory or below")
    summary.add_argument("--harness", choices=HARNESSES, default="all")
    summary.add_argument("--sessions", type=int, default=0, metavar="N",
                         help="also list the N largest sessions by uncached input + output")
    summary.add_argument("--json", action="store_true", help="print JSON")
    tools = commands.add_parser("tools", help="rank tools and commands by estimated re-read input")
    tools.add_argument("--since", help="earliest session start date, YYYY-MM-DD")
    tools.add_argument("--cwd", help="only sessions started in this directory or below")
    tools.add_argument("--harness", choices=HARNESSES, default="all")
    tools.add_argument("--limit", type=int, default=15, help="rows shown (default 15)")
    tools.add_argument("--json", action="store_true", help="print JSON")
    rep = commands.add_parser("repeats", help="find jobs agents keep redoing by hand: script candidates")
    rep.add_argument("--since", help="earliest session start date, YYYY-MM-DD")
    rep.add_argument("--cwd", help="only sessions started in this directory or below")
    rep.add_argument("--harness", choices=HARNESSES, default="all")
    rep.add_argument("--json", action="store_true", help="print JSON")
    state = commands.add_parser("state", help="print (and create) the local folder for retros, "
                                "field reports and improvement logs")
    state.add_argument("--json", action="store_true")
    place = commands.add_parser("where", help="print the Where: line for a field report or fix-log entry")
    place.add_argument("path", nargs="?", help="working folder (default: the current one)")
    place.add_argument("--harness", help="agent name when it cannot be detected (claude, codex, grok, ...)")
    place.add_argument("--kind", help="generic description of a working repo, e.g. 'an Android exploration launcher'")
    place.add_argument("--json", action="store_true")
    review = commands.add_parser("retro", help="review one session for avoidable token cost")
    review.add_argument("--session", default="latest", help="latest (default), a session id or a log path")
    review.add_argument("--log", type=Path, metavar="FILE",
                        help="review a session of any other agent from a neutral JSONL log (docs/ALL-AGENTS.md)")
    review.add_argument("--cwd", help="pick the latest session started in this directory or below")
    review.add_argument("--harness", choices=HARNESSES, default="all")
    review.add_argument("--save", action="store_true",
                        help="append this retro to the machine-local history for trend comparison")
    review.add_argument("--json", action="store_true", help="print JSON")
    review.add_argument("--since", metavar="YYYY-MM-DD",
                        help="review the costliest sessions active since this day together")
    review.add_argument("--top", type=int, default=8, help="with --since: how many sessions (default 8)")
    review.add_argument("--ask-local", action="store_true",
                        help="let the running local model look for corrections the fixed phrases miss (never starts one)")
    review.add_argument("--packet", metavar="FILE", help="without a local model: write the same question to FILE for a "
                        "cheaper cloud model, only after the user said yes; nothing is sent")
    review.add_argument("--corrections", metavar="N,...", help="the message numbers that model answered with")
    review.add_argument("--learn", metavar="FINDING,...",
                        help="record these findings of this session as lessons, after you checked them")
    taught = commands.add_parser("lessons", help="the mistakes to avoid on this machine, each once; read at the start of work")
    taught.add_argument("--add", metavar="KEY", help="record a mistake the retro cannot see, as a short-name")
    taught.add_argument("--do", metavar="TEXT", help="with --add: what to do instead, one sentence naming the command or check")
    taught.add_argument("--session", help="with --add: the id of the session it happened in")
    taught.add_argument("--new", action="store_true", help="with --add: keep it although another lesson has much the same words")
    taught.add_argument("--harness", choices=HARNESSES, default="all", help="with --add: the agent whose session it is")
    taught.add_argument("--guard", nargs=2, metavar=("KEY", "TEXT"), help="name the hook, script or test that now stops it")
    taught.add_argument("--drop", metavar="KEY", help="remove a lesson that was wrong")
    taught.add_argument("--json", action="store_true", help="print every lesson")
    secrets = commands.add_parser("secrets", help="find API keys and private keys that sessions sent to a model")
    secrets.add_argument("--since", help="earliest session start date, YYYY-MM-DD (default: 30 days ago)")
    secrets.add_argument("--cwd", help="only sessions started in this directory or below")
    secrets.add_argument("--harness", choices=HARNESSES, default="all")
    secrets.add_argument("--json", action="store_true", help="print JSON")
    home = Path.home()
    for sub in (summary, tools, review, rep, secrets, taught):
        sub.add_argument("--claude-dir", type=Path, default=Path(
            os.environ.get("CLAUDE_CONFIG_DIR", home / ".claude")).expanduser() / "projects")
        sub.add_argument("--codex-dir", type=Path, default=Path(
            os.environ.get("CODEX_HOME", home / ".codex")).expanduser() / "sessions")
        sub.add_argument("--grok-dir", type=Path, default=Path(
            os.environ.get("GROK_HOME", home / ".grok")).expanduser() / "sessions")
        sub.add_argument("--gemini-dir", type=Path, default=Path(
            os.environ.get("GEMINI_CLI_HOME", home)).expanduser() / ".gemini/tmp")
    args = parser.parse_args(argv)
    args.since = getattr(args, "since", None)
    if args.command == "secrets" and not args.since:
        from datetime import timedelta
        args.since = (datetime.now() - timedelta(days=30)).strftime("%Y-%m-%d")
    if args.since:
        try:
            datetime.strptime(args.since, "%Y-%m-%d")
        except ValueError:
            parser.error("--since must be YYYY-MM-DD")
    cwd = str(Path(args.cwd).expanduser().resolve()) if getattr(args, "cwd", None) else None

    if args.command == "secrets":
        result = scan_secrets(args, cwd)
        print(json.dumps(result, indent=2) if args.json else secrets_text(result))
        return 1 if any(f["sent"] != "local model" for f in result["findings"]) else 0

    if args.command == "state":
        try:
            paths = state_paths(create=True)
        except OSError as error:
            print(f"error: cannot create state folder {state_dir()}: {error}; "
                  "set AGENTIC_STATE_DIR to a writable folder", file=sys.stderr)
            return 1
        print(json.dumps(paths, indent=2) if args.json else "\n".join(f"{k}: {v}" for k, v in paths.items()))
        return 0

    if args.command == "where":
        info = where(args.path, args.harness, args.kind)
        print(json.dumps(info, indent=2) if args.json else where_line(info))
        return 0

    if args.command == "lessons":
        return lessons_command(args, parser)

    if args.command == "retro" and args.since and args.session == "latest" and not args.log:
        if args.learn or args.save or args.ask_local or args.packet or args.corrections:
            parser.error("--learn, --save, --ask-local, --packet and --corrections work on one session: name it with --session")
        since, args.since = args.since, None  # a session that started earlier and is still in use counts
        known = list(tool_sessions(args, helpers=True))
        chosen = [s for s in known if s["events"] and not s["parent"] and in_folder(s, cwd)
                  and datetime.fromtimestamp(os.path.getmtime(s["path"])).strftime("%Y-%m-%d") >= since]
        result = retro_ledger.many_sessions([retro(s, helpers=helpers_of(s, known)) for s in chosen], max(args.top, 1))
        print(json.dumps(result, indent=2) if args.json else "\n".join(retro_ledger.many_lines(result)))
        return 0

    if args.command == "retro":
        args.since, helpers = None, []
        if args.log:
            chosen, helpers = log_session(args.log.expanduser())
            sessions = [chosen] if chosen["events"] else []
        else:
            known = list(tool_sessions(args, helpers=True))
            # A sub-agent's log is a part of its parent's session, never the latest one; ask for it by id.
            sessions = [s for s in known if s["events"] and in_folder(s, cwd)]
            if args.session != "latest":
                sessions = [s for s in sessions if args.session in (s["id"], s["path"])
                            or s["id"].startswith(args.session)]
            else:
                sessions = [s for s in sessions if not s["parent"]]
        if not sessions:
            print("No matching session with tool calls.", file=sys.stderr)
            return 1
        chosen = max(sessions, key=lambda s: os.path.getmtime(s["path"]))
        possible = ()
        later = retro_ledger.later_messages(chosen)
        if args.packet:
            target = Path(args.packet).expanduser()
            with open(target, "x", encoding="utf-8", opener=lambda name, flags: os.open(name, flags, 0o600)) as out:
                out.write(retro_ledger.judge_prompt(later) + "\n")
            print(f"{len(later)} messages written to {target}. Next: --corrections N,... with the numbers it answers")
            return 0
        if args.corrections:
            try:
                possible = {int(n) for n in args.corrections.split(",") if n.strip()} & {n for n, _ in later}
            except ValueError:
                parser.error("--corrections takes message numbers, like 3,7")
        elif args.ask_local:
            try:
                possible = retro_ledger.possible_corrections(chosen, local_model())
            except (OSError, ValueError, KeyError, ImportError) as error:
                print(f"local model not used: {error}", file=sys.stderr)
                if later:
                    size = len(retro_ledger.judge_prompt(later)) // 4
                    print(f"Ask the user: may a cheaper model of the same provider read their {len(later)} later messages "
                          f"(about {size:,} tokens) for corrections? Only on yes: --packet FILE", file=sys.stderr)
        report = retro(chosen, helpers=helpers if args.log else helpers_of(chosen, known), possible=possible)
        names = [n.strip() for n in (args.learn or "").split(",") if n.strip()]
        wrong = [n for n in names if n not in {f["finding"] for f in report["findings"]} or n in NOT_LESSONS]
        if wrong:
            parser.error(f"cannot learn {', '.join(wrong)}: not a finding of this session, or one that needs your own "
                         "words (agentic-usage lessons --add KEY --do TEXT)")
        store = retro_store()
        previous = None
        try:
            for line in store.read_text().splitlines():
                item = json.loads(line)
                if item.get("harness") == chosen["harness"] and item.get("cwd") == chosen["cwd"] \
                        and item.get("id") != chosen["id"]:
                    previous = item
        except (OSError, ValueError):
            pass
        if args.json:
            print(json.dumps({**report, "previous": previous}, indent=2))
        else:
            if not names:  # --learn follows a retro the agent has just read: do not print it again
                print_retro(report, previous)
        if names or args.save:
            try:
                learn(chosen, report, names)
            except (OSError, ValueError) as error:
                print(f"error: lessons not saved: {error}", file=sys.stderr)
                return 1
        if args.save:
            record = json.dumps({"date": datetime.now().isoformat(timespec="seconds"),
                                 "harness": chosen["harness"], "id": chosen["id"],
                                 "cwd": chosen["cwd"], "requests": chosen["requests"],
                                 "reread_per_request": report["reread_per_request"],
                                 "findings": len(report["findings"]),
                                 "names": [f["finding"] for f in report["findings"]],
                                 "wins": [w["win"] for w in report["wins"]],
                                 "saved": sum(w["saved"] for w in report["wins"]),
                                 "costs": [c["cost"] for c in report["costs"]], "net": report["net"]}) + "\n"
            # Agent sandboxes often cannot write the state folder; fall back, and say where it went.
            for target in (store, Path(tempfile.gettempdir()) / "agentic-usage/retros.jsonl"):
                try:
                    target.parent.mkdir(parents=True, exist_ok=True)
                    with target.open("a") as stream:
                        stream.write(record)
                    note = "" if target == store else (f" (not writable: {store.parent}; "
                                                       "set AGENTIC_STATE_DIR to a writable folder)")
                    print(f"history saved to {target}{note}", file=sys.stderr)
                    break
                except OSError:
                    continue
            else:
                print(f"error: retro history not saved; {store.parent} and the temp folder are not "
                      "writable. The report above is complete.", file=sys.stderr)
                return 1
        return 0

    if args.command == "repeats":
        report = repeats_report(args, cwd)
        if args.json:
            print(json.dumps(report, indent=2))
            return 0
        for row in report["commands"]:
            print(f"{row['sessions']:>3} sessions {row['calls']:>4} calls  {row['pattern']}")
        for row in report["sequences"]:
            print(f"{row['sessions']:>3} sessions  sequence: {row['sequence']}")
        print(report["advice"] if report["commands"] or report["sequences"] else "No recurring jobs found.")
        return 0
    if args.command == "tools":
        report = tools_report(args, cwd)
        report["rows"] = report["rows"][:args.limit]
        if args.json:
            print(json.dumps(report, indent=2))
            return 0
        if not report["rows"]:
            print("No tool calls matched.")
            return 0
        print(f"{report['sessions']} sessions, about {report['reread_total'] / 1e6:.1f}M tokens re-read "
              "from tool output (estimate)")
        print(f"{'tool/command':24} {'calls':>6} {'avg tok':>8} {'re-read':>9} {'share':>6}")
        for row in report["rows"]:
            print(f"{row['kind'][:24]:24} {row['calls']:>6} {row['avg_tokens']:>8,} "
                  f"{row['reread'] / 1e6:>8.1f}M {row['share']:>6.1%}")
        print("Estimate: chars/4, ~1,500 tokens per image, re-sent until the next compaction.",
              file=sys.stderr)
        return 0

    found = []
    if args.harness in ("claude", "all") and args.claude_dir.is_dir():
        found += claude_sessions(args.claude_dir)
    if args.harness in ("codex", "all") and args.codex_dir.is_dir():
        found += codex_sessions(args.codex_dir)
    if args.harness in ("grok", "all") and args.grok_dir.is_dir():
        found += grok_sessions(args.grok_dir)
    chosen = list(select(found, args.since, cwd))
    result = {"filters": {"since": args.since, "cwd": cwd, "harness": args.harness},
              "harnesses": summarize(chosen)}
    largest = sorted(chosen, key=lambda s: s["input"] + s["output"], reverse=True)[:args.sessions]
    if largest:
        result["largest"] = [{**{k: s[k] for k in ("harness", "id", "start", "cwd", *METRICS)},
                              "models": sorted(s["models"])} for s in largest]

    if args.json:
        print(json.dumps(result, indent=2))
        return 0
    if not chosen:
        print("No sessions matched.")
        return 0
    print(f"{'harness':8} {'sessions':>8}  " + "  ".join(f"{m + ' tot/med':>22}" for m in METRICS))
    for harness, data in result["harnesses"].items():
        cells = "  ".join(f"{data[m]['total']:>12,}/{data[m]['median']:>9,.0f}" for m in METRICS)
        print(f"{harness:8} {data['sessions']:>8}  {cells}")
    for item in result.get("largest", []):
        print(f"{item['harness']} {item['start'][:16]} in={item['input']:,} out={item['output']:,} "
              f"turns={item['turns']} {','.join(item['models'])} {item['cwd']}")
    print("Uncached input and output drive quota most; cached input mostly reflects prefix size.",
          file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
