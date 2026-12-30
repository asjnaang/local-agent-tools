"""Account for a whole agent session: every token sent, new and written, and what caused it.

`agentic-usage retro` uses this for any agent. A parser gives each session:
  calls    one dict per model request: i (1, 2, ...), sent (whole input), read (part served from the
           cache, None when the log does not say), out (tokens written, None when unknown), time
  turns    what started work: i (requests made before it), time, text, auto (True for harness notes)
  events   tool calls: i, tokens, reread, command, tool, wait (seconds, None when unknown)
Message text is read here to spot corrections; it is never returned or printed.
"""
from datetime import datetime
import json
import os
import re

READ_TOOLS = {"Read", "read_file", "view", "open_file", "read_many_files"}
LOOK_TOOLS = READ_TOOLS | {"Grep", "Glob", "LS", "grep", "glob", "list_dir", "list_directory", "search_file_content",
                           "grep_search", "codebase_search"}
# Tools that wait on purpose: for the user, a sub-agent or a watched job.
WAITING_TOOLS = {"AskUserQuestion", "ExitPlanMode", "Agent", "Task", "Monitor", "TaskOutput", "BashOutput",
                 "wait", "wait_agent", "ask_user", "request_user_input"}
SMALL_READ_MIN = 300          # smaller answers are routine
SMALL_READS = 15              # this many file reads, and SMALL_READ_TOKENS together, add up to one large dump
SMALL_READ_TOKENS = 10_000
LARGE_OUTPUT = 5_000          # agentic_usage reports these one by one as large_outputs
SINGLE_RUN = 4                # look-ups in a row, one per request, before it counts as a habit
HELPER_TOKENS = 100_000
CACHE_REBUILD = 30_000
CACHE_PAUSE = 300              # providers keep a cache at least this long; a sooner loss has another cause
LONG_WAIT = 180

HEREDOC = re.compile(r"<<-?\s*['\"]?(\w+)['\"]?[^\n]*\n.*?^\s*\1\s*$", re.S | re.M)
QUOTED = re.compile(r"'[^']*'|\"(?:\\.|[^\"\\])*\"", re.S)
LOOK_HEADS = {"cat", "head", "tail", "bat", "nl", "rg", "grep", "ls", "find", "wc", "jq", "stat", "file", "echo", "printf",
              "cd", "sort", "uniq", "cut", "tr", "true", "test", "[", "pwd", "which", "command", "tree", "column", "diff"}
LOOK_GIT = {"log", "show", "diff", "status", "rev-parse", "ls-files", "blame", "grep", "merge-base"}
LOOK_GH = {"view", "list", "checks", "diff", "status"}

# A person correcting the agent. Each phrase is about what the agent did; a task that merely contains
# "stop" or "wrong" must not match (tests hold the look-alikes).
CORRECTION = re.compile(
    r"\bhow many times\b"
    r"|\bI (?:have |had |'ve )?(?:already |just |clearly )?(?:told|asked) you\b"
    r"|\bI (?:did ?n[o']?t|never) (?:ask|asked|say|said|tell|told|want|wanted)\b"
    r"|\b(?:that is|that's|this is|this isn't|it's|was|is) ?n[o']t what I (?:asked|said|meant|wanted)\b"
    r"|\bnot what I (?:asked|said|meant|wanted)\b"
    r"|\bstop (?:burning|wasting|guessing|ignoring|doing (?:that|this))\b"
    r"|\byou (?:did ?n[o']?t|did not|have ?n[o']t|have not|never) (?:follow|listen|read|do what|check|verify)\w*"
    r"|\byou (?:have |'ve )?(?:ignored|forgot|forgotten|misunderstood|wasted|broke|skipped)\b"
    r"|\bwhy (?:did|are|have|do|would) you (?:not |still |keep |again )?(?:burn|wast|ignor|us|start|stop|chang|delet|do|run|ask)\w*"
    r"|\bwhy (?:did ?n[o']?t|are ?n[o']?t|have ?n[o']?t) you\b"
    r"|\bare you (?:being|following|even|really|still)\b[^.?!\n]{0,60}\b(?:efficient|following|instructions?|rules|listening|what (?:we|I))\b"
    r"|\b(?:you are|you're|stop) lying\b|\bdon't keep (?:doing|asking|making)\b|\b(?:make|making|repeat|repeating) the same mistakes?\b"
    r"|\bagain,? I(?:'m| am)? (?:stress|tell|ask|repeat|remind)\w*"
    r"|\[Request interrupted by user", re.I)

