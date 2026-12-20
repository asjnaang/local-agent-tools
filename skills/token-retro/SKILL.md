---
name: token-retro
description: Use when asked for a retro, token review or self-check of a session. Measures this agent's own avoidable token cost from local logs, names the local tool that would have avoided it, credits only large measured savings worth keeping, records lessons and reports improvements.
user-invocable: true
---

# Token retro

Review your own session with local tools, learn from it, and report what would
have been cheaper without losing quality. The analysis runs locally; only counts,
command names and file basenames reach your context.

1. **Measure.** Name your harness (`claude`, `codex` or `grok`) and run:

   ```sh
   agentic-usage retro --harness HARNESS --cwd "$PWD" --save
   ```

   `--session ID` picks another session; `--json` gives fields for `jq`. Without
   the installed CLI, run `python3 bin/agentic_usage.py` from a local-agent-tools checkout.
   `--save` prints where the history went, or fails loudly if it could not be written.
   If neither exists (cloud session), or your harness is not one of those three,
   say so and review your tool calls from context; propose a parser for that
   harness in `bin/agentic_usage.py` as a tool gap. Do not open the session log yourself: that re-adds the cost being measured.

2. **Explain each finding.** Decide which kind it is:
   - **Habit:** a fitting local tool existed (`agentic-code`, `agentic-run`,
     `agentic-media`, `rg` ranges). Switch to it for the rest of this session.
   - **Tool gap:** nothing local fits. Check `agentic-tools list --query WORD`
     and `agentic-tools show ID`. If the catalog has it but it is missing, propose
     `agentic-tools install --profile PROFILE` (preview only; `--apply` needs the
     user's approval). If the catalog lacks it, propose a catalog entry and recipe
     (a local-agent-tools issue or PR) with the concrete case.
   - **Instruction gap:** the tool existed but nothing pointed to it at that moment.
     Propose a one-line rule naming the exact command for the router skill or
     the user's global rules file. Rules that name a command change behavior; general advice does not.

   - **Process:** the waste came from misreading intent, skipping verification on
     the real target, or a careless git step. Name the moment one question or check
     would have saved it; these often cost more than any tool finding.
   - **Broken tool:** a local command failed or misled you (wrong syntax, false
     result, missing output field). Run `agentic-ready` to rule out a broken install.
   - **False finding:** check each example against what you actually ran. A denial, error or
     test run that only appeared in text you displayed (a fixture, a diff, a search hit) is a
     broken retro, not a habit: report it with that example and do not record a lesson from it.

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

3. **Record.** Do this unprompted; the next agent and the developers learn only from
   what is written down.
   - Tooling findings (tool gaps, broken tools, instruction gaps): run
     `agentic-usage state` and append one entry at the top of the `field_reports`
     file it prints, using the template in that file. Tell the user the path. Include the concrete case,
     the measured cost and what would have helped. Skip findings already listed.
   - Every entry, here and in the tooling `FIX-LOG.md`, starts with the line `agentic-usage where`
     prints (an improvement repo's name, path and branch; for a working repo only a generic
     kind, given with `--kind`) and a `Scope:` line: `all-agents`, `<harness>-only` or
     `<project kind>-only`, with the evidence. A miss seen only in one harness is
     fixed in that harness's own rules file; it becomes `all-agents` once a second harness
     shows it. Never write a git remote URL or account name into these records.
   - Project findings (missing run/test/device scripts, unclear docs that cost a
     round trip): list them for the user; working repos keep no fix log.
   - Repeated work: run `agentic-usage repeats --since <30 days ago>`. A job you or other
     sessions redid by hand in 3+ sessions goes in the field report as a script candidate.
   - Habits: add each to the `instincts` file `agentic-usage state` prints, as a candidate
     with trigger, action, date and the retro numbers as evidence. Mark one `accepted` only
     after it helped in a second session.
   - Wins: a win that matches an `instincts` candidate is that second session; add the numbers
     and mark it `accepted`. A win with no instinct yet becomes a candidate.
   Do not edit instructions, skills or configs, or install anything, without approval.

4. **Report in 15 lines or fewer:**
   - first, the `this session:` line (`agentic-usage retro --cwd "$PWD" --line`, or `line` in `--json`);
   - requests, peak context and re-read per request, compared with the previous retro;
   - the top three avoidable costs, each with its fix;
   - what worked well: each win `retro` listed, with the tokens it saved (omit when none);
   - what the local tools cost: each cost `retro` listed and the `net` line (omit when none);
   - local tools used versus raw reads;
   - what you recorded and where; proposed installs or rule updates with expected effect;
   - the `restart` object and any `context_restart` finding: stay, `/compact`, or write the handoff and start fresh,
     with the tokens per request each way (`context_now` against `restart_estimate`). Restart when the work changed or the
     context passed the quality ceiling (60% of the window), not because the session is long. The window comes from the session's model id when the log records it (`window_source: model`), otherwise from
     the peak (`peak`); `AGENTIC_CONTEXT_WINDOW` (`declared`) overrides both. Quote `context_now`, `restart_estimate` and
     `saving_per_request`: the trade-off in tokens per request, not a fixed "start fresh". A phase change is a new repo, a new
     `gitBranch`, or a new folder of files with no overlap with the earlier ones, and only if the earlier work never returns to it.
   - the `costly` object and any `costly_session` finding: a costly session (peak context above 200,000 tokens, `AGENTIC_COSTLY_PEAK` overrides) that `context_restart` left alone, with its re-read total and the per-request saving of a fresh start.

For trends across sessions: `agentic-usage tools --since YYYY-MM-DD --harness HARNESS`.
Numbers are estimates (characters/4, about 1,500 tokens per image), not billing.
Never trade away required evidence or verification for a smaller number.
