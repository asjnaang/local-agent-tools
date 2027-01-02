"""Where benchmark results are saved: AGENTIC_BENCH_DIR, else temp/benchmarks of the main checkout.

A linked git worktree has its own temp/, which goes away with it: its runs would be missing from the report. So a
worktree saves to the checkout it belongs to. Reads git's own files, because GIT_DIR in a hook can point elsewhere.
"""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main_checkout(root=ROOT):
    """The checkout a linked worktree belongs to; root itself for anything else (a clone, a submodule, a bare repository)."""
    try:
        gitdir = root / (root / '.git').read_text().removeprefix('gitdir:').strip()
        common = (gitdir / (gitdir / 'commondir').read_text().strip()).resolve()
    except (OSError, ValueError):  # .git is a folder, or there is none; only a linked worktree has commondir
        return root
    return common.parent if common.name == '.git' and common.is_dir() else root


def results_dir():
    return Path(os.environ.get('AGENTIC_BENCH_DIR') or main_checkout() / 'temp/benchmarks')
