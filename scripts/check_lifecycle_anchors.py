#!/usr/bin/env python3
"""Check that every anchor in docs/LIFECYCLE.md names a symbol that still exists.

Anchors are written `path: symbol()` inside backticks. A line-number drift is
not an error by design -- a rename is: the doc must not point at ghosts.
"""
from itertools import groupby
from operator import itemgetter
import re
import sys
from pathlib import Path

# Match quotes and comments in one pass so a quoted comment marker cannot
# swallow the following code. Keep a separator where a comment was removed.
# This checks lexical occurrences, not whether a function is defined or linked.
QUOTED = r'"(?:\\.|[^"\\])*"' + '|' + r"'(?:\\.|[^'\\])*'"
C_NONCODE = re.compile(r'//[^\n]*|/\*.*?\*/|R"([^\s()\\]{0,16})\(.*?\)\1"|' + QUOTED, re.S)
SH_NONCODE = re.compile(r'(?:^|(?<=[\s;|&()]))#[^\n]*|' + QUOTED, re.S)
PY_NONCODE = re.compile(r'#[^\n]*|""".*?"""|' + r"'''.*?'''|" + QUOTED, re.S)


def code_only(source, suffix):
    pattern = {'.sh': SH_NONCODE, '.py': PY_NONCODE}.get(suffix, C_NONCODE)
    return pattern.sub(' ', source)


root = Path(__file__).resolve().parents[1]
doc = (root / 'docs/LIFECYCLE.md').read_text(encoding='utf-8')

anchors = set(re.findall(
    r'`([^\s`]+?\.(?:c|cpp|h|hpp|py|sh)):\s*([A-Za-z_][A-Za-z0-9_:]*)\(\)`',
    doc))
if not anchors:
    print('  no anchors found in docs/LIFECYCLE.md')
    sys.exit(1)

fail = 0
for file, entries in groupby(sorted(anchors), key=itemgetter(0)):
    path = root / file
    try:
        source = path.read_text(encoding='utf-8')
    except (FileNotFoundError, IsADirectoryError):
        print(f'  missing file: {file}')
        fail = 1
        continue
    code = code_only(source, path.suffix)
    for _, symbol in entries:
        if not re.search(r'\b' + re.escape(symbol) + r'\s*\(', code):
            print(f'  renamed or gone: {symbol}() not in {file}')
            fail = 1
if fail == 0:
    print(f'lifecycle anchors: {len(anchors)} OK')
sys.exit(fail)
