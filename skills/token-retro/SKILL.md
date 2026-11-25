---
name: token-retro
description: Use when asked for a retro, token review or self-check of a session. Measures this agent's own avoidable token cost from local logs, names the local tool that would have avoided it, records lessons and reports improvements.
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

3. **Record.** Do this unprompted; the next agent and the developers learn only from
   what is written down.
   - Tooling findings (tool gaps, broken tools, instruction gaps): run
     `agentic-usage state` and append one entry at the top of the `field_reports`
     file it prints, using the template in that file. Tell the user the path. Include the concrete case,
     the measured cost and what would have helped. Skip findings already listed.
   - Project findings (missing run/test/device scripts, unclear docs that cost a
     round trip): append an open item to that project's `docs/FIX-LOG.md`.
   - Repeated work: run `agentic-usage repeats --since <30 days ago>`. A job you or other
     sessions redid by hand in 3+ sessions goes in the field report as a script candidate.
   - Habits: add each to the `instincts` file `agentic-usage state` prints, as a candidate
     with trigger, action, date and the retro numbers as evidence. Mark one `accepted` only
     after it helped in a second session.
   Do not edit instructions, skills or configs, or install anything, without approval.

4. **Report in 15 lines or fewer:**
   - requests, peak context and re-read per request, compared with the previous retro;
   - the top three avoidable costs, each with its fix;
   - local tools used versus raw reads;
   - what you recorded and where; proposed installs or rule updates with expected effect;
   - whether to write a handoff and start a fresh session now (`long_session`).

For trends across sessions: `agentic-usage tools --since YYYY-MM-DD --harness HARNESS`.
Numbers are estimates (characters/4, about 1,500 tokens per image), not billing.
Never trade away required evidence or verification for a smaller number.
