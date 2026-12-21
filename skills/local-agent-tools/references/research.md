# Web research with local tools

For a question that needs several web sources and a cited answer. Every step runs locally except the agent's own
judgment; the page text never has to enter the chat whole.

1. **Plan where to look before searching.** Write down the two to four places most people would check first for
   this kind of question (the project's docs or changelog, its repository, a standards body, a well-known forum)
   and what each should settle. Searching first and judging later fills the context with whatever ranks.
2. **Search each place.** `agentic-media websearch "QUERY plus the place's name"` (needs a local SearXNG, see
   [media](media.md)) returns a short list; one page under several addresses shows once.
3. **Read only what answers.** `agentic-media web URL` for the main text, or `agentic-media search "terms" --file URL`
   for one fact with its offset. Note the date you read it.
4. **Extract with quotes.** Ask for each claim with the exact sentence it rests on and its URL, for example through
   `agentic-ask` on the saved text. A claim without a quote is not yet a finding.
5. **Check every quote word for word.** `agentic-media quote-check "QUOTE" URL [URL ...]` says whether the quote is in
   each page (curly quotes, dashes, spacing and case are folded; words are not). When it is missing, `closest`
   shows the real passage: correct the claim from it or drop the claim. Never report a quote it did not find.
6. **Count independent sources.** In the same output, `copies` groups pages that are mostly the same text (a story
   syndicated to several sites) and `independent_sources` counts each group once. A claim with one independent
   source is single-sourced, however many sites repeat it.
7. **Report** each claim with its quote, URL and the date read; say which claims are single-sourced and what you
   could not check.

On saved pages, `quote-check` finds a quote that differs only in typography, rejects a paraphrase (showing the
closest passage, "4 of 9" words in order) and an invented quote, and counts a syndicated copy once while two
different articles that share one phrase count twice (`tests/test_media_web.py`). It has not yet been run in a
live research session.
