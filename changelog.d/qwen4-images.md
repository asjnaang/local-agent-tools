- Qwen4 on Splash (64 GB build) now also reads screenshots and video, so no second model loads for them.
  `local-sidekick.sh setup` downloads its 0.9 GB image file; `agentic-media look`, `agentic-media watch` and the
  `--eyes` checks use the running server, and `agentic-llm eyes start` says so instead of loading another model.
  Click targets use the format Qwen was trained on: 40 of 40 drawn buttons hit and 20 of 20 missing ones reported as
  missing (before: 11 of 24 hit). Video goes as timed frames 640 pixels wide: 19 of 20 scored clips right in 5.8 s each.
  Run `scripts/local-sidekick.sh setup` once after updating; until then the server keeps serving text only.
