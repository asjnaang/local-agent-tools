- **Added: a 36 GB build of the Splash option.** On Macs from 36 to 63 GB, `SIDEKICK_ENGINE=splash
  scripts/local-sidekick.sh setup` serves Qwen4-35B `UD-IQ4_XS` with a 32K context and a 24 GB memory cap; 64 GB Macs get
  the same command as before. On one 36 GB Mac it answered 29 and 30 of 30 hard questions and 18 and 19 of 19 hard UI
  tasks, against 26, 24 and 8 for Qwen3.6. `agentic-long` refuses to run on it and says why: its history needs 64K.
- **Changed: from 36 GB, UI agents and `ask-local` use Qwen3.6-35B-A3B OptiQ, not Qwen3-8B** (was 48 GB). On a 36 GB Mac
  Qwen3.6 answered 26 of 30 hard questions where Qwen3-8B answered 15.
