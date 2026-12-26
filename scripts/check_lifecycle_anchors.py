#!/usr/bin/env python3
"""Check that every anchor in docs/LIFECYCLE.md names a symbol that still exists.

Anchors are written `path: symbol()` inside backticks. A line-number drift is
not an error by design -- a rename is: the doc must not point at ghosts.
"""
from itertools import groupby
from operator import itemgetter
import re
import shlex
import sys
from pathlib import Path

# Match quotes and comments in one pass so a quoted comment marker cannot
# swallow the following code. Keep a separator where a comment was removed.
# This checks lexical occurrences, not whether a function is defined or linked.
QUOTED = r'"(?:\\.|[^"\\])*"' + '|' + r"'(?:\\.|[^'\\])*'"
C_NONCODE = re.compile(r'//[^\n]*|/\*.*?\*/|R"([^\s()\\]{0,16})\(.*?\)\1"|' + QUOTED, re.S)
# Match the entire delimiter before quote removal; a prefix can end the body too early.
SH_WORD = r'''(?:'[^'\n]*'|"(?:\\[^\n]|[^"\\\n])*"|\\[^\n]|[^ \t\n;&|()<>"'\\])+'''
SH_TOKEN = re.compile(
    r'''(?:^|(?<=[\s;|&()]))#[^\n]*|'[^']*'|"(?:\\.|[^"\\])*"|\\.|\(\(.*?\)\)|'''
    rf'''(?<!<)<<(?P<tabs>-?)[ \t]*(?!#)(?P<word>{SH_WORD})(?=[ \t\n;&|()<>]|$)|\n''', re.S)
PY_NONCODE = re.compile(r'#[^\n]*|""".*?"""|' + r"'''.*?'''|" + QUOTED, re.S)


def shell_code(source):
    # Here-documents start after the command line, in redirection order. Skip
    # their bodies before tokenizing again: data may contain unmatched quotes.
    parts, pending = [], []
    pos = 0
    while match := SH_TOKEN.search(source, pos):
        parts.append(source[pos:match.start()])
        pos = match.end()
        if word := match['word']:
            pending.append((match['tabs'], shlex.split(word)[0]))
        elif match[0] == '\n' and pending:
            for tabs, delimiter in pending:
                prefix = r'^\t*' if tabs else '^'
                end = re.compile(prefix + re.escape(delimiter) + '$', re.M).search(source, pos)
                if not end:
                    return ' '.join(parts)
                pos = end.end() + 1
            pending.clear()
    parts.append(source[pos:])
    return ' '.join(parts)


def code_only(source, suffix):
    if suffix == '.sh':
        return shell_code(source)
    pattern = PY_NONCODE if suffix == '.py' else C_NONCODE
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
        name = r'\s*::\s*'.join(map(re.escape, symbol.split('::')))
        if not re.search(r'\b' + name + r'\s*\(', code):
            print(f'  renamed or gone: {symbol}() not in {file}')
            fail = 1
if fail == 0:
    print(f'lifecycle anchors: {len(anchors)} OK')
sys.exit(fail)
