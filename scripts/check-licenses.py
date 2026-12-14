#!/usr/bin/env python3
"""Fail unless every locked default dependency is permissively licensed under an explicit policy.

For each package in requirements.lock (and requirements-llm.lock with --llm, requirements-web.lock with --web, requirements-office.lock with --office),
read the installed
distribution's SPDX License-Expression and evaluate it: every AND term must be allowed, and at least
one OR alternative must be. Packages without an SPDX expression need a version-pinned entry in
EXCEPTIONS (reviewed by hand, explained in THIRD-PARTY.md). Run with the environment that has the
lock installed:  .venv/bin/python scripts/check-licenses.py [--llm] [--web] [--office]
"""
import importlib.metadata as metadata
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ALLOWED = {'MIT', 'MIT-0', 'MIT-CMU', 'BSD-2-Clause', 'BSD-3-Clause', '0BSD', 'Apache-2.0', 'ISC',
           'PSF-2.0', 'Python-2.0', 'Zlib', 'Unlicense', 'CC0-1.0', 'HPND'}
# name==version -> reviewed verdict. A new version needs a new review.
EXCEPTIONS = {
    'pypdfium2==5.15.2': 'BSD-3-Clause OR Apache-2.0 for pypdfium2; bundled PDFium binary is BSD-3-Clause '
                         'with permissive third-party notices (no SPDX expression in metadata)',
    # Optional web profile (requirements-web.lock): licences stated in the metadata's License field or
    # classifiers instead of an SPDX expression, or an SPDX term outside the allowlist.
    'lxml==6.2.1': 'BSD-3-Clause (License field; bundled libxml2/libxslt are MIT)',
    'pytz==2026.6': 'MIT (License field and classifier)',
    'tzdata==2026.6': 'Apache-2.0 (License field)',
    'charset-normalizer==3.5.3': 'MIT (License field)',
    'certifi==2026.11.20': 'MPL-2.0 (License field): unmodified Mozilla CA bundle, used as data',
    'regex==2026.12.10': 'Apache-2.0 AND CNRI-Python: CNRI-Python is a permissive Python-era licence for '
                         'code derived from the old re module',
    # Optional Office profile (requirements-office.lock): licences stated in the metadata's License field or
    # classifiers instead of an SPDX expression.
    'beautifulsoup4==4.15.0': 'MIT (License field and classifier)',
    'certifi==2026.11.20': 'MPL-2.0 (License field): unmodified Mozilla CA bundle, used as data',
    'charset-normalizer==3.5.3': 'MIT (License field)',
    'cobble==0.1.4': 'BSD-2-Clause (classifier; project licence file)',
    'defusedxml==0.7.1': 'PSF-2.0 (License field PSFL)',
    'et-xmlfile==2.0.0': 'MIT (License field)',
    'flatbuffers==25.12.19': 'Apache-2.0 (License field)',
    'lxml==6.2.1': 'BSD-3-Clause (License field; bundled libxml2/libxslt are MIT)',
    'magika==1.0.3': 'Apache-2.0 (License field)',
    'mammoth==1.13.1': 'BSD-2-Clause (License field)',
    'markdownify==1.2.4': 'MIT (classifier)',
    'onnxruntime==1.32.0': 'MIT (License field and classifier)',
    'openpyxl==3.1.5': 'MIT (License field)',
    'protobuf==7.37.0': 'BSD-3-Clause (License field)',
    'python-pptx==1.0.2': 'MIT (License field)',
    'requests==2.34.2': 'Apache-2.0 (License field)',
    'tzdata==2026.6': 'Apache-2.0 (License field)',
}


def evaluate(expression):
    """True/False for an SPDX expression, or None if it cannot be parsed safely."""
    tokens = re.findall(r'\(|\)|[A-Za-z0-9.+-]+', expression)
    out = []
    for token in tokens:
        if token in ('(', ')'):
            out.append(token)
        elif token.upper() in ('AND', 'OR'):
            out.append(token.lower())
        elif token.upper() == 'WITH':
            return None  # exceptions need a human
        else:
            out.append(str(token.removesuffix('+') in ALLOWED))
    try:
        return bool(eval(' '.join(out), {'__builtins__': {}}, {}))  # only True/False/and/or/parentheses
    except SyntaxError:
        return None


def main():
    locks = (['requirements.lock'] + (['requirements-llm.lock'] if '--llm' in sys.argv else [])
             + (['requirements-web.lock'] if '--web' in sys.argv else [])
             + (['requirements-office.lock'] if '--office' in sys.argv else []))
    failures = []
    for lock in locks:
        for name, version in re.findall(r'^([A-Za-z0-9_.-]+)==([^\s\\]+)', (ROOT / lock).read_text(), re.M):
            key = f'{name.lower()}=={version}'
            try:
                meta = metadata.distribution(name).metadata
            except metadata.PackageNotFoundError:
                failures.append(f'{key}: not installed here; sync {lock} first')
                continue
            expression = meta.get('License-Expression')
            if key in EXCEPTIONS:
                print(f'ok     {key}: reviewed exception: {EXCEPTIONS[key]}')
                continue
            verdict = evaluate(expression) if expression else None
            label = expression or 'no SPDX License-Expression'
            print(f"{'ok' if verdict else 'REVIEW':6} {key}: {label}")
            if not verdict:
                failures.append(f'{key}: {label}')
    if failures:
        print('\nNot allowed by policy (fix, or add a reviewed version-pinned exception and explain it in '
              'THIRD-PARTY.md):', *failures, sep='\n  ', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
