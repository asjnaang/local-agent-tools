- **`agentic-media watch` covers a whole movement, not just the settled screen after it.** Movement is measured against the
  last still picture rather than the frame before, so a card dragged slowly across the board — each half-second step smaller
  than the change threshold — is seen from where it started, and the clip begins about a second before the first moving frame
  and runs three seconds past the last one; `--start` and `--end` no longer cut the start away. A movement longer than one
  clip continues in the next without gaps or overlaps, and movement in the video's final stretch keeps its clip instead of
  being dropped as too short. Instant changes keep their short clips and still stretches are still skipped.
- **`agentic-media watch` ends a movement when the picture stops going anywhere new, even while a small spinner keeps
  turning.** A 50-pixel spinner changes the picture by more than the motion floor between every two samples, so the still
  picture used to stay on the pre-click screen and every later sample read as movement: a click followed by a spinner sent
  the whole video to the model. The picture is now compared with the pictures of the last few seconds; a drag is somewhere
  else by then, a spinner keeps showing pictures it has already shown, and that repeat ends the movement, dated back to the
  last sample that went somewhere new. A drag is still covered up to about one board width per 118 seconds; slower than
  that the picture changes by too little between samples and reads as still.