# The local model sees what fixed phrases miss, and also names messages that are no correction (on 100 real messages:
# all 9 corrections against 4, with about 10 wrong picks), so its picks are "possible" and the agent decides.
JUDGE = ("Below are numbered messages a person sent to an AI coding agent while it worked. Pick ONLY the messages in which "
         "the person complains about, corrects or repeats an instruction because of something the agent already did wrong or "
         "failed to do. Do not pick new tasks, questions about a topic, answers, approvals, praise, or problems with other "
         'software. Most messages are not corrections. Reply with JSON only: {"corrections": [numbers]}\n\n')
JUDGE_BATCH = 15


def later_messages(session):
    """(number, text) of every message the user typed after the first, shortened."""
    typed = [t for t in session.get("turns") or [] if not t["auto"]]
    return [(n, " ".join(re.sub(r"<[^>]+>", " ", owner_text(t["text"])).split())[:500])
            for n, t in enumerate(typed, 1) if n > 1]


def judge_prompt(messages):
    return JUDGE + "\n".join(f"[{n}] {json.dumps(text, ensure_ascii=False)}" for n, text in messages)


def possible_corrections(session, ask):
    """Numbers of the user's messages that ASK (a local model: prompt -> text) reads as corrections."""
    asked, found = later_messages(session), set()
    for start in range(0, len(asked), JUDGE_BATCH):
        batch = asked[start:start + JUDGE_BATCH]
        reply = ask(judge_prompt(batch))
        body = re.search(r"\{.*\}", reply, re.S)
        picked = json.loads(body.group(0)).get("corrections") if body else None
        if not isinstance(picked, list):
            raise ValueError("the local model did not answer with a list")
        found |= {n for n in picked if isinstance(n, int)} & {n for n, _ in batch}
    return found


def seconds(start, end):
    """Seconds between two ISO timestamps, None when either is missing or unreadable."""
    try:
        first, last = (datetime.fromisoformat(str(t).replace("Z", "+00:00")) for t in (start, end))
        return max((last - first).total_seconds(), 0)
    except (TypeError, ValueError):
        return None


def commands_of(command):
    """The commands of a shell line as word lists, first of each pipeline only, without quoted text."""
    plain = QUOTED.sub("Q", HEREDOC.sub(" HEREDOC ", command or ""))
    for part in re.split(r"&&|\|\||;|\n", plain):
        words = part.split("|", 1)[0].strip(" ()").split()
        while words and (re.match(r"[A-Za-z_]\w*=", words[0]) or words[0] in ("do", "then", "else", "time")):
            words = words[1:]
        if words and not re.match(r"(?:for|while|if|done|fi|do|esac|case)$|#", words[0]):
            yield [os.path.basename(words[0]), *words[1:]]


def shows_file(item):
    """The call prints file text: a read tool, or cat/sed -n/head/tail/git show on a file that is not a log."""
    if item["tool"] in READ_TOOLS:
        return True
    for head, *rest in commands_of(item["command"]):
        if any(w.startswith(">") and w not in (">&2",) for w in rest):
            continue
        named = [w for w in rest if not w.startswith(("-", "<", "2>")) and not re.fullmatch(r"\d+", w)]
        if head in ("cat", "bat", "nl", "head", "tail") and named and not all(w.endswith(".log") for w in named) \
                and "HEREDOC" not in named:
            return True
        if head == "sed" and "-n" in rest and len(named) >= 2:
            return True
        if head == "git" and "show" in named and any(":" in w for w in named):
            return True
    return False


def only_looks(item):
    """The call changes nothing: a search or read tool, or a shell line made only of such commands."""
    if item["tool"] in LOOK_TOOLS:
        return True
    parts = list(commands_of(item["command"]))
    if not parts:
        return False
    for head, *rest in parts:
        if any(re.match(r"\d?>", w) and not re.match(r"\d?>(?:&\d|/dev/null)", w) for w in rest):
            return False
        named = [w for w in rest if not w.startswith("-")]
        if head == "git" and LOOK_GIT & set(named[:3]) or head == "gh" and LOOK_GH & set(named[1:2]) \
                or head == "sed" and "-n" in rest or head in LOOK_HEADS:
            if head == "find" and {"-delete", "-exec", "-execdir"} & set(rest):
                return False
            continue
        return False
    return True


