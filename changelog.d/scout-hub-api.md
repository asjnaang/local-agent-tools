- **Fixed: `agentic-scout scan` works again.** The hub stopped accepting one field the scout asked for, so every scan
  ended in "HTTP Error 400", and it ignored the filter for the MLX or GGUF list. Scans now read the right list again,
  and the download size comes from the hub's own weight size.
