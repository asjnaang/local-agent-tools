---
name: token-retro
description: Use when asked for a retro, token review or self-check of a session. Measures this agent's own avoidable token cost from local logs, names the local tool that would have avoided it, credits only large measured savings worth keeping, records lessons and reports improvements.
user-invocable: true
---

# Token retro

Find everything this session wasted that it did not have to: tokens, time, and the user's patience. Then make sure it
does not happen again. You are reviewing yourself, so be strict: a list that leaves out your worst mistake has failed,
and so has one that calls needed work waste. The analysis runs on this machine; only counts, times, command names and
file basenames reach your context.

1. **Measure.** Name your harness (`claude`, `codex`, `grok` or `gemini`) and run:

   ```sh
   agentic-usage retro --harness HARNESS --cwd "$PWD" --save --ask-local
   ```

   `--session ID` picks another session, `--json` gives fields for `jq`, `--ask-local` lets a local model that is
   already running look for corrections the fixed phrases miss. No local model (any computer, any reason)? Everything else in the
   report still works. The command says how many messages are left to read: ask the user whether a cloud model may read them, and
   suggest the next cheaper one of the provider you already run on (on Claude Opus, a Sonnet sub-agent). On yes, `--packet FILE`,
   have that model answer the file, then rerun with `--corrections 3,7` in place of `--ask-local`. On no, or no answer, go on without. Several sessions: `agentic-usage retro --since YYYY-MM-DD`
   reviews the costliest ones together; then open the worst with `--session`. Any other agent: write its log in the neutral
   format of `docs/ALL-AGENTS.md` with a local script and use `--log FILE`. Without the installed CLI, run
   `python3 bin/agentic_usage.py` from a local-agent-tools checkout; with neither, review your tool calls from context
   and say so. Do not open the session log yourself: that adds the cost being measured.

2. **Account for all of it.** Start from `spent`, `sub-agents`, `input` and `costliest user messages`, not
   from the findings: tool-output findings often cover a tenth of the input. For each of the most expensive messages, say what
   the work was, whether the user asked for it, and the cheapest route that would have given the same result.
   Then judge every finding. `check` means it can also have been needed work: keep it only if a cheaper route existed.

   | Look for | Question |
   | --- | --- |
   | Broken instruction | What did the user or the rules say that I did not do? Quote it. `owner_corrections` and `possible_corrections` give the times: read those messages again. |
   | Overrun | Which requests came after the goal was met, or after the user asked to stop or close? |
   | Cloud work a local tool or model could do | `sub_agents`, `many_small_reads`, reviews, summaries, searches, tests |
   | Wrong turn | Work undone, redone or thrown away because one question or check was skipped |
   | A session grown too large | `requests past that ceiling sent ... more`: usually the largest cost of all. After which finished piece of work could a fresh session have started? |
   | Round trips and size | `one_lookup_per_request`, `cache_rebuilds`, a large `fixed start` (tools and skills loaded but never used) |
   | Lost time | `long_waits`, or the user waiting on something that could run in the background |

   Name the kind, because it decides the fix:
   - **Habit:** a fitting local tool existed. Use it for the rest of this session.
   - **Instruction gap:** the tool existed, nothing pointed to it at that moment. Propose one line naming the exact command.
   - **Tool gap:** nothing local fits. Check `agentic-tools list --query WORD`; if the catalog has it, propose
     `agentic-tools install --profile PROFILE` (preview; `--apply` needs approval), else report the case.
   - **Process:** intent misread, the real target not checked, a careless step. Often the most expensive.
   - **Broken tool:** a local command failed or misled you. Run `agentic-ready` to rule out a broken install.
   - **False finding:** it does not match what you ran, for example an error that was only in text you displayed.
     Report it as a retro fault and do not learn from it.

   Media and local-model findings name the use case and the command that fits it. Treat each
   as a habit unless the command failed or was missing:

   | Finding | The job | Use instead |
   | --- | --- | --- |
   | `images` | look at a screenshot not checked locally first | `agentic-media text IMG`, `look IMG "q"`, then a `crop` |
   | `raw_device_capture` | emulator or simulator screen | `agentic-media device DIR --serial S`; `text`/`look` on a screencap |
   | `screenshot_polling` | 20+ captures to follow a flow | one recording plus `agentic-media frames` or `watch`; the accessibility tree |
   | `raw_video` | hand-run ffmpeg frames | `agentic-media frames`, `index` + `search`, `watch VIDEO "q"` |
   | `raw_pdf`, `raw_ocr` | pdftotext, mutool, tesseract | `agentic-media index`/`search`/`pages`, `agentic-media text`. Exception: the image-efficient crop comparison. |
   | `duplicate_model` | hand-started mlx/optiq/ollama model | the resident model (local-llm MCP), `agentic-llm eyes`, `watch`. Exception: the documented offline scanned-table comparison. |
   | `eyes_left_running` | eyes started, never stopped | `agentic-llm eyes stop` (frees ~19 GB) |
   | `repeated_doctor` | readiness checked again and again | one `doctor` per session |
   | `local_tool_errors` | a local tool failed: the class is in the example | sandbox_gpu/sandbox_adb: re-run unsandboxed; missing: `agentic-ready --repair`; memory: stop eyes or close emulators |
   | `timeouts` | the same slow command rerun | run it in the background and wait |
   | `large_local_outputs` | a local tool dumped 8K+ tokens | `--limit`, `--json \| jq`, read the returned paths |

   In a session that builds local-agent-tools itself, hand-run ffmpeg and mlx commands are
   how the tools get tested, so the retro does not flag them. Also check for a job the table
   lacks, such as watching an emulator by eye when a recording would do. Record it as a gap.

   **Wins.** `retro` lists a win only when a local route kept 25,000+ tokens out of context,
   measured against the raw route on the same files (whole file, every PDF page, each image,
   the full `agentic-run` log). Credit those, with their number, and nothing else: no wins
   from memory, no praise for ordinary use. A win is evidence, not applause; record it below.

   **Costs.** The local tools are judged by the same rule. `retro` lists where a local route
   hurt the session: the tool's own failures (missing command or model, local runtime refused),
   a local step redone by reading the same file whole, local output larger than the file, and
   a step of a minute or more that saved under 5,000 tokens. `net` sets tokens saved against
   tokens lost and gives the seconds lost apart, as `mixed` when both matter. Report every cost
   it lists as plainly as a win; do not explain one away, and do not add costs it did not
   measure: denied permissions, a test failing under `agentic-run` and unattributed errors are
   not the tool's fault. Each cost is a tool finding for the field report, with its fix; for a
   `net_negative` or `mixed` session say which steps the raw route would have done better. A
   wrong local answer is not visible in the logs: if one misled you, report it yourself.