def spend(session):
    """Tokens of one session: sent (all input), read (from the cache), new (the rest), out."""
    calls = session.get("calls") or []
    known = [c for c in calls if c.get("read") is not None]
    out = [c["out"] for c in calls if c.get("out") is not None]
    total = {"requests": session["requests"], "sent": sum(c["sent"] for c in calls) or None,
             "read": sum(c["read"] for c in known) if known else None,
             "new": sum(c["sent"] - c["read"] for c in known) if known else None,
             "out": sum(out) if out else None}
    total.update(session.get("totals") or {})  # the log's own totals beat a sum over requests
    return total


def where_it_went(session, sent):
    """Split the input of every request by cause. Tool output and own writing are estimates (characters/4)."""
    calls = session.get("calls") or []
    if not calls or not sent:
        return None
    start = calls[0]["sent"]
    fixed = sum(min(start, c["sent"]) for c in calls)
    left = max(sent - fixed, 0)
    tools = min(sum(e["reread"] for e in session["events"]), left)
    left -= tools
    ends = sorted(session["compactions"]) + [session["requests"]]
    own = sum((c.get("out") or 0) * max(next((e for e in ends if e > c["i"]), c["i"]) - c["i"], 0) for c in calls)
    own = min(own, left)
    return {"start_tokens": start, "fixed_start": fixed, "tool_output": tools, "own_writing": own, "other": left - own}


def owner_text(text):
    """What the person typed: without code blocks, or a paste that sits beside their own words."""
    text = re.sub(r"```.*?(?:```|\Z)", " ", text or "", flags=re.S)
    typed = re.sub(r"<pasted_content\b.*?</pasted_content[^>]*>", " ", text, flags=re.S)
    return typed if re.sub(r"<[^>]+>|\s", "", typed) else text


def requests_by_turn(session):
    """One row per message of the person, with the work it started. Harness notes belong to the message before."""
    turns = [t for t in session.get("turns") or [] if not t["auto"]]
    calls, rows = session.get("calls") or [], []
    stamps = [(c["i"], c.get("time")) for c in calls] + [(e["i"], e.get("time")) for e in session["events"]]
    for number, turn in enumerate(turns):
        end = turns[number + 1]["i"] if number + 1 < len(turns) else session["requests"]
        mine = [c for c in calls if turn["i"] < c["i"] <= end]
        out = [c["out"] for c in mine if c.get("out") is not None]
        last = max((t for i, t in stamps if t and turn["i"] < i <= end), default=None)
        rows.append({"message": number + 1, "time": turn["time"], "requests": end - turn["i"],
                     "sent": sum(c["sent"] for c in mine), "out": sum(out) if out else None,
                     "span": seconds(turn["time"], last), "after_request": turn["i"],
                     "correction": number > 0 and bool(CORRECTION.search(owner_text(turn["text"])))})
    return rows


def clock(stamp):
    return str(stamp or "")[11:16] or "time unknown"


