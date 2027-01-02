---
name: local-llm
description: Use when choosing a local model for bounded text transforms, mlx-lm offload, RAM tiers, or Qwen models on a Mac.
---
# Local LLM

Use deterministic tools first: `rg`, `jq`, tests, OCR and `git` answer many
questions without inference. For session compact, read
[local-compact](../local-compact/SKILL.md).

For a source-backed question, any shell-capable agent can run
`agentic-ask "Which test failed? Cite its assertion and file:line." build.log`.
Pass `-` to read a bounded excerpt from stdin. Use a running local model.
The default input limit is 60000 bytes per source. Check truncation on stderr,
verify cited lines in the original, and use a focused excerpt for missing evidence.

For an exact path or error identifier, search the source first. If the model says
a fact is missing, check matching lines and their context before accepting that
answer. Keep original line numbers when making an excerpt. For independent jobs
on a resident server, compare one and two concurrent requests on the same task
class and check both answers, elapsed time and swap before changing concurrency.

The `local-llm` MCP (`iterate`, `chat`) works for any agent: its built-in text says
"Codex" because the pinned upstream server is written for Codex. Read it as "you".

Run `agentic-llm doctor` and `agentic-llm roster --task TASK` before generation.
Before a long context, `agentic-llm doctor --context N [--model ID]` says whether N tokens fit Metal's
working set (weights, KV cache of full-attention layers, one prefill chunk's attention; 16-bit KV unless you pass
`--kv-bits`); exit 1 means it does not fit, so cut the input or the context first. Other activations (about 1.5 GiB
on the default model) are not counted: leave that headroom.
The roster at [llm-roster.json](../local-agent-tools/references/llm-roster.json)
discloses model IDs and RAM floors. Doctor reports availability, not answer
quality. Use the task's recommended ID only when its snapshot is present.
One-shot JSON: `agentic-llm generate --task extract --model PRESENT_ID --input FILE`; `--schema` is a
shape name (not a JSON Schema file) and defaults to the task.

| RAM | Text model |
| --- | --- |
| 16–23 GB | `mlx-community/Qwen3-4B-4bit` |
| 24–47 GB | `mlx-community/Qwen3-8B-4bit` |
| 48 GB or more | `mlx-community/Qwen3-14B-4bit` |

`mlx-community/Qwen3-32B-4bit` and `mlx-community/Qwen3.6-27B-OptiQ-4bit`
are optional at 64 GB or more, never defaults. The OptiQ quant loads with
mlx-lm, but its bundled MTP head requires `optiq serve --mtp`; this compact
pipeline does not enable MTP. Qwen roster weights use Apache-2.0; mlx-lm
uses MIT. Gemma 3 has separate terms; Gemma 4 base models use Apache-2.0.
Check a third-party fork's own license metadata before selecting it.

## Which model for which job

Accuracy first; speed decides only between setups that are equally right. Use the resident server for all of these: the
tools send each job's own tested settings, so never pass sampling or thinking by hand.

| Job | Command | Who decides it is right |
| --- | --- | --- |
| Quick question over files or logs | `agentic-ask "question" FILE` (`--think` when facts must be combined). Files too long for one request are asked about in parts: good for finding facts, not for counting | the cited lines |
| Test or drive an app as a user would | `agentic-web-agent`, `agentic-ui-agent mac\|android` | the script's check, never the model |
| See pixels: layout, icons, screenshots, video | OCR first, then `agentic-media look` or `watch`, `agentic-web-agent --eyes` | the text and state beside the picture |
| Try to break a branch, plan or claim | `agentic-challenge --range BASE..HEAD`, `--plan FILE` or `--claim TEXT --source FILE` | you, at each cited line |
| Long job, tens of minutes or more | `agentic-long --dir PROJECT --goal-file task.md --check "TEST COMMAND"` | the check command |

`agentic-long` works on a copy, without network, and ends only when the check passes or its time is up; review the copy,
then take the changes over. Give it a written goal and a check that covers the goal: a weak check passes weak work.
On 64 GB, `SIDEKICK_ENGINE=splash scripts/local-sidekick.sh setup` serves one faster model for every row but pixels
(limits: `docs/setups/qwen4-splash.md` in the repo; results: `BENCHMARKS.md`); below that keep the roster's pick.
Before calling a model too slow, check each engine for this exact chip, unofficial builds included.

`agentic-llm models --id ID` previews a missing download; `--apply` downloads
only when the user authorized weights. `models --recommended [--apply]` covers every
model this Mac's RAM suits (text, agent, vision, video). `agentic-llm eyes start|status|stop`
serves the vision model (Holo4-27B, 32 GB+, non-commercial licence) on 127.0.0.1 for
`agentic-media look` and `agentic-web-agent --eyes`; stop it when the test ends. With Qwen4 on Splash (64 GB) the text server reads images and video frames itself, and `start` says so. MLX needs the Metal
GPU: inside a Codex or Claude Code sandbox `doctor` reports `no_gpu_sandboxed`; run the
command unsandboxed (escalation), never reinstall for it. Honor `HF_HUB_CACHE`; preserve existing
weights.

Memory is shared with emulators and other agents. A resident text model may already answer on
127.0.0.1:8080 (`local-llm` MCP, `optiq serve`, started by `local-sidekick.sh`): use it for text
work and never load a second text model. It loads with the first request and is stopped after 15 idle
minutes, so a first call that waits for the load is not a hang. Eyes (~19 GB) and `watch` (~22 GB per clip) load more weights;
both refuse when that would push the Mac into swap and say what holds the memory (emulators, the
resident model). Then batch the visual checks, close idle emulators or ask the user; do not retry in
a loop. A resident model shown as mostly compressed or swapped answers its first call slowly while it
pages back in: that is not a hang. Run `doctor` once per session, not between steps. Never select a remote backend for private inputs without authorization.

| Route | Jobs |
| --- | --- |
| Local primary | Session compact, classify/route, schema extraction from a bounded log or diff, rewrite, dedupe, OCR cleanup, JSON repair, privacy first pass. |
| Cloud primary | Architecture, product judgment, multi-file implementation, hard root-cause work, security review, ambiguous requirements, uncertain visual QA. |
| Escalate | Review a compact with gaps, a failed JSON snippet, or a diff summary before acting on it. Send the smallest useful evidence. |

Local output is a draft until checked against its source. The cloud session
agent remains responsible for decisions and verification. Returning local
evidence to that agent consumes context and shares that evidence.
