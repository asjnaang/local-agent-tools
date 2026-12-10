#!/usr/bin/env python3
"""Summarize local Claude Code, Codex and Grok session token usage without dependencies.

`summary` aggregates token totals per harness. `retro` reviews one session (default:
the latest) for avoidable cost and names the local tool that would have avoided it, and
for the large savings a local route measurably made (wins worth keeping).
`tools` estimates which commands and tools cost the most input: every tool output is re-sent on each later model request
until compaction, so it ranks outputs by size x remaining requests. Estimates use
chars/4 and about 1,500 tokens per image. Only counts, ids, command names, times and
working directories are printed, never message content.
"""
import argparse
from datetime import datetime
import json
import os
from pathlib import Path
import re
import statistics
import subprocess
import sys
import tempfile
from urllib.parse import unquote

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
               "run_command", "terminal"}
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


def codex_tool_sessions(directory):
    for path in sorted(directory.rglob("*.jsonl")):
        session = {"harness": "codex", "path": str(path), "id": path.stem, "start": "", "cwd": "",
                   "events": [], "compactions": [], "requests": 0, "peak": 0}
        calls = {}
        for item in records(path):
            payload = item.get("payload") if isinstance(item.get("payload"), dict) else {}
            kind = payload.get("type")
            if item.get("type") == "session_meta":
                session.update(start=payload.get("timestamp") or "", cwd=payload.get("cwd") or "",
                               id=payload.get("id") or session["id"])
            elif item.get("type") == "compacted":
                session["compactions"].append(session["requests"])
            elif kind == "token_count":
                session["requests"] += 1
                info = payload.get("info") if isinstance(payload.get("info"), dict) else {}
                last = info.get("last_token_usage") if isinstance(info.get("last_token_usage"), dict) else {}
                session["peak"] = max(session["peak"], last.get("input_tokens") or 0)
            elif kind in ("custom_tool_call", "function_call", "local_shell_call"):
                calls[payload.get("call_id")] = (payload.get("name") or "shell", payload.get("input")
                                                 or payload.get("arguments") or payload.get("action"))
            elif kind in ("custom_tool_call_output", "function_call_output"):
                tool, arguments = calls.get(payload.get("call_id"), ("unknown", None))
                session["events"].append(event(session["requests"], tool, arguments,
                                               payload.get("output") or ""))
        if session["events"]:
            yield finish(session)


def claude_tool_sessions(directory):
    for path in sorted(directory.rglob("*.jsonl")):
        session = {"harness": "claude", "path": str(path), "id": path.stem, "start": "", "cwd": "",
                   "events": [], "compactions": [], "requests": 0, "peak": 0}
        calls, seen = {}, set()
        for item in records(path):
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
                session["peak"] = max(session["peak"], size)
                for block in content:
                    if isinstance(block, dict) and block.get("type") == "tool_use":
                        calls[block.get("id")] = (block.get("name"), block.get("input"))
            elif item.get("type") == "user":
                for block in content:
                    if isinstance(block, dict) and block.get("type") == "tool_result":
                        tool, arguments = calls.get(block.get("tool_use_id"), ("unknown", None))
                        session["events"].append(event(len(seen), tool, arguments,
                                                       block.get("content") or ""))
        session["requests"] = len(seen)
        if session["events"]:
            yield finish(session)


def grok_tool_sessions(directory):
    for path in sorted(directory.glob("*/*/chat_history.jsonl")):
        session = {"harness": "grok", "path": str(path), "id": path.parent.name, "start": "",
                   "cwd": unquote(path.parent.parent.name), "events": [], "compactions": [],
                   "requests": 0, "peak": 0}
        try:
            session["start"] = json.loads((path.parent / "summary.json").read_text()).get("created_at") or ""
        except (OSError, ValueError):
            pass
        calls = {}
        for item in records(path):
            if item.get("type") == "assistant":
                session["requests"] += 1
                for call in item.get("tool_calls") or []:
                    function = call.get("function") if isinstance(call.get("function"), dict) else call
                    calls[call.get("id")] = (function.get("name"), function.get("arguments"))
            elif item.get("type") == "tool_result":
                tool, arguments = calls.get(item.get("tool_call_id"), ("unknown", None))
                session["events"].append(event(session["requests"], tool, arguments,
                                               item.get("content") or ""))
        if session["events"]:
            yield finish(session)


def tool_sessions(args, cwd=None):
    def keep(session):
        if getattr(args, "since", None) and (session["start"] or "")[:10] < args.since:
            return False
        if cwd:
            return session["cwd"] == cwd or session["cwd"].startswith(cwd.rstrip("/") + "/")
        return True

    sources = (("claude", args.claude_dir, claude_tool_sessions),
               ("codex", args.codex_dir, codex_tool_sessions),
               ("grok", args.grok_dir, grok_tool_sessions))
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


