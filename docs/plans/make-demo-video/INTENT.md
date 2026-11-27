# Intent: scripted UI demo videos and UI checks, made with local tools

## Why

A person often needs a clear walkthrough of a web UI: a demo to narrate, onboarding, a review of a change, or evidence
that a flow works. Recording it by hand takes many retakes. Having a cloud model watch or screenshot every step burns
tokens on work that is mechanical.

A first run on a private web app showed the whole job can stay local. It produced an 11-minute, 1080p, silent demo
with a drawn cursor, captions and a timestamp cue sheet for voice-over. Cloud tokens went only to writing the tour,
fixing what the local checks reported, and reading one small contact sheet per check.

## What the skill should give any agent

1. **A reusable engine, separate from the app.** One app-neutral engine handles the drawn cursor, captions, chapters,
   screencast recording, MP4 assembly, frame QA and the cue sheet. Each new app needs only a short *tour* file that
   says where to point and what to say.
2. **A predictable loop:** find selectors as text → dry run at 10× → fast recorded pass → full take in the background →
   assemble → sample frames → patch or re-record. Every step is a local command with a check.
3. **The same loop for UI verification:** a check that fails first, measurement on real data instead of eyeballing,
   test-failure sets diffed against a baseline, and OCR before pixels.
4. **Visual and text explanations** of the pipeline, built on a public sample app so they carry no private product
   detail: a show-me HTML page for people and a Markdown reference for agents.

## Boundaries

- **This repo holds only generic material.** It never names private working repos or carries their screens, data or
  business logic. The sample app is public and open source, and its demo data is synthetic.
- **Working repos never reference this repo or its skills** (the one-way rule in the shared AGENTS.md).
- **Installs:** pinned versions only, in a self-contained folder outside the repo (`$SAMPLES_DIR`, a samples folder the user picks). No remote shell installers.
  Download the sample only with the user's go-ahead.
- **No cloud for mechanical work:** driving, recording, encoding, OCR, frame sampling and log search all run locally.

## Lessons from the first run (generic)

| Symptom | Cause | Rule for the skill |
| --- | --- | --- |
| Captions and cursor rendered as plain text | The app's CSP drops injected `<style>` | Open the browser context with `bypassCSP: true` |
| Playwright `recordVideo` would not start | It wants to download its own ffmpeg | Record with CDP `Page.startScreencast` and use the system ffmpeg |
| A take failed at its first navigation | The app server had stopped | Check with `curl` before every long job |
| "Run finished" appeared mid-run | The start button stays enabled during a run | Wait on the state that really changes (here a stop control) |
| A view had swapped itself before the tour reached it | Picking an item changed tabs | Pick first, then open the view |
| A chapter showed a blank pane | It scrolled the wrong element | Point at the result element; patch a short stretch with an ffmpeg hold frame |
| 14 broken steps on the first dry run | Guessed selectors | Get selectors from the HTML and proven tests; the dry run lists every miss |
| Video too short (7:56 instead of 10–15 min) | Dwell times | One `SPEED` factor scales every dwell and glide |
