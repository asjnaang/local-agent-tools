# Third-party dependencies

This project is MIT-licensed ([LICENSE](LICENSE)); that does not replace any third-party
license. Every dependency installed by default is permissively licensed. Exact versions and
hashes are in `requirements.lock`; CI checks them against an allowlist of licenses
(`scripts/check-licenses.py`). A PR that adds a dependency must keep that check green.

| Dependency | Role | License source |
| --- | --- | --- |
| pypdfium2 / PDFium (reviewed exception in `scripts/check-licenses.py`: no SPDX expression in its metadata) | PDF text extraction and page rendering | [Apache-2.0 or BSD-3-Clause](https://github.com/pypdfium2-team/pypdfium2#licensing); PDFium [BSD-3-Clause](https://pdfium.googlesource.com/pdfium/+/main/LICENSE) |
| trafilatura and its locked dependencies (optional, `requirements-web.lock`; reviewed exceptions in `scripts/check-licenses.py` for lxml, pytz, tzdata, charset-normalizer, certifi and regex) | Web page main text (`agentic-media web`) | [Apache-2.0](https://github.com/adbar/trafilatura/blob/master/LICENSE); dependencies BSD-3-Clause, MIT, Apache-2.0, except certifi (MPL-2.0, unmodified CA bundle) and regex (Apache-2.0 AND CNRI-Python) |
| MarkItDown with its docx, pptx and xlsx extras (optional, `requirements-office.lock`; licences without an SPDX expression are reviewed exceptions in `scripts/check-licenses.py`) | Word, PowerPoint, Excel and EPUB text (`agentic-media index/search`) | [MIT](https://github.com/microsoft/markitdown/blob/main/LICENSE); dependencies MIT, BSD, Apache-2.0 and PSF, except certifi (MPL-2.0, unmodified CA bundle) |
| Pillow | Image handling | [Pillow license](https://github.com/python-pillow/Pillow/blob/main/LICENSE) |
| Playwright and @playwright/test (optional development dependency; locked browser profile) | UI fixture tests; project UI suites | [Apache-2.0](https://github.com/microsoft/playwright/blob/main/LICENSE) |
| Playwright CLI / MCP (optional locked profiles) | Browser exploration / MCP | [Apache-2.0](https://github.com/microsoft/playwright-mcp/blob/main/LICENSE) |
| agent-browser (optional locked browser profile) | Compact browser snapshots and interaction | [Apache-2.0](https://github.com/vercel-labs/agent-browser/blob/main/LICENSE) |
| @mermaid-js/mermaid-cli (optional locked diagrams profile; its dependency elkjs is EPL-2.0 or GPL-3.0-or-later, used unmodified from npm and never copied into this repo) | Render and syntax-check Mermaid diagrams | [MIT](https://github.com/mermaid-js/mermaid-cli/blob/master/LICENSE) |
| Chrome DevTools MCP (optional locked profile) | Browser debugging / performance | [Apache-2.0](https://github.com/ChromeDevTools/chrome-devtools-mcp/blob/main/LICENSE) |
| ast-grep / actionlint / Gitleaks (optional Homebrew core tools) | Structural search / workflow checks / secrets audit | [ast-grep MIT](https://github.com/ast-grep/ast-grep/blob/main/LICENSE), [actionlint MIT](https://github.com/rhysd/actionlint/blob/main/LICENSE.txt), [Gitleaks MIT](https://github.com/gitleaks/gitleaks/blob/master/LICENSE) |
| yq (optional Homebrew core tool, `data` profile) | YAML and TOML queries | [MIT](https://github.com/mikefarah/yq/blob/master/LICENSE) |
| Hyperfine (optional Homebrew core tool) | Command timing | [MIT or Apache-2.0](https://github.com/sharkdp/hyperfine#license) |
| mlx-optiq, mlx-mcp-server (optional sidekick, pinned) | Local model server and MCP bridge | See each project's license before enabling |
| mlx-lm (optional isolated text runtime) | Local text inference | [MIT](https://github.com/ml-explore/mlx-lm/blob/main/LICENSE) |
| Qwen3 MLX model weights (optional download) | Text compact and bounded transforms | [Apache-2.0](https://huggingface.co/Qwen/Qwen3-14B/blob/main/LICENSE) |
| mlx-vlm (optional isolated model runtime, with mlx-lm) | Local vision and video models (`agentic-llm eyes`, `agentic-media look/watch`) | [MIT](https://github.com/Blaizzy/mlx-vlm/blob/main/LICENSE); its locked dependencies are permissive except certifi (MPL-2.0, unmodified CA bundle) and opencv-python (Apache-2.0, wheel bundles LGPL FFmpeg as shared libraries) |
| Holo4-27B MLX weights (optional download, 32 GB+ Macs) | Screenshot understanding and click targets for UI agents | [CC BY-NC 4.0](https://huggingface.co/Hcompany/Holo4-27B): non-commercial use only |
| Qwen3.6-35B-A3B MLX weights (optional download, 48 GB+ Macs) | Watching video clips (`agentic-media watch`) | [Apache-2.0](https://huggingface.co/Qwen/Qwen3.6-35B-A3B) |

Optional Node distributions include transitive dependencies with their own
licenses. Their exact versions/integrity are recorded in the three profile
`package-lock.json` files under `skills/local-agent-tools/references/`. The diagrams lock (202
packages) is MIT, ISC, Apache-2.0 or BSD apart from three font packages (OFL-1.1, and Font Awesome
Free under CC-BY-4.0 AND OFL-1.1 AND MIT, which mermaid loads unmodified), elkjs (above), and
`khroma` 2.1.0, whose lock entry declares no license field.
Homebrew formula metadata records its dependency/license information separately;
formula resolution is not a reproducible dependency lock. These tools are not
vendored or enabled as services by this repository. The catalog's wider index
includes optional installed utilities, not a promise to bundle or redistribute them.

Python, uv, Xcode/Swift, Apple frameworks, Chrome, OCRmyPDF and local model
runtimes/weights have their own terms. They are not bundled by setup. Optional
model terms must be accepted by the user, never by the agent. This list is an
inventory, not legal advice.
Gemma 3 has [separate terms](https://ai.google.dev/gemma/terms). Google's
[Gemma 4 base models use Apache-2.0](https://ai.google.dev/gemma/apache_2).
Review each third-party fork's metadata before adding it to a public roster.
