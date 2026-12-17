---
name: make-demo-video
description: Use when making a scripted, captioned walkthrough video of a local web UI (demo, onboarding, change review, evidence a flow works) with a drawn cursor, chapters, a cue sheet and subtitles, all recorded and checked locally.
---
Enter from [local-agent-tools](../local-agent-tools/SKILL.md). `$SKILL` is this folder. Cloud tokens go to writing the tour and fixing what the local checks report; driving, recording, encoding, OCR and frame sampling stay local. Every command and diagram: [pipeline](references/pipeline.md). Worked example: `examples/datasette/` (Datasette over synthetic data).

Needs Node, the agentic-tools browser runtime (`playwright-core`, or set `PLAYWRIGHT_MODULE`), Google Chrome (or `CHROME_PATH`), `ffmpeg`/`ffprobe` and `agentic-media`. Nothing is downloaded.

## The loop (each step has a check)

1. **App up:** `curl -sf -o /dev/null APP_URL` before every long job. The engine also refuses to start when it fails.
2. **Selectors as text, not guesses:** `curl -s URL | rg -o '<(a|button|input|select|textarea)[^>]*>'`. For JS-rendered parts, dump the live DOM once with a short Playwright script. Prefer selectors the app's own tests use.
3. **Write the tour** (`tour.cjs`, below). One dwell per narration beat; captions are short.
4. **Dry run at 10×:** `APP_URL=… SPEED=0.1 DRY=1 OUT=dry node $SKILL/scripts/demo-engine.cjs tour.cjs`. Fix until `dry/problems.txt` is empty (exit 0). Each line names the time, step and error.
5. **Full take in the background:** `APP_URL=… SPEED=1 RECORD=take node …/demo-engine.cjs tour.cjs`. Too short or long? Change `SPEED`: it scales every dwell and glide (the example runs 8.5 min at 1, 11 at 1.3).
6. **Assemble:** `python3 $SKILL/scripts/assemble.py take take/demo.mp4`. It prints expected vs actual length and exits 1 past two frames.
7. **QA:** `python3 $SKILL/scripts/qa_frames.py take/demo.mp4 take/cues.srt`. It OCRs the caption strip at each chapter's midpoint and exits 1 on a missing caption. Read only `demo-qa/sheet.jpg` (one tile per chapter), never single frames.
8. **Cut:** `python3 $SKILL/scripts/keep_windows.py take/demo.mp4 cut.mp4 --keep 0-27 --log run.log --offset O --once --until T --keep T-END [--join takeB/demo.mp4 --join-trim 3]`. It keeps each screen change once for `--hold` s (log time + offset), merges the windows and crossfades a second take; `--print` lists the windows first. Get `O` from one anchor: a scene change on the device crop (`ffmpeg … crop=…,select='gt(scene,0.15)',showinfo`) minus that screen's log time.
9. **Frame gate:** `python3 $SKILL/scripts/evidence.py gate cut.mp4 --expect "First screen" --expect "Result" --ban test --ban lorem`. It reads the frames, not the captions: black, blank or frozen stretches, a screen shown again after others (`--max-repeats N` when the flow really comes back), placeholder words, and expected text missing or out of order. Exits 1 on any; read `cut-gate/sheet.jpg` and the `reasons` line only.
10. **Before and after evidence** for a fix or feature: record the same tour on the old and the new build, then `python3 $SKILL/scripts/evidence.py pair spec.json` (the spec format is in the script's docstring). Put the bug's text in `before.expect` and `after.absent`. It gates both takes and writes `evidence/side-by-side.mp4` and `evidence/evidence.json`; report from the JSON.
11. **Patch or re-record:** fix the tour and re-run 4–9. For a short broken stretch, an ffmpeg hold frame is cheaper than a new take.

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
| `t.sweep(sel, {max, dwell})` | Point at each visible match in turn; `sel` may be a locator, frame locators included |
| `t.note(text)`, `t.scroll(px)`, `t.wait(s)` | Caption line 2, wheel scroll, scaled pause |

Options (environment): `APP_URL` (required), `SPEED` (1), `DRY=1` (no recording), `RECORD=dir`, `OUT=dir`, `VIEWPORT` (`1920x1080`).

## Walkthroughs of a live tool

Lessons from recording a tool that drives a device or long job (a mobile explorer) for a README:
- **Agree first:** length and purpose (15–40 s hero loop or a 2–3 min walkthrough), light or dark, and the owner's reference recording if any (one local frame sheet). Set the theme before load: `page.emulateMedia({colorScheme})` plus the app's own storage key in `addInitScript`.
- **Pace:** slow, simple glides at `SPEED=1`; replace long waits by keeping each new screen once (`keep_windows.py --once`), not a speed-up. Hold the end state 2–4 s.
- **Act like a user:** pick values from the tool's lists, never type IDs, paths or search text. Native `<datalist>` popups are not in the screencast: `point` the field, then set the matching option's value and fire `input` and `change`.
- **Layout and other jobs:** check the page layout before recording (an owner's live run can stack panes that are normally side by side). Never stop the owner's jobs; record on a free device.
- **Make the key journey happen:** start from fresh tool state (a new knowledge or cache folder) so the run's order repeats; drive captions from the run log with `fs` in the tour; give the deadline headroom. Watch only the new run's output folder: an older log may already hold the same marker.
- **Report or result pages:** a report can be blank right after Stop. Record it as a second take on the finished run (pick it in the run list), wait for the page to load, and join with `keep_windows.py --join`. Duplicate links fail strict mode: use `getByRole(…, {exact: true})`. Reach targets outside the viewport (wide maps) through the page's own search, not off-screen clicks. Check overview captions against the real labels by OCR.
- **No repeats, leftovers or filler:** cut screens left from an earlier run (before sign-in, after Stop) and placeholder input such as "test" with empty results. Fix filler at its source (the app profile's input values) in its own commit.
- **QA the whole cut,** not only chapter midpoints: device crop at 1 fps into `agentic-media sheet` (2–24 images, width ≤ 600, columns ≤ 8), and OCR for filler text. Keep each sheet under about 300 KB so an image reader accepts it.
- **Hidden controls:** a styled checkbox is often invisible; point at its `label`. Open a collapsed section's toggle before pointing inside it.
- **README asset:** if ffmpeg has no `libwebp_anim`, write PNG frames and join them with `img2webp -lossy`. A 2.5 min walkthrough at 960 px, 6 fps, q 55 came to about 2 MB, plus a 1280 px MP4 (CRF 28) linked from it.

## Gotchas

- The browser context bypasses CSP, so the overlay's injected styles work on strict apps.
- Recording is a CDP screencast plus the system ffmpeg; Playwright's `recordVideo` would download its own ffmpeg.
- Buttons that stay enabled during work are not a done signal: `expect` the element that appears when it is done.
- If picking an item swaps the view, pick first, then open the view you want to show.
- Scroll the element that holds the result (point at it), not the window.
- Captions come back after every page load. A `label` never hides the chapter title, so QA can sample any point of a chapter.
