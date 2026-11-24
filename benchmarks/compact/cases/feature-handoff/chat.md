User: Please make the tool catalog search return short summaries so agents spend less context reading listings.
Assistant: I added a five-result default and a continuation offset. The full recipe remains available through show.
Goal: make catalog search concise without hiding requested tools.
Decision: Keep full recipes behind the show command.
Constraint: Preserve exact tool IDs in search results.
Touched src/catalog.py and tests/test_catalog.py.
Next: review the saved result and run the catalog tests.
