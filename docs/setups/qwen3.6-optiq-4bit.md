# The reference setup: Qwen3.6-35B-A3B OptiQ 4-bit

What the local agents run by default, exact enough to rebuild it later. Use it to go back
after trying another default, or to give a new model a fair opponent. The layers are those of the
[learn guide](../learn/README.md).

This record keeps the exact versions that were measured, so it falls behind on updates by design. Rebuild it to compare,
not for daily use. Three of its packages have published security advisories: filelock 4.2.12 (fixed in 4.3.0),
pypdf 7.1.1 (7.2.0) and transformers 5.12.1 (5.25.0).

[The next lock](qwen3.6-optiq-4bit.next.lock) is the same setup with filelock 4.7.0 and pypdf 7.4.2, and nothing else
changed. It has not been measured yet: run the suites of step 4 with it, and it replaces the record when they hold.
transformers has to wait, because no mlx-optiq release up to 0.9.7 (January 2, 2027) accepts 5.13 or newer. Its advisory is about
`transformers serve`, which this setup never starts.

Two files belong to it: [the package lock](qwen3.6-optiq-4bit.lock) (every package of the engine, with hashes) and
[the weight checksums](qwen3.6-optiq-4bit.sha256).

## The stack

| Layer | What runs |
| --- | --- |
| Hardware and OS | Apple Silicon, 64 GB tier; macOS 27.3. No GPU memory limit is changed |
| Backend | Metal, through `mlx-metal` 0.32.4 |
| Framework | MLX 0.32.4 |
| Weights | `mlx-community/Qwen3.6-35B-A3B-OptiQ-4bit`, revision `e8afb2489d50f5453bb327e8a6b44d5ab767d51a`, 23.5 GB |
| Engine | mlx-optiq 0.8.4 on mlx-lm 0.32.2, Python 3.14.0 |
| Server | `optiq serve` behind `bin/llm_on_demand.py`, on 127.0.0.1:8080 |
| Agents | the web and desktop UI agents, `ask-local`, `agentic-llm`, `agentic-media` |

**Weights.** A mixture of experts with about 3B active parameters per token. The quantization is mixed: 4-bit by
default, 8-bit for the layers OptiQ found sensitive. The same folder holds the draft head (`optiq/mtp.safetensors`), the
vision part (`optiq/optiq_vision.safetensors`) and the chat template. An `:think` or `:no-think` ending on the model
name switches reasoning.

## Server

```bash
optiq serve --model mlx-community/Qwen3.6-35B-A3B-OptiQ-4bit --host 127.0.0.1 --port PORT \
  --mtp --prompt-cache-bytes 4294967296
```

`scripts/local-sidekick.sh start` runs this as the login agent `com.local.sidekick`, with `HF_HUB_OFFLINE=1`.
`llm_on_demand.py` holds port 8080, loads the model with the first request and unloads it after 900 idle seconds.

What the engine chooses when no flag is given, read from its log:

| Setting | Value |
| --- | --- |
| Draft depth (MTP) | 2 |
| Conversation cache (KV) | 16-bit floats. The `kv_config.json` in the weights is **not** used |
| Context | a cap that follows free memory |
| Parallel requests | 8 decoding, 2 reading prompts; fewer when memory is short |
| Saved prompts | 4 GB, from the flag. The log prints the engine's own default (9.60 GB); ignore that line |

## What each tool sends

A value in the request replaces the server's default, so these matter as much as the flags. All of them send
`enable_thinking: false` unless `--think` is given. None sends `top_p`, `top_k` or `presence_penalty`.

| Tool | Temperature | Longest reply |
| --- | --- | --- |
| Web UI agent (`scripts/local-web-agent.py`) | 0 | 200 tokens |
| Desktop and Android UI agent (`scripts/local-ui-agent.py`) | 0 | 120 tokens |
| `ask-local` | 0.2 | 800, or 8000 with `--think` |
| Screenshots (`bin/eyes_client.py`) | 0 | 150 tokens |

