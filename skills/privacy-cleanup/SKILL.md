---
name: privacy-cleanup
description: Use when asked to remove, replace, anonymize or redact a person's name or other private details (address, phone, patient or account numbers) in a folder or repository, including PDFs, scans, images, Office files, file names, metadata and git history, or to check whether such a cleanup is really complete.
---
# Privacy cleanup

Replace private details everywhere, then prove they are gone. `M` is `~/.local/bin/agentic-media`; everything runs on this machine.
**Only `M find-all` with status `clean` allows the word "clean".** Zero hits from `grep`, a search index or another OCR tool proves nothing.

## 1. Agree what to remove
- Ask once, only for what the request leaves open: which details beyond the name, the replacement, and whether git history counts.
- Write `~/.config/local-agent-tools/cleanup-terms.txt` (`chmod 600`), never inside the folder being cleaned:
  ```
  Jane Q Public => Alex Doe
  Public => Doe
  555-0142 => [phone]
  ```
  One line per form: full name, each part, nickname, joined form, initials with surname, name in another script, phone, address
  words, ID numbers. Case, accents, spacing and separators are handled. Longest forms first.
- Other people (doctors, staff, companies) stay unless the owner says otherwise. List them for the owner.
- Do not repeat the private terms in replies, commit messages, notes or logs.

## 2. Back up, then measure
- Copy the folder, `.git` included, to a private place outside it. Tell the owner the path: the backup still holds everything.
- `M find-all FOLDER --terms-file TERMS > before.json` (outside the folder). It reads text, file names, every PDF page as shown, text under covers,
  stored images, images no page shows, metadata, notes, attachments, Office files, zips, all git objects and what `.git` keeps.

| Status (exit) | Meaning | Do |
| --- | --- | --- |
| `clean` (0) | Nothing left in the places above | Step 5 |
| `found` (3) | A term is there | Fix each `where` |
| `review` (3) | A longer or similar `word` (`[term 1]` stands for the term in it) | Open that place. Unrelated word: add `--allow "WHOLE WORD"` with the reason in your report. OCR misreading of the term: add the word to the terms file |
| `incomplete` (4) | `not_checked` lists what could not be read | Unlock, convert or remove that file, check where a link leads, run on the repository's top folder, or give it to the owner. Never call it clean |

`--allow` is for wording you looked at, never to silence a hit. A surname alone also matches other people, so check who each hit is
before allowing it. A doctor who shares the surname: `--allow "Dr Ann Public"`.

## 3. Fix the files
- **PDF, image, text:** `M redact FILE NEW --terms-file TERMS` writes a new file and checks it (`verified`). Only when `clean`, replace the original with it.
  The name of NEW is checked too, so give it the final, clean name. If a term is still readable in a scan, render the page, find the place and
  cover it with `--box`; a position from `M look` is approximate, so look at the result.
  Changed PDF pages become images without the old metadata. Never draw a box over a page yourself: what is under it stays in the file.
- **Handwriting, signatures, stamps, faces, barcodes and QR codes:** add `--box PAGE:X,Y,W,H` (fractions from the top left) for each. OCR does not see them.
- **Hidden data on a page that looks fine:** `--all-pages`. Selectable text wanted afterwards: `M ocr NEW`, then `find-all` again.
- **Office files:** edit in the app or with its library, clear author and tracked changes, then `find-all`.
- **File and folder names:** rename (`git mv`). Fix links that point to the old names.
- Values that matter (results, dates, amounts) must survive: compare one changed page with the original.

## 4. Git history
Changing it needs the owner's yes. With a remote, also a force-push and a fresh clone everywhere; hosts and forks can keep old commits.
- **History not needed (the usual case for private documents):** note `git config user.name` and `user.email`, move `.git` to the backup place, `git init`, set
  them again, restore hooks, make one commit. Nothing old remains.
- **History needed:** first copy the clean files to a private place outside the folder: `git filter-repo` erases uncommitted changes without
  a word. Then drop old versions of PDFs and images with `git filter-repo --invert-paths --path OLD.pdf`, use `--replace-text` (`old==>new` lines) for
  text, `--replace-message` for messages and `--path-rename OLD:NEW` for names, then commit the clean files. No blob callbacks.
  A run more than a day after the last one asks whether to continue it, and stops with `EOFError` if nobody can answer. With the copy
  made: `echo y | git filter-repo ...`.
- Then `git reflog expire --expire=now --all && git gc --prune=now`: old objects stay until this runs.
- A Git bundle made earlier still holds the old history, and `find-all` reports it as `not_checked`. Make it again after the cleanup, then clone it
  to a scratch folder and run `find-all` there.

## 5. Check again, as a sceptic
1. `M find-all FOLDER --terms-file TERMS`, plus every reviewed `--allow`: must be `clean`, on the final state, after the last commit.
2. Look: `M render` the changed pages with `--width 700`, `M sheet` them, read the sheet. Check handwriting, logos, letterheads, corners, rotated text.
   Where a cloud model must not see the pages, use `M look` or ask the owner to look.
3. Copies this work left behind: your own files in `/tmp` and the scratch folder, the agent's cache, and `M forget --terms-file TERMS` (add `--apply`).
   Run `find-all` on each folder you wrote to. Delete only what you made; list the rest for the owner.
4. If anything changed after step 1, run it again.

## 6. Done means
- [ ] Final `find-all` on the whole folder: `clean`, `unchecked` 0, history included
- [ ] Every `--allow` listed with its reason
- [ ] Changed pages looked at, and important values still readable
- [ ] Temporary copies and caches cleared, backup path given
- [ ] Original terms file kept private or deleted, as the owner prefers

Report: status line and counts from the last run, files changed, what was allowed and why, what OCR cannot see and who looked, copies that still
hold the details (backup, remotes, synced folders, the agent's own session history). If a box is empty, say "not finished" and which one.
