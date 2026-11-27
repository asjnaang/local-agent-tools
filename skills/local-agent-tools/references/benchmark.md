# Repeatable timing

Use Hyperfine only when runtime is the question and repeated execution is safe.
First confirm both commands produce the same required result. Benchmarking
reruns commands, including their side effects; use isolated generated inputs.

```sh
hyperfine --warmup 1 --runs 5 --export-json /tmp/unique-timing.json 'python3 scripts/extract.py fixture.json'
```

Keep commands fixed and trusted. State machine/tool versions, sample count,
cache state and result variance. Retain JSON locally and return selected timing
statistics. Separate discovery from a frozen acceptance run. Avoid rerunning a
broad suite when unchanged evidence already answers the question.

Wall time measures runtime. It does not measure model tokens, quota or money.
For context claims, compare representative tasks at equal correctness and retain
actual provider usage when available; otherwise report only observed bytes,
cache hits, retries and elapsed time with those limits.

## Session token use

`agentic-usage` reads local Claude Code, Codex and Grok session logs and prints
counts only, never message content:

```sh
agentic-usage summary --since 2026-11-01 --sessions 3   # totals per harness
agentic-usage tools --since 2026-11-01                  # commands ranked by re-read cost
agentic-usage retro --harness codex --cwd "$PWD" --save # one session's avoidable cost
```

Re-read cost is output size times the later requests that re-send it until the
next compaction. Estimates use characters/4; they are not billing data. The
[token-retro](../../token-retro/SKILL.md) skill turns `retro` findings into fixes.
