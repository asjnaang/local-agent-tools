- **Find and remove a private detail:** three new `agentic-media` commands remove a name or other private detail from a folder, its scans
  and its git history. How to use them is in the `leak-check` skill.
  - `find-all` looks for private terms in text, file names, PDF pages as shown, text and images under covers, images no page
    shows, metadata, notes, attachments, Office files and every git object. It reports `incomplete`, never `clean`, when something could not be
    read, and never prints the terms.
  - `redact` writes a copy of a PDF, image or text file without the terms and checks it. The original stays unchanged.
  - `forget` removes this tool's own cached text and page images that hold a term.
