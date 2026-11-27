# Fix log

Short entries for bugs fixed and agent-behaviour changes: problem, cause, fix, how verified, commit.

## 2026-11-27 — make-demo-video: MP4 one final dwell too long

- **Problem:** the seed assembler made a 33.6 s MP4 from 29.5 s of recorded frames.
- **Cause:** the ffconcat list repeats the last frame (the concat demuxer needs it), and current ffmpeg plays that
  repeat for its full duration, so the last dwell appeared twice.
- **Fix:** `skills/make-demo-video/scripts/assemble.py` caps the encode at the recorded span (`-t`), prints expected
  vs actual length, and exits 1 when they differ by more than two frames.
- **Verified:** 29.540 s expected vs 29.533 s actual (home tour), 654.460 vs 654.467 s (full tour);
  `tests/test_demo_video_scripts.py`.
- **Commit:** 482ef89

## 2026-11-27 — make-demo-video: captions lost after page loads, labels hid the chapter title

- **Problem:** the first full Datasette take failed frame QA on 9 of 11 chapters.
- **Cause:** `chapter()` set the caption on the current page, and the next `goto` or navigating click loaded a page
  without it. A `point` label also replaced the whole caption, chapter title included.
- **Fix:** the engine keeps the caption and re-applies it whenever the overlay is installed on a new page. Labels and
  `t.note()` now fill line 2 under the chapter title, so QA samples chapter midpoints again.
- **Verified:** a re-take at `SPEED=1.3` (10:54) passes QA 11/11 with 0 problems.
- **Commit:** 48c5e09

## 2026-11-27 — make-demo-video: overlay lost when a click navigates

- **Problem:** the dry run logged `overlay: Execution context was destroyed`.
- **Cause:** re-injecting the overlay right after a click raced the navigation the click started.
- **Fix:** on that error the overlay waits for the load and retries once. It is also re-added on every page load.
- **Verified:** three consecutive dry runs with 0 problems.
- **Commit:** 5244c72
