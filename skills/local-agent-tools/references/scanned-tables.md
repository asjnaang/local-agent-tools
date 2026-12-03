# A second reading for scanned tables

Start with embedded PDF text. If a scanned table has a disputed value, check the native document cell and its source crop. When OCR loses several values or their row associations, a cached Unlimited-OCR-2 snapshot can provide a second transcription of the page, including table markup.

Render the source page once at 144 dpi with `agentic-media render INPUT.pdf PAGE OUTPUT.png --dpi 144`. The following shell fragment takes that PNG as `page`. It uses the pinned MLX snapshot if present and writes the full answer and diagnostics to a fresh directory. Keep the PDF filename, page number and rendered image alongside any findings.

```sh
page=OUTPUT.png
hub=${HF_HUB_CACHE:-${HUGGINGFACE_HUB_CACHE:-${HF_HOME:-${XDG_CACHE_HOME:-$HOME/.cache}/huggingface}/hub}}
python=${AGENTIC_VLM_PYTHON:-${AGENTIC_LLM_HOME:-$HOME/.local/share/agentic-llm}/.venv/bin/python}
(
  set -eu
  evidence=$(mktemp -d)
  echo "OCR evidence in $evidence"
  HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 "$python" -m mlx_vlm.generate \
    --model "$hub/models--mlx-community--Unlimited-OCR-2-4bit/snapshots/ac04b808479927cc42ea82e06f55ebecd2b0a623" \
    --image "$page" --prompt 'Multi page parsing.' \
    --max-tokens 1200 --temperature 0 > "$evidence/page.txt" 2> "$evidence/diagnostics.txt"
)
```

Unlimited-OCR-2 is an optional specialist. If the exact snapshot is missing,
ask before downloading. With the same `hub` and `python` variables, the MLX
runtime's Hub client can populate the shared cache at the tested revision:

```sh
"$python" -c 'import sys; from huggingface_hub import snapshot_download; snapshot_download("mlx-community/Unlimited-OCR-2-4bit", revision="ac04b808479927cc42ea82e06f55ebecd2b0a623", cache_dir=sys.argv[1])' "$hub"
```

Inspect the saved result as text. Check that the requested row and its headers are present, column and row spans align, and the table has a closing tag. A token cap can leave a partial table. Use a smaller crop with its headers if needed. An empty field or a plausible number still needs a pixel check.

On one W3C example rendered at 144 dpi and one generated stock table, the model recovered all 24 checked numeric or intentionally empty cells in their expected positions. Native document OCR recovered 13. The two model processes took 13.04 and 4.25 seconds including startup, so keep native extraction first. These observations use mlx-vlm 0.8.1 on Apple Silicon. They do not measure general document accuracy. [W3C sample](https://www.w3.org/WAI/WCAG21/working-examples/pdf-table/table.pdf) · [Pinned MLX model card](https://huggingface.co/mlx-community/Unlimited-OCR-2-4bit/tree/ac04b808479927cc42ea82e06f55ebecd2b0a623)
