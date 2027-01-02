- **Changed: `agentic-ask` reads long files part by part.** Files that do not fit one request were cut at 60,000 bytes or refused.
  Now the model is asked about each part alone and the output shows the answers by part, with the original line numbers. It names
  parts that were not read or not answered. `--no-split` keeps one request.
