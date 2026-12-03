# Mac public readiness

The default goal is that someone can run setup, restart their coding agent, and
ask it to inspect a failure, PDF, or screenshot using ordinary language. The core
tools need no model weights. Native OCR and local models depend on machine
capabilities.

## Delivery rules

1. Keep portable workflow guidance in the existing managed rules block and
   router skill. Teach agents to select local tools first, keep evidence on disk,
   and verify the result. Preserve existing routing, user edits, and protected
   instruction files. Keep narrower recipes in their skills.
2. Setup and `agentic-ready --core` use the same core health checks. Setup runs
   a small local source lookup, describes missing PATH or optional features,
   shows the agent files it handled, and offers three ordinary starter prompts.
   Optional model downloads require an explicit choice.
3. Setup offers no scheduled reinstall. Previously installed scheduled checks
   can still report problems. Keep repeat install and uninstall safe.
4. Check a fresh Apple Silicon install before publication, including the
   system-Python entry point, fresh dependencies, repeat install, and uninstall.
   Run the browser fixture, efficiency and test suites, and the publication scan
   on the final release history. File discovery and sample execution establish
   availability. Check actual tool selection separately.

## Mac configurations

| Machine | Default experience |
|---|---|
| 16 GB Apple Silicon | Core tools with zero model downloads. Add one small model only for a measured need. |
| 24–36 GB Apple Silicon | Same core. Try one optional model at a time and include host memory, startup, and verification in comparisons. |
| 48–64 GB+ Apple Silicon | Same core. Evaluate resident text and on-demand vision or video separately. Check current memory and swap at runtime. |
| Older macOS on Apple Silicon | PDF text, logs, source lookup, and images. Report native OCR availability separately. |
| Intel Mac | Evaluate a portable core before claiming support. |

## Evidence still to collect

- Compare identical ordinary prompts in fresh agent sessions with and without
  the managed block. Record completion, whether each agent picked the local
  command, fallback, and token usage when available. Get approval before paid
  runs. Keep fixtures and reports local.
- Measure startup, peak memory, swap and answer checks on each supported
  hardware tier before turning the estimates into recommendations.
- After Mac coverage, evaluate the portable core on Linux, then Windows last.
  Native OCR and models on other platforms are separate decisions.
