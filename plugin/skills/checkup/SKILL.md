---
name: checkup
description: Show where this machine's local-agent-tools setup stands and what to improve for its memory, disk, local models and helper tools. Use when the user asks how well the tools work here, after setup, or when the session-start note suggests a checkup.
---
# Checkup

1. If `agentic-checkup` is not on PATH, use `~/.local/bin/agentic-checkup`. If that is missing too, the tools are missing or older than this plugin: offer
   `/local-agent-tools:setup` (or `agentic-ready --repair`) and stop.
2. Run `agentic-checkup` (about a minute; it runs the deterministic benchmarks and reads this
   machine's hardware and configuration). It writes only under `temp/benchmarks/` in
   the checkout (gitignored): its report and the benchmark rows later runs compare with. Add `--quick` if the user is in a hurry.
3. Show the report: it opens by itself on a Mac; otherwise give the user the path from the last line it
   prints. In your reply, give the headline (tokens saved, cases passed) and the top suggestions
   in one sentence each, with the command each proposes. The list is ranked: anything broken comes first.
4. Run a suggested command only after the user says yes to that command: several download models,
   install packages or change agent settings.
5. Something in the report looks wrong? Offer to draft an issue for the project, without paths,
   usernames or machine names.
