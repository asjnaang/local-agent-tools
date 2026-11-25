# Changelog

## Unreleased

- Session notes (field reports, instincts, improvements log, retros) now default to the visible
  folder `~/local-agent-tools-notes`, with a README and an `instincts.md` for habits agents learn.

- Setup speaks plainly: `./install.sh --interactive` is a numbered 4-step walkthrough that
  says what each step is for before asking, shows paths as `~/...`, and lists each agent
  instructions file with what will happen to it. Installer output no longer prints raw JSON
  (`--check` still does); `--plan` and the one-click install use the same summaries.

## 0.1.0 - first public release

Earlier development happened privately; this release brings it together. In order of how it
grew:

- **Media**: content-addressed PDF index and keyword search, bounded page text, page render,
  on-device Apple OCR and document recognition, image info/crop/diff/sheet, optional local
  vision (Apple on-device model or an LM Studio worker on loopback).
- **Tool catalog**: `agentic-tools` discovery of shell, code, data, browser, MCP, benchmark and
  media tools, with preview-first optional installs from locked profiles.
- **Context tools**: `agentic-code` (outline, symbol), `agentic-run` (logs on disk),
  `agentic-guard` (blocks whole-file reads of large inputs), `agentic-usage`
  (usage summary, tool ranking, repeated jobs, per-session retro).
- **Local text models**: an isolated mlx-lm runtime with a RAM-based roster, JSON generation
  with bounded repair rounds, ledger-backed session compact and a benchmark suite.
- **Agents for every harness**: skills mirrored into each agent's skill folder; an additive,
  reversible rules block for each agent's global rules file (`agent-setup rules`).
- **Computer use and UI agents**: Cua Driver CLI for native macOS apps; local-model agents for
  web pages, Electron apps, Android and macOS apps, with script-decided outcomes.
- **Release hardening**: PDF engine moved to pypdfium2 (permissive licences only by default);
  one loopback-only model client; machine-local state folder for records; one-click,
  interactive, plan and uninstall modes; privacy and licence checks in CI.