3. **Learn, once.** For every mistake you confirmed:
   - A finding: `agentic-usage retro --session ID --learn NAME,NAME`. Anything the retro cannot name (a broken
     instruction, an overrun): `agentic-usage lessons --add short-name --do "One sentence with the command or check"
     --session ID`. Both keep one entry per mistake and say `new`, `known` or `repeated`; never write a second note. `not added`
     means a lesson has much the same words: read it, then count that one again, or keep both with `--new`.
   - **`after it was noted` means the note did not work.** Do not reword it. Propose what makes the mistake impossible or visible: a
     hook, a project script, a test, a default. Build it when it is inside this task's authority, otherwise ask; then
     `agentic-usage lessons --guard NAME "what stops it"`. If a guard was already there, say why it failed.
   - Your own memory, if your harness has one: keep a single entry named `token-lessons` with what
     `agentic-usage lessons` prints. Look for an entry that covers a lesson first and replace it; never append a copy.
     Without a memory, the shared rules already point to `agentic-usage lessons`. Rules files need approval.
   - `agentic-usage lessons --drop NAME` removes one that proved wrong.

4. **Act now.** Before reporting, fix what this session can still fix: stop work nobody asked for, switch to the
   local route, stop a model or job left running. Then record for the tools' developers, unprompted: `agentic-usage state`
   prints a `field_reports` file; add one entry at the top for tool gaps, broken tools, instruction gaps and local tool
   costs, in its template, with the line `agentic-usage where` prints (a working repo only as a generic `--kind`),
   a `Scope:` line (`all-agents` only when two harnesses show it), the case and the measured cost. Skip what is already
   there, and never write account names or remote URLs. `agentic-usage repeats --since DATE` lists jobs redone by hand in
   3+ sessions: script candidates. Do not edit instructions, skills or configs, or install anything, without approval.

5. **Report** in plain words, everything confirmed, largest first, nothing left out to keep it short:
   - what the session cost: sent, new, written, sub-agents, time, and how much of it no finding explains;
   - every avoidable mistake: what happened, tokens or time, what should have been done, and whether it was a repeat;
   - what looked like waste and was needed, in one line, and what you could not measure;
   - each win and each cost of the local tools that `retro` listed, and the `net` line;
   - what you changed, recorded or need a yes for, with paths;
   - whether to stay, compact or start fresh, with the tokens per request each way. Past 60% of the window of the
     model in use (the `quality ceiling` line: 120,000 of 200,000, 600,000 of 1,000,000), write the handoff and start fresh at the
     next finished piece of work. Never in the middle of one.

   Never state one total for "wasted": the costs overlap. Never invent a saving.

Numbers are estimates for tool output (characters/4, about 1,500 tokens per image) and logged counts for requests; neither is a
bill. Never trade away required evidence or verification for a smaller number.
