# One model for every job: Qwen4-35B 4-bit on Splash

An option for a 64 GB Mac, checked on 2026-12-25. One server answers `ask-local`, drives the UI agents and does long jobs,
each with its own settings. The default for a new install stays the [reference setup](qwen3.6-optiq-4bit.md).

## The stack

| Layer | What runs |
| --- | --- |
| Hardware and OS | Apple Silicon, 64 GB tier; macOS 27.3. No GPU memory limit is changed |
| Weights | `unsloth/Qwen4-35B-A3B-GGUF`, `UD-Q4_K_XL`, revision `3260a77d6f04ad2a5b227b1915b6a1d148140fad`, 36.2 GB, Apache-2.0 |
| Draft model | `incoai/Qwen4-35B-A3B-DFlash2`, revision `c5a9152602aa9af9165e518f1df3aa09688217fe` |
| Engine | Splash 1.9.1. M3 or newer: the official build. M1 and M2: the unofficial build `1.9.1-m1.1` |
| Server | `splash serve` behind `bin/llm_on_demand.py`, on 127.0.0.1:8080, unloaded after 900 idle seconds |

Checksums (SHA-256):

```text
df7f699db92f4950ec820c89925eb40d912ea6a4c3f0388610b37ffe8a9421e6  Qwen4-35B-A3B-UD-Q4_K_XL-00001-of-00002.gguf
419b93856e79a6f2338160d98d3b6b75042c57786af92c3010405b7b808dc4b4  Qwen4-35B-A3B-UD-Q4_K_XL-00002-of-00002.gguf
9b707b7f542bedc150929ccaa303f1d9a86214d9ea8dabdb24f09189373881a1  model.safetensors (draft)
0324fd6506e270c3aedfb58992d5a6deb92b7e009be2ebbce006faca3c14223d  splash-1.9.1-m1.1-arm64-macos26.tar.gz (M1 and M2)
```

## Set it up

1. Install Splash yourself; nothing here does it for you.
   - M3 or newer: `brew install incoai/tap/splash`.
   - M1 or M2: the [unofficial build](https://github.com/paperniuk/splash/releases/tag/1.9.1-m1.1). It is mostly one person's
     work, so compare the checksum, and run it without outside network access if you can. The toolkit looks for a command
     named `splash-m1` first (`SIDEKICK_SPLASH` names another), then `splash`.
2. Run `SIDEKICK_ENGINE=splash scripts/local-sidekick.sh setup`. It downloads the two models at the revisions above and
   starts the server.
3. To keep the choice, put `SIDEKICK_ENGINE=splash` in `~/.config/local-agent-tools/env`.

**Go back:** remove that line and run `scripts/local-sidekick.sh start`. The default model must still be on the disk.

## Server

```bash
splash serve --model unsloth/Qwen4-35B-A3B-GGUF:UD-Q4_K_XL --model-dir FIRST_GGUF --draft-model DRAFT_FOLDER \
  --offline --language-only --no-webui --max-context 64K --default-reasoning-effort none --host 127.0.0.1 --port PORT
```

`--default-reasoning-effort none` is for clients that name no thinking setting; without it they get this model's own
default, which thinks at length.

## What each job sends

The values live in `skills/local-agent-tools/references/llm-roster.json` (`jobs`), and the tools send them by themselves.

| Job | Thinking | Temperature, top-p, top-k | Longest reply |
| --- | --- | --- | --- |
| `ask-local` | off | 0.7, 0.8, 20, presence penalty 1.5 | the tool's |
| `ask-local --think` | low | 1.0, 0.95, 20 | 8000 tokens |
| UI agents | low | 1.0, 0.95, 20 | 3000 tokens |
| `agentic-long` | high | 1.0, 0.95, 20 | 16000 tokens |

Send `reasoning_effort` or `enable_thinking`, never both: the server answers with an error 500.

## Results

One Mac of the 64 GB tier, 2026-12-25, against the [reference setup](qwen3.6-optiq-4bit.md) (Qwen3.6 on OptiQ). Every failed
answer was read before it was counted.

| Test | Qwen4 on Splash | Qwen3.6 on OptiQ |
| --- | --- | --- |
| `ask`: 8 questions over code, logs and documents | 8 of 8, twice | 7 of 8, about 164 s |
| `traps-model`: 14 traps in text, images and video | 14 of 14, 35-39 s | 14 of 14, 46-50 s |
| 20 UI tasks in web pages, VS Code, Android Studio, Android and a test tool | 20 in 386 s (one run) | 17 to 18 in 504-540 s |
| 24 more UI tasks | 24 in 215 s (one run) | 24 |
| `hard`: 30 seeded questions with thinking, seed 1 | 29 in 179 s | 24 in 1404 s |
| `ui-hard`: 19 web tasks, final agent | 19 and 18, 304 and 249 s | 9 in 565 s |
| `long`: 21 planted bugs, by hidden tests | 21 in 683 s | 7 when its 25 minutes were up |
| `long`: a program from a specification, 23 hidden tests | 23 in 25 minutes | 0 when its 25 minutes were up |

For long jobs there is no tested second model; the same model
with low effort is the fallback.

Decoding ran at 88-98 tokens a second with low thinking. The same weights on llama.cpp gave the same scores and took about
1.8 times as long. One Qwen3.6 answer in `hard` is counted as right that a too strict check had refused.

## Limits

- Tested on one 64 GB Mac. Smaller Macs need a smaller build of the weights and less context, which is not set up here.
- The model reads text only here. Screenshots and video stay with the [models beside it](qwen3.6-optiq-4bit.md#models-beside-it).
- The lead in UI tasks rests on a few long tasks, and the agents were improved on some of the same tasks.
- Without thinking the model fails a three-step wizard; high effort is slow in UI work. For long jobs, low effort was two to three
  times faster and missed 2 of the 23 checks of the specification.
- What it still gets wrong: tracing code whose functions keep values from a loop, and relative paths through links.
