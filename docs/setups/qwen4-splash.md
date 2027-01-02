# One model for every job: Qwen4-35B 4-bit on Splash

An option for a 64 GB Mac, with a [smaller build for 36 GB](#the-36-gb-build). One server answers `ask-local`, drives the UI agents and does long jobs,
each with its own settings. The default for a new install stays the [reference setup](qwen3.6-optiq-4bit.md).

## The stack

| Layer | What runs |
| --- | --- |
| Hardware and OS | Apple Silicon, 64 GB tier; macOS 27.3. No GPU memory limit is changed |
| Weights | `unsloth/Qwen4-35B-A3B-GGUF`, `UD-Q4_K_XL`, revision `3260a77d6f04ad2a5b227b1915b6a1d148140fad`, 36.2 GB, Apache-2.0 |
| Draft model | `incoai/Qwen4-35B-A3B-DFlash2`, revision `c5a9152602aa9af9165e518f1df3aa09688217fe` |
| Images | `mmproj-F16.gguf` from the same revision, 0.9 GB (64 GB build only) |
| Engine | Splash 1.9.1. M3 or newer: the official build. M1 and M2: the unofficial build `1.9.1-m1.1` |
| Server | `splash serve` behind `bin/llm_on_demand.py`, on 127.0.0.1:8080, unloaded after 900 idle seconds |

Checksums (SHA-256):

```text
df7f699db92f4950ec820c89925eb40d912ea6a4c3f0388610b37ffe8a9421e6  Qwen4-35B-A3B-UD-Q4_K_XL-00001-of-00002.gguf
419b93856e79a6f2338160d98d3b6b75042c57786af92c3010405b7b808dc4b4  Qwen4-35B-A3B-UD-Q4_K_XL-00002-of-00002.gguf
3805de49141d2695d7d399ec67766b9f9d9b5f7b00050c1f3e78b3793be77ac6  mmproj-F16.gguf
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
  --offline --mmproj MMPROJ --no-webui --max-context 64K --default-reasoning-effort none --host 127.0.0.1 --port PORT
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

Measured against the reference setup on a 64 GB and a 36 GB Mac: [BENCHMARKS.md](../../BENCHMARKS.md#local-models).

## The 36 GB build

From 36 GB up to 63 GB, `scripts/local-sidekick.sh` serves a smaller build (`bin/llm_roster.py` picks it by memory):

| | 64 GB build | 36 GB build |
| --- | --- | --- |
| Weights | `UD-Q4_K_XL`, 36.2 GB | `UD-IQ4_XS`, 32.0 GB, same revision |
| Context | 64K | 32K |
| Memory cap | none | `--max-memory 24G` |
| Jobs | ask, think, UI, long | the same; long jobs keep a shorter history and send 8000-token replies |

```text
9ac1d6d207656af457571f7acd06896f0af1a71c40cd14ea1c99d2c1d2bd1832  Qwen4-35B-A3B-UD-IQ4_XS-00001-of-00002.gguf
419b93856e79a6f2338160d98d3b6b75042c57786af92c3010405b7b808dc4b4  Qwen4-35B-A3B-UD-IQ4_XS-00002-of-00002.gguf
```

It uses about 33 GB at its peak, so close other model apps (LM Studio, oMLX) first.
Long jobs use the most memory: quit Android emulators and virtual machines too. Give `agentic-long` a check command, because the
model does not always say when it is done.

## Limits

- The full build is tested on one 64 GB Mac, the [36 GB build](#the-36-gb-build) on one 36 GB Mac. Below 36 GB nothing is set up.
- The 64 GB build reads screenshots, and video as timed frames (Splash has no video input for this model). It can take an
  enabled grey button for a disabled one. The 36 GB build reads text only: there, screenshots and video stay with the
  [models beside it](qwen3.6-optiq-4bit.md#models-beside-it).
- Without thinking the model fails a three-step wizard; high effort is slow in UI work. For long jobs, low effort is two to three
  times faster but less thorough.
- What it still gets wrong: tracing code whose functions keep values from a loop, and relative paths through links.

## Avoid this

- **Another click format.** Ask for `point_2d` from 0 to 1000 together with a `visible` field, as `agentic-media look --point`
  does. Without `visible` the model points at controls that are not on the screen.
- **Large video frames.** `agentic-media watch` sends 640-pixel frames, two a second. Zoom in with `--start` and `--end` for small
  text, instead of sending every frame larger.
- **A dense table shrunk to 1280 pixels.** The model picks the wrong row. `look` shrinks only screenshots up to 1920 pixels; for a dense
  one, crop first or set `AGENTIC_EYES_MAX_SIDE=0`.
- **Asking `watch` about small, pale or very slow movement.** It needs enough pixels to change between two samples a second. Measured on
  1280x800 recordings: a dark 40-pixel square crossing the board in up to 80 seconds is covered from before it starts, a 30-pixel one
  is never seen as movement, and a pale 80-pixel one only when it crosses in about 3 seconds.
  `agentic-media frames FILE DIR --even 6` always shows first to last.
- **Expecting `watch` to skip something large that never repeats**, such as a fast 72-pixel counter or a webcam picture. It counts as
  movement, so the whole recording goes to the model. Limit it with `--start` and `--end`. A small loading spinner is skipped.
