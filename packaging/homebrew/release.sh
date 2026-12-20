#!/bin/bash
# Fill in the formula's url and sha256 for a tagged release: packaging/homebrew/release.sh 0.1.0
# The tag v0.1.0 must already be pushed. Prints the diff; copy the formula to the tap repo after.
set -euo pipefail
version="${1:?usage: release.sh VERSION (for example 0.1.0)}"
here="$(cd "$(dirname "$0")" && pwd)"
url="https://github.com/asjnaang/local-agent-tools/archive/refs/tags/v${version}.tar.gz"
sum="$(curl -fsSL "$url" | shasum -a 256 | cut -d' ' -f1)"
python3 - "$here/local-agent-tools.rb" "$url" "$sum" <<'PY'
import re, sys
path, url, digest = sys.argv[1:]
text = open(path).read()
text = re.sub(r'url "[^"]+\.tar\.gz"', f'url "{url}"', text, count=1)
text = re.sub(r'sha256 "[0-9a-f]{64}"', f'sha256 "{digest}"', text, count=1)
open(path, 'w').write(text)
PY
echo "Formula now points at v${version} (sha256 ${sum})."
