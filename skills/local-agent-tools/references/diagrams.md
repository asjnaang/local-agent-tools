# Mermaid diagrams in plans and design docs

A Mermaid block that does not parse shows the reader an error box instead of the diagram, and
nothing in the text tells you. Before showing a plan, design doc or `show-me` page, render its
blocks locally:

```sh
agentic-code diagrams docs/plans/feature.md          # one or more Markdown files
agentic-code diagrams plan.md --timeout 120          # seconds per diagram (default 60)
```

Each fenced block (` ```mermaid ` or `~~~mermaid`) is rendered by mermaid-cli. The output is one
line per block, `file:fence-line block N ok|FAILED`, then the parser message with the file line of
the error; a final line gives the count. Fix every FAILED block and rerun; do not show the document
until the exit status is 0. Fences quoted inside a longer fence (a doc that explains the syntax) are
not rendered.

| Exit | Meaning |
| ---: | --- |
| 0 | every block renders, or the file has none |
| 1 | at least one block has a syntax error or an unclosed fence |
| 2 | the check could not run: no `mmdc`, no Chrome or Chromium, a browser launch failure, a timeout, a missing file |

Exit 2 is not a verdict on the diagram. The hint names the fix.

This is opt-in because it needs Node and a Chrome or Chromium that is already installed (no browser
is downloaded). Preview with `agentic-tools install --profile diagrams`; install with `--apply`
when the owner agrees. The check finds Chrome in the usual macOS and Linux locations; set
`PUPPETEER_EXECUTABLE_PATH` to use another. Rendering needs a browser start per diagram, about one
second each once warm, so check the document once before showing it, not after every edit.