def session_findings(session, helpers, turns, top=3, possible=()):
    """Costs that only show across the session. "check" marks those that can also be needed work."""
    rows, events, calls = [], session["events"], {c["i"]: c for c in session.get("calls") or []}

    def row(name, count, cost, examples, certainty, tokens=0, reread=0, secs=0, events=()):
        rows.append({"finding": name, "count": count, "tokens": tokens, "reread": reread, "cost": cost, "secs": round(secs),
                     "examples": examples[:top], "certainty": certainty, "events": [id(e) for e in events]})

    wrong = [t for t in turns if t["correction"]]
    if wrong:
        # What it corrects is the work of the last message that led to any.
        before = [next((b for b in reversed(turns[:t["message"] - 1]) if b["requests"]), None) for t in wrong]
        row("owner_corrections", len(wrong), None,
            [f"{clock(t['time'])} after request {t['after_request']}"
             + (f" (the work before it: {b['requests']} requests, {short(b['sent'])} tokens)" if b else "")
             for t, b in zip(wrong, before)], "check")
    unsure = [t for t in turns if t["message"] in possible and not t["correction"]]
    if unsure:
        row("possible_corrections", len(unsure), None,
            [f"{clock(t['time'])} after request {t['after_request']}" for t in unsure], "check")
    if sum(h["sent"] or 0 for h in helpers) >= HELPER_TOKENS:
        models = sorted({m for h in helpers for m in h["models"]}) or ["model unknown"]
        row("sub_agents", len(helpers), sum((h["sent"] or 0) + (h["out"] or 0) for h in helpers), models, "check")
    reads = [e for e in events if SMALL_READ_MIN <= e["tokens"] < LARGE_OUTPUT and shows_file(e)
             and not e["kind"].startswith("agentic-")]
    if len(reads) >= SMALL_READS and sum(e["tokens"] for e in reads) >= SMALL_READ_TOKENS:
        size = sum(e["tokens"] for e in reads)
        row("many_small_reads", len(reads), sum(e["reread"] for e in reads),
            [f"{size:,} tokens of file text, about {size // len(reads):,} each"], "check",
            size, sum(e["reread"] for e in reads), events=reads)
    by_request = {}
    for e in events:
        by_request.setdefault(e["i"], []).append(e)
    runs, run = [], []
    for i in range(1, session["requests"] + 2):
        made = by_request.get(i, [])
        if len(made) == 1 and only_looks(made[0]):
            run.append(i)
        else:
            if len(run) >= SINGLE_RUN:
                runs.append(run)
            run = []
    if runs:
        extra = [i for found in runs for i in found[1:]]
        resent = sum(calls[i]["sent"] for i in extra if i in calls)
        row("one_lookup_per_request", len(extra), resent or None,
            [f"requests {found[0]}-{found[-1]}" for found in sorted(runs, key=len, reverse=True)], "check")
    ordered, rebuilt = list(calls.values()), []
    for last, call in zip(ordered, ordered[1:]):
        if call.get("read") is None or any(last["i"] <= c <= call["i"] for c in session["compactions"]):
            continue
        new = call["sent"] - call["read"]
        gap = seconds(last.get("time"), call.get("time"))
        if new >= CACHE_REBUILD and call["read"] < last["sent"] / 2 and gap is not None and gap >= CACHE_PAUSE:
            rebuilt.append((new, gap, call))
    if rebuilt:
        row("cache_rebuilds", len(rebuilt), sum(new for new, _, _ in rebuilt),
            [f"{new:,} tokens at request {c['i']} after {gap / 60:.0f} min"
             for new, gap, c in sorted(rebuilt, key=lambda r: -r[0])], "measured")
    slow = [e for e in events if (e.get("wait") or 0) >= LONG_WAIT and e["tool"] not in WAITING_TOOLS]
    if slow:
        slow.sort(key=lambda e: -e["wait"])
        row("long_waits", len(slow), None, [f"{e['kind']} {e['wait'] / 60:.0f} min" for e in slow], "check",
            secs=sum(e["wait"] for e in slow))
    return rows


ADVICE = {
    "owner_corrections": "Read these messages again: which instruction was broken, and what check would have caught it? "
                         "Record it with `agentic-usage lessons --add`.",
    "possible_corrections": "A model's guess, wrong about half the time. Read each one; drop those that are not.",
    "sub_agents": "Use `agentic-challenge` for a review and `agentic-ask` or `agentic-code search` for questions first; a "
                  "sub-agent starts cold.",
    "many_small_reads": "Ask for the answer, not the text: `agentic-code outline|symbol|search`, `agentic-ask \"question\" FILE`.",
    "one_lookup_per_request": "Send independent look-ups together: every request sends the whole context again.",
    "cache_rebuilds": "Write the handoff before a long pause and start fresh after it: the expired cache was sent as new input. `agent-setup handoff` previews hooks that do this.",
    "long_waits": "Run it in the background, or the narrowest check first. Includes time spent on approval.",
}


def unseen_findings(session):
    """Findings this log lacks the data for: that they are absent says nothing."""
    calls, hidden = session.get("calls") or [], set()
    if not calls:
        hidden |= {"context_restart", "costly_session"}
    if not any(c.get("read") is not None and c.get("time") for c in calls):
        hidden.add("cache_rebuilds")
    if not any(e.get("wait") is not None for e in session["events"]):
        hidden.add("long_waits")
    return hidden


def above_fresh_start(session, fresh, ceiling):
    """Tokens that requests past `ceiling` (a share of this model's own window) sent beyond what a fresh session would
    have. An upper bound: part of that context was needed, and most of it is billed as cached input."""
    return sum(c["sent"] - fresh for c in session.get("calls") or [] if c["sent"] > ceiling) if fresh else 0


def short(tokens):
    if tokens is None:
        return "unknown"
    return f"{tokens / 1e6:.1f}M" if tokens >= 1e6 else f"{tokens / 1e3:.0f}K" if tokens >= 1000 else str(tokens)


def total_cost(data):
    """Everything a session sent and wrote, its sub-agents included; 0 when the log has no sizes."""
    return sum(part[k] or 0 for part in (data["main"], data["sub_agents"]) for k in ("sent", "out"))


