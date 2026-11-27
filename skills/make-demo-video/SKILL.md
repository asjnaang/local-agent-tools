---
name: make-demo-video
description: Use when making a scripted, captioned walkthrough video of a local web UI (demo, onboarding, change review, evidence a flow works) with a drawn cursor, chapters, a cue sheet and subtitles, all recorded and checked locally.
---
Enter from [local-agentic-tools](../local-agentic-tools/SKILL.md). `$SKILL` is this folder. Cloud tokens go to writing the tour and fixing what the local checks report; driving, recording, encoding, OCR and frame sampling stay local. Every command and diagram: [pipeline](references/pipeline.md). Worked example: `examples/datasette/` (Datasette over synthetic data).

Needs Node, the agentic-tools browser runtime (`playwright-core`, or set `PLAYWRIGHT_MODULE`), Google Chrome (or `CHROME_PATH`), `ffmpeg`/`ffprobe` and `agentic-media`. Nothing is downloaded.

## The loop (each step has a check)

1. **App up:** `curl -sf -o /dev/null APP_URL` before every long job. The engine also refuses to start when it fails.
2. **Selectors as text, not guesses:** `curl -s URL | rg -o '<(a|button|input|select|textarea)[^>]*>'`. For JS-rendered parts, dump the live DOM once with a short Playwright script. Prefer selectors the app's own tests use.
3. **Write the tour** (`tour.cjs`, below). One dwell per narration beat; captions are short.
4. **Dry run at 10×:** `APP_URL=… SPEED=0.1 DRY=1 OUT=dry node $SKILL/scripts/demo-engine.cjs tour.cjs`. Fix until `dry/problems.txt` is empty (exit 0). Each line names the time, step and error.
5. **Full take in the background:** `APP_URL=… SPEED=1 RECORD=take node …/demo-engine.cjs tour.cjs`. Too short or long? Change `SPEED`: it scales every dwell and glide (the example runs 8.5 min at 1, 11 at 1.3).
6. **Assemble:** `python3 $SKILL/scripts/assemble.py take take/demo.mp4`. It prints expected vs actual length and exits 1 past two frames.
7. **QA:** `python3 $SKILL/scripts/qa_frames.py take/demo.mp4 take/cues.srt`. It OCRs the caption strip at each chapter's midpoint and exits 1 on a missing caption. Read only `demo-qa/sheet.jpg` (one tile per chapter), never single frames.
8. **Patch or re-record:** fix the tour and re-run 4–7. For a short broken stretch, an ffmpeg hold frame is cheaper than a new take.

Outputs in `OUT`/`RECORD`: `problems.txt`, `cues.txt` (narration cue sheet, `mm:ss  Chapter — subtitle`), `cues.srt`, and with `RECORD` `frames/` + `frames.json`.

## Tour API

A tour exports `async (t) => { … }`. Selectors are strings or Playwright locators; a miss becomes a line in `problems.txt` and the tour carries on.

| Call | Does |
| --- | --- |
| `t.goto(path, {dwell})` | Open a page (relative to `APP_URL`); HTTP ≥ 400 is a problem |
| `t.title(text, sub, {dwell})` | Full-screen title card |
| `t.chapter(title, sub)` | New chapter: caption line 1, cue sheet and SRT entry |
| `t.point(sel, {click, dwell, label, sub})` | Glide the cursor to the element, ring on click; `label` goes on caption line 2 |
| `t.type(sel, text)` / `t.select(sel, value)` | Visible typing / pick an option |
| `t.expect(sel, what)` | Wait for the state that really changes (results, a chart); problem if it never shows |
| `t.sweep(sel, {max, dwell})` | Point at each visible match in turn |
| `t.note(text)`, `t.scroll(px)`, `t.wait(s)` | Caption line 2, wheel scroll, scaled pause |

Options (environment): `APP_URL` (required), `SPEED` (1), `DRY=1` (no recording), `RECORD=dir`, `OUT=dir`, `VIEWPORT` (`1920x1080`).

## Gotchas

- The browser context bypasses CSP, so the overlay's injected styles work on strict apps.
- Recording is a CDP screencast plus the system ffmpeg; Playwright's `recordVideo` would download its own ffmpeg.
- Buttons that stay enabled during work are not a done signal: `expect` the element that appears when it is done.
- If picking an item swaps the view, pick first, then open the view you want to show.
- Scroll the element that holds the result (point at it), not the window.
- Captions come back after every page load. A `label` never hides the chapter title, so QA can sample any point of a chapter.
