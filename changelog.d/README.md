# Changelog entries waiting to be folded

Each change adds its own file here instead of a line in `CHANGELOG.md`, so branches that run side by side never
conflict on the changelog.

- **Add an entry:** create `changelog.d/<topic>.md` (lowercase, for example `websearch-setup.md`) with one or more
  entries in the style of `CHANGELOG.md`. Each entry starts with `- `; a long entry may continue on lines indented
  by two spaces.
- **Check:** `python3 scripts/changelog-fragments.py check` (the unit tests run it too). CI also runs
  `check --base` and fails a pull request that adds lines under `## Unreleased` in `CHANGELOG.md` directly.
- **Fold:** when cutting a release, `python3 scripts/changelog-fragments.py fold` moves every entry under
  `## Unreleased`, newest first by when it reached the branch's mainline, and deletes the files. Commit the result
  in its own pull request.
- **A branch that already added `CHANGELOG.md` lines:** move them by hand. Copy the lines it added under
  `## Unreleased` into `changelog.d/<branch>.md`, then restore the file from the branch's merge base:
  `git checkout "$(git merge-base origin/main HEAD)" -- CHANGELOG.md`. A branch built on another branch moves
  only its own lines; `fold` writes an entry that two files share once.
