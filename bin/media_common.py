"""Shared local paths and source-preserving output helpers."""
import hashlib
import json
import os
from pathlib import Path
import tempfile

BASE = Path(os.environ.get('AGENTIC_MEDIA_HOME') or str(Path.home() / '.local/share/agentic-media')).expanduser()


def source(filename):
    p = Path(filename).expanduser().resolve(strict=True)
    if not p.is_file():
        raise ValueError('Expected a regular file')
    return p


def digest(path):
    h = hashlib.sha256()
    with path.open('rb') as f:
        for block in iter(lambda: f.read(1024 * 1024), b''):
            h.update(block)
    return h.hexdigest()


def output_path(filename, originals=()):
    p = Path(filename).expanduser().absolute()
    if p.is_symlink() or p.exists():
        raise ValueError(f'Output already exists; choose a new path: {p}')
    resolved = p.resolve()
    for original in originals:
        if resolved == source(original):
            raise ValueError('Output must not overwrite an original')
    p.parent.mkdir(parents=True, exist_ok=True)
    return p


def write_new(path, data):
    # O_EXCL rejects existing files and symlinks, including aliases of the source.
    with open(path, 'xb') as f:
        f.write(data)


def cache_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(fd, 'w') as f:
            json.dump(value, f, ensure_ascii=False)
        os.replace(name, path)
    finally:
        if os.path.exists(name):
            os.unlink(name)


def bounded(value, minimum=1, maximum=12000):
    if not minimum <= value <= maximum:
        raise ValueError(f'Value must be between {minimum} and {maximum}')
    return value
