- **Changed: `agentic-ask` reads long files part by part.** Files that do not fit one request were cut at 60,000 bytes or refused.
  Now the model is asked about each part and the answers are joined, with the original line numbers. The output says so, and names
  parts that were not read or not answered. Answers that cannot be joined safely are shown apart. `--no-split` keeps one request.