These differ on purpose from the model card, which recommends temperature 0.7, top-p 0.8, top-k 20 and presence
penalty 1.5 without thinking. Short JSON steps did better without randomness. The machine-readable copy is
[`qwen3.6-35b-a3b-optiq-4bit.json`](../../benchmarks/models/qwen3.6-35b-a3b-optiq-4bit.json).

## Models beside it

They run in a second environment: Python 3.12, mlx-vlm 0.8.1, mlx-lm 0.32.0, MLX 0.32.4, all pinned with hashes in
[`requirements-llm.lock`](../../requirements-llm.lock).

| Job | Model | Revision |
| --- | --- | --- |
| Screenshots and click targets, port 8091 (non-commercial licence) | `mlx-community/Holo4-27B-4bit` | `283f48d71c53efbfc9bdfea7eb71072661ffd9c7` |
| Video clips | `mlx-community/Qwen3.6-35B-A3B-4bit` | `38740b847e4cb78f352aba30aa41c76e08e6eb46` |
| Several clips in one go | `mlx-community/Qwen3-VL-8B-Instruct-4bit` | `defcdea7cc7a4b0858fea563cbbce171d328e457` |
| Hard scanned tables | `mlx-community/Unlimited-OCR-2-4bit` | `ac04b808479927cc42ea82e06f55ebecd2b0a623` |

## Tools the agents drive

agent-browser 0.43.0 (web pages, VS Code), cua-driver 0.51.5 (Mac apps, Android Studio; the desktop agent at the commit
below does not work fully with 0.86), Android platform tools, and ffmpeg 9.0.2. Tested with VS Code 1.151.1 and Android Studio 2026.2. The agents' own code is part of the setup: their
prompts and app notes were written while this model was running. Commit `f474cd6` is the state described here.

## Rebuild it

1. Check out this repository at the commit above and run `./install.sh`.
2. Install the engine **with the lock**. The engine's version alone is not enough: its other 71 packages would be
   whatever is newest that day.

   ```bash
   LOCK=docs/setups/qwen3.6-optiq-4bit.lock
   uv tool install --force --python 3.14.0 --constraints "$LOCK" mlx-optiq==0.8.4
   ```

3. Download the exact weights and compare them with the checksums:

   ```bash
   DIR=$(hf download mlx-community/Qwen3.6-35B-A3B-OptiQ-4bit --revision e8afb2489d50f5453bb327e8a6b44d5ab767d51a --quiet)
   SUMS=$PWD/docs/setups/qwen3.6-optiq-4bit.sha256
   (cd "$DIR" && grep -v '^#' "$SUMS" | shasum -a 256 -c)
   mkdir -p "$DIR/../../refs" && printf %s "$(basename "$DIR")" > "$DIR/../../refs/main"
   ```

   The last line matters: a download by revision leaves no `refs/main`, and the server, which runs offline, then cannot
   find the model by its name.

4. Start it with `scripts/local-sidekick.sh start`, then run the `ui`, `ui-vscode`, `ask` and `traps-model` suites of
   `benchmarks/record.py`.

Do not use `local-sidekick.sh setup` to go back: it installs the engine without the lock.

## Keep before you switch

A package index or a model page can disappear. Before you make another model the default, keep on your own disk:

- the weights folder above (23.5 GB), and those of the models beside it that you use;
- the engine's packages, about 150 MB, saved for an install without a network:

  ```bash
  python3.14 -m pip wheel --require-hashes -r docs/setups/qwen3.6-optiq-4bit.lock -w wheels
  uv tool install --force --python 3.14.0 --no-index --find-links wheels --constraints docs/setups/qwen3.6-optiq-4bit.lock mlx-optiq==0.8.4
  ```

Use `pip wheel`, not `pip download`: `pygame` has no ready-made package for Python 3.14, and its source cannot be built
without a network.

A later macOS can still break an old MLX. If the engine no longer starts, use the oldest newer MLX that does, and run the
suites before trusting it: that is a new setup, not this one.
