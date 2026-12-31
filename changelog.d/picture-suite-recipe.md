- **Fixed: `clicks`, `eyes` and `video` now send a model's own request settings.** They ignored its config file, so a model that has to reason
  was cut off after 40 tokens and its empty answers counted as misses. The default model's requests are unchanged.
