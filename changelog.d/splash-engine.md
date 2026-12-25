- **Added: one faster local model for every job (optional, tested on 64 GB).** `SIDEKICK_ENGINE=splash
  scripts/local-sidekick.sh setup` serves Qwen4-35B 4-bit on the Splash engine. `ask-local`, `ask-local --think` and the
  UI agents each send the settings that tested best for their work. The default setup is unchanged.
- **Changed: a `SIDEKICK_ENGINE` in the per-user settings file is now used;** before, that file was read too late.
