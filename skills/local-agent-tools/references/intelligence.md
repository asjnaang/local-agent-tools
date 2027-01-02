# Optional on-device intelligence

For a source-backed question, any shell-capable agent can run
`agentic-ask "Which test failed? Cite its assertion and file:line." build.log`.
Pass `-` to read a bounded excerpt from stdin. Use a running local model.
Files too long for one request are read in parts, at most 20 (`ASK_MAX_PARTS`); the
output shows the answers by part and names what was not read or answered. `--no-split` sends one
request, cut at 60000 bytes per source, and says so on stderr. Verify cited lines
in the original, and use a focused excerpt for missing evidence.

For bounded text transforms and session artifacts, see the sibling
`local-llm` and `local-compact` skills. `agentic-llm doctor` reports runtime
and cache status; **presence is not readiness** or answer quality. Run
`agentic-llm roster` to choose a RAM-tier model. `agentic-llm models --id ID`
previews the download; only `agentic-llm models --id ID --apply` downloads
weights after explicit authorization. The optional runtime is installed with
`./install.sh --llm` and does not start a service.
For the optional Unlimited-OCR-2 specialist and its pinned download, see
[the scanned-table recipe](scanned-tables.md).
Cache lookup follows `HF_HUB_CACHE`, `HF_HOME/hub`, then
`XDG_CACHE_HOME/huggingface/hub`; Hugging Face reads these variables when its
library imports, so set them before starting the command.

Prefer extraction and native Vision OCR when they answer the task. For semantics
use the existing explicit adapter, for example:

```sh
~/.local/bin/agentic-media vision crop.png 'Which control is selected?' --backend apple
fm license --status
fm models
fm respond --model system 'Summarize: a small synthetic fixture.'
```

The installed macOS 27.2 CLI deprecates `available` in favor of `models`. Inspect
`fm respond --help` and `fm serve --help` for supported options. `system` selects
on-device inference; `pcc` is Private Cloud Compute and needs separate sharing
authority. Do not infer readiness from binary presence or accepted terms:
`modelNotReady` blocks semantic inference independently of native Vision OCR.
Readiness differs per machine: `install.sh` and every `agentic-ready` run record it
(`machine_profile.py`, saved in `~/.local/state/agentic-tools/machine.json`); read
that or rerun the check instead of assuming.

Apple Intelligence settings, supported regions/languages, model asset downloads
and license acceptance are human-managed. Exact memory/storage, latency, context
and hardware-to-model claims need current evidence; do not promise a fixed size
or response quality. Apple documents both on-device and server model families.

apfel is an optional API/tool-calling adapter over Foundation Models; macvis adds
other native vision/targeting interfaces. Their capabilities can matter for a
specific integration, but duplicate OCR/server wrappers are not prerequisites
for this toolkit. Read their current docs and inspect version/provenance before
installation. Ambiguous package names such as `mac-ai` are not auto-installed.

Use an existing LM Studio loopback worker only when needed and explicitly
selected. Read the sibling image skill for worker ownership and cleanup. No
weights, terms, services, provider changes or model fallback are automated here.
If an API server is needed, confirm it binds to literal loopback and the client
requests `system`; a localhost endpoint alone does not prove local inference.

Local processing avoids cloud inference for that step. Returning its evidence
to a cloud-backed agent still consumes context and transmits that evidence.
Treat generated answers as fallible and verify critical facts against sources.

Sources: [Apple framework](https://developer.apple.com/foundation-models-framework/),
[Apple's model families](https://machinelearning.apple.com/research/introducing-third-generation-of-apple-foundation-models),
[apfel](https://github.com/Arthur-Ficial/apfel),
[macvis](https://github.com/junmo-kim/mac-local-vision).
