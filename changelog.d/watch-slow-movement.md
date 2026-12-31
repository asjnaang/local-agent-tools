- **`agentic-media watch` covers a whole movement, not just the settled screen after it.** A clip starts about a second before
  something begins to move and runs three seconds past the end, so a slow drag is seen from where it started. Movement longer than
  one clip continues in the next, without gaps or overlaps, up to the end of the video. Clicks keep their short clips, and still
  stretches and small loading spinners are still skipped.
  Limits: how slow a movement may be depends on its size and contrast. A dark 40-pixel square crossing a 1280x800 screen in 80 seconds is
  covered; a 30-pixel one is not seen. Something large that never repeats, such as a fast counter or a webcam picture, counts as
  movement, so the whole recording is sent to the model.