def runs_test_or_build(command):
    """A test or build is run as the command itself, not named inside a pattern or path ("make-demo")."""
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
ADVICE = {
    "long_session": "Write the plan/handoff at each verified milestone and start a fresh session; "
                    "every request re-sends the whole context.",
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


def retro(session, top=3):
    events = session["events"]
    findings = {}

    def add(name, item, example):
        entry = findings.setdefault(name, {"count": 0, "tokens": 0, "reread": 0, "examples": []})
        entry["count"] += 1
        entry["tokens"] += item["tokens"]
        entry["reread"] += item["reread"]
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
            if not ranged and item["tokens"] >= 1500:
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
    long_session = session["requests"] >= 120 or session["peak"] >= 200000
    rows = [{"finding": name, **data, "share": round(data["reread"] / total, 4), "advice": ADVICE[name]}
            for name, data in sorted(findings.items(), key=lambda kv: -kv[1]["reread"])]
    if long_session:
        rows.insert(0, {"finding": "long_session", "count": session["requests"], "tokens": session["peak"],
                        "reread": 0, "share": None, "examples": [f"peak context {session['peak']:,}"],
                        "advice": ADVICE["long_session"]})
    local = {}
    for item in events:
        if LOCAL_KIND.match(item["kind"]) and invoked(item["kind"], item["command"]):
            local[item["kind"]] = local.get(item["kind"], 0) + 1
    raw_reads = sum(1 for items in reads.values() for _ in items)
    totals, cost_rows = savings(session, events, top), costs(session, events, top)
    return {"session": {k: session[k] for k in ("harness", "id", "start", "cwd", "requests", "peak")},
            "tool_calls": len(events), "reread_total": total, "reread_per_request":
            round(total / max(session["requests"], 1)), "findings": rows,
            "local_tools": local, "raw_reads": raw_reads, "wins": wins(totals, top), "costs": cost_rows,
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
             "instincts": root / "instincts.md", "improvements": root / "improvements.tsv"}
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


def retro_store():
    override = os.environ.get("AGENTIC_USAGE_DIR") or user_setting("AGENTIC_USAGE_DIR")
    return (Path(override).expanduser() if override else state_dir()) / "retros.jsonl"


def print_retro(report, previous):
    s = report["session"]
    print(f"{s['harness']} session {s['id'][:12]} {s['start'][:16]} {s['cwd']}")
    print(f"requests={s['requests']} peak_context={s['peak']:,} tool_calls={report['tool_calls']} "
          f"re-read≈{report['reread_total'] / 1e6:.1f}M ({report['reread_per_request']:,}/request)")
    if previous:
        print(f"previous retro {previous['date'][:10]}: {previous['reread_per_request']:,}/request, "
              f"{previous['findings']} findings")
    if not report["findings"]:
        print("No avoidable-cost patterns found.")
    for row in report["findings"]:
        share = f" {row['share']:.0%} of re-read" if row["share"] is not None else ""
        examples = ", ".join(row["examples"])
        print(f"- {row['finding']}: {row['count']}x{share} [{examples}]")
        print(f"  fix: {row['advice']}")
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


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    summary = commands.add_parser("summary", help="aggregate usage per harness")
    summary.add_argument("--since", help="earliest session start date, YYYY-MM-DD")
    summary.add_argument("--cwd", help="only sessions started in this directory or below")
    summary.add_argument("--harness", choices=("claude", "codex", "grok", "all"), default="all")
    summary.add_argument("--sessions", type=int, default=0, metavar="N",
                         help="also list the N largest sessions by uncached input + output")
    summary.add_argument("--json", action="store_true", help="print JSON")
    tools = commands.add_parser("tools", help="rank tools and commands by estimated re-read input")
    tools.add_argument("--since", help="earliest session start date, YYYY-MM-DD")
    tools.add_argument("--cwd", help="only sessions started in this directory or below")
    tools.add_argument("--harness", choices=("claude", "codex", "grok", "all"), default="all")
    tools.add_argument("--limit", type=int, default=15, help="rows shown (default 15)")
    tools.add_argument("--json", action="store_true", help="print JSON")
    rep = commands.add_parser("repeats", help="find jobs agents keep redoing by hand: script candidates")
    rep.add_argument("--since", help="earliest session start date, YYYY-MM-DD")
    rep.add_argument("--cwd", help="only sessions started in this directory or below")
    rep.add_argument("--harness", choices=("claude", "codex", "grok", "all"), default="all")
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
    review.add_argument("--cwd", help="pick the latest session started in this directory or below")
    review.add_argument("--harness", choices=("claude", "codex", "grok", "all"), default="all")
    review.add_argument("--save", action="store_true",
                        help="append this retro to the machine-local history for trend comparison")
    review.add_argument("--json", action="store_true", help="print JSON")
    home = Path.home()
    for sub in (summary, tools, review, rep):
        sub.add_argument("--claude-dir", type=Path, default=Path(
            os.environ.get("CLAUDE_CONFIG_DIR", home / ".claude")).expanduser() / "projects")
        sub.add_argument("--codex-dir", type=Path, default=Path(
            os.environ.get("CODEX_HOME", home / ".codex")).expanduser() / "sessions")
        sub.add_argument("--grok-dir", type=Path, default=Path(
            os.environ.get("GROK_HOME", home / ".grok")).expanduser() / "sessions")
    args = parser.parse_args(argv)
    args.since = getattr(args, "since", None)
    if args.since:
        try:
            datetime.strptime(args.since, "%Y-%m-%d")
        except ValueError:
            parser.error("--since must be YYYY-MM-DD")
    cwd = str(Path(args.cwd).expanduser().resolve()) if getattr(args, "cwd", None) else None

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

    if args.command == "retro":
        sessions = list(tool_sessions(args, cwd))
        if args.session != "latest":
            sessions = [s for s in sessions if args.session in (s["id"], s["path"])
                        or s["id"].startswith(args.session)]
        if not sessions:
            print("No matching session with tool calls.", file=sys.stderr)
            return 1
        chosen = max(sessions, key=lambda s: os.path.getmtime(s["path"]))
        report = retro(chosen)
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
            print_retro(report, previous)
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
