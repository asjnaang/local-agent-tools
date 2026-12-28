- **`agentic-ask --split`** answers from files that are too long for one request: it asks about each part, keeps the original
  line numbers and joins the answers. A part without an answer, or with one that was cut short, is named; when the joined answer is not
  whole, the separate ones are shown. Without it, long files are cut or refused as before, and the message now names the option.