def many_sessions(reports, top):
    """The costliest sessions, and each finding added up over all of them."""
    ranked = sorted(reports, key=lambda r: -(total_cost(r["ledger"]) or r["reread_total"]))[:top]
    merged = {}
    for report in ranked:
        for found in report["findings"]:
            row = merged.setdefault(found["finding"], {"finding": found["finding"], "sessions": 0, "count": 0, "cost": 0,
                                                       "secs": 0, "certainty": found["certainty"]})
            row["sessions"] += 1
            row["count"] += found["count"]
            row["cost"] += found["cost"] or 0
            row["secs"] += found.get("secs") or 0
    return {"reviewed": len(ranked), "available": len(reports), "sessions": [
                {**r["session"], "sent": r["ledger"]["main"]["sent"], "written": r["ledger"]["main"]["out"],
                 "sub_agents": r["ledger"]["sub_agents"]["count"], "sub_agents_sent": r["ledger"]["sub_agents"]["sent"],
                 "working_seconds": r["ledger"]["time"]["working"], "findings": [f["finding"] for f in r["findings"]]}
                for r in ranked],
            "findings": sorted(merged.values(), key=lambda f: (-f["sessions"], -f["cost"]))}


def many_lines(data):
    yield f"{data['reviewed']} costliest of {data['available']} sessions, sub-agents counted with the session that started them"
    for s in data["sessions"]:
        helpers = f" + {s['sub_agents']} sub-agents {short(s['sub_agents_sent'])}" if s["sub_agents"] else ""
        work = f", {minutes(s['working_seconds'])}" if s["working_seconds"] else ""
        yield (f"{s['harness']} {s['id'][:13]} {s['start'][:16]}: {s['requests']} requests, {short(s['sent'])} sent{helpers}, "
               f"{short(s['written'])} written{work}")
    if data["findings"]:
        yield "findings in the most sessions first (costs can overlap, do not add them up):"
    for f in data["findings"]:
        cost = (f", ~{short(f['cost'])} tokens" if f["cost"] else "") + (f", {minutes(f['secs'])}" if f["secs"] else "")
        yield f"- {f['finding']}: {f['sessions']} sessions, {f['count']}x{cost} ({f['certainty']})"
    yield "Details of one: agentic-usage retro --session ID"


def minutes(secs):
    return f"{secs / 3600:.1f} h" if secs >= 5400 else f"{secs / 60:.0f} min"


def ledger(session, helpers, turns, flagged_events):
    """The session's totals, their causes, the share that findings cover, and the time."""
    main = spend(session)
    covered = sum(e["reread"] for e in session["events"] if id(e) in flagged_events)
    waits = [e["wait"] for e in session["events"] if e.get("wait") is not None]
    spans = [t["span"] for t in turns if t["span"] is not None]
    return {"main": main, "sub_agents": {"count": len(helpers), **{
                k: sum(h[k] or 0 for h in helpers) for k in ("requests", "sent", "read", "new", "out")}},
            "where": where_it_went(session, main["sent"]),
            "tool_output_flagged": covered,
            "flagged_share": round(covered / main["sent"], 4) if main["sent"] else None,
            "time": {"working": round(sum(spans)) if spans else None, "in_tools": round(sum(waits)) if waits else None},
            "costly_messages": sorted((t for t in turns if t["requests"]), key=lambda t: -t["sent"])[:5]}


def ledger_lines(data):
    main, sub, where, time = data["main"], data["sub_agents"], data["where"], data["time"]
    work = f"; {minutes(time['working'])} working" if (time["working"] or 0) >= 60 else ""
    work += f", {minutes(time['in_tools'])} in tool calls" if work and time["in_tools"] else ""
    if main["sent"] is None:
        yield "spent: this log records no input sizes" + work
        return
    split = f" ({short(main['new'])} new, rest cached)" if main["read"] else ""
    yield f"spent: {short(main['sent'])} tokens sent{split}, {short(main['out'])} written{work}"
    if sub["count"]:
        yield f"sub-agents: +{sub['count']}, {short(sub['sent'])} sent ({short(sub['new'])} new), {short(sub['out'])} written"
    if where:
        share = lambda part: f"{where[part] / main['sent']:.0%}"
        yield (f"input: fixed start {short(where['start_tokens'])}/request {share('fixed_start')}, tool output {share('tool_output')}, "
               f"own writing {share('own_writing')}, messages and unknown {share('other')}; "
               f"tool-output findings explain {data['flagged_share']:.0%}")
    if len(data["costly_messages"]) > 1:
        yield "costliest user messages: " + "; ".join(
            f"{clock(t['time'])} #{t['message']} {t['requests']} requests {short(t['sent'])}"
            + (f" {minutes(t['span'])}" if (t["span"] or 0) >= 60 else "") for t in data["costly_messages"])
