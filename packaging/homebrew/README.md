# Homebrew package

`local-agent-tools.rb` is a formula for a personal tap. Homebrew copies the files into its own
folder and adds one command, `local-agent-tools`. Nothing is written to your home folder until you
run `local-agent-tools setup`, which runs the same `install.sh` as a clone.

## Publish it (owner, once)

1. Create a public repository named `homebrew-tap` under the same account, with a `Formula/` folder.
2. Tag a release here: `git tag v0.1.0 && git push origin v0.1.0`.
3. Run `packaging/homebrew/release.sh 0.1.0` to fill in the formula's `url` and `sha256`.
4. Copy `local-agent-tools.rb` to `Formula/local-agent-tools.rb` in the tap and push it.
5. Check it on a Mac: `brew install asjnaang/tap/local-agent-tools`, then
   `brew test local-agent-tools` and `brew audit --strict local-agent-tools`.

People then install with:

```bash
brew install asjnaang/tap/local-agent-tools
local-agent-tools plan     # preview, writes nothing
local-agent-tools setup
```

`brew install --HEAD asjnaang/tap/local-agent-tools` builds from `main` before any release exists.

## Each release

Push the new tag, run `release.sh VERSION`, and copy the formula to the tap again.

## Why setup records the opt path

Homebrew installs each version into its own folder and removes the old one on upgrade. The command
passes `opt/local-agent-tools/libexec`, which always points at the current version, as
`AGENTIC_SOURCE_ROOT`, so the launchers setup writes keep working after `brew upgrade`.
`agentic-ready` then sees the newer tools and `--repair` (or `local-agent-tools setup`) installs them.

## homebrew-core

Homebrew's own collection takes a project once it is notable (about 225 GitHub stars when the
author submits it, at least 30 days old, with a tagged release). Until then the tap is the route.
