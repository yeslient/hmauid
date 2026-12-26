#!/usr/bin/env python3
"""Regression tests for repository checks, using a disposable Linux/WSL tree."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


class MaintenanceChecks(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        scripts = self.root / 'scripts'
        scripts.mkdir()
        for name in ('check-format.sh', 'check_lifecycle_anchors.py'):
            shutil.copyfile(Path(__file__).with_name(name), scripts / name)
        # Never inherit the caller's work tree, index or Git configuration.
        self.env = {k: v for k, v in os.environ.items() if not k.startswith('GIT_')}
        self.env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM='1',
                        GIT_CEILING_DIRECTORIES=str(self.root.parent), CLANG_FORMAT='true')

    def command(self, *args, status=0):
        result = subprocess.run(args, cwd=self.root, env=self.env, timeout=15,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        self.assertEqual(result.returncode, status, result.stdout)
        self.assertNotIn('Traceback', result.stdout)
        return result.stdout

    @unittest.skipUnless(os.name == 'posix', 'needs POSIX filenames and Bash; use WSL on Windows')
    def test_format(self):
        check = ('bash', 'scripts/check-format.sh')
        self.assertIn('git ls-files failed', self.command(*check, status=1))
        self.command('git', 'init', '-q')
        self.assertIn('empty', self.command(*check, status=1))
        for name in ('-sample.c', 'demo.sh', '中文 文件.txt', 'two\nlines.md', 'empty.txt'):
            (self.root / name).write_bytes(b'# Title\n' if name.endswith('.md') else b'')
        self.command('git', 'add', '--', '-sample.c')
        self.assertIn('empty', self.command(*check, status=1))
        self.command('git', 'add', '--', 'demo.sh', '*.txt', '*.md')
        (self.root / 'untracked.txt').write_bytes(b'not checked ')
        self.assertIn('format: OK', self.command(*check))
        (self.root / '中文 文件.txt').write_bytes(b'\tx \ny\r\nz')
        (self.root / 'two\nlines.md').write_bytes(b'bad\n##Heading\n')
        (self.root / 'demo.sh').write_bytes(b'if\n')
        self.env['CLANG_FORMAT'] = 'false'
        result = self.command(*check, status=1)
        for issue in ('clang-format found differences', 'demo.sh: syntax', '中文 文件.txt',
                      'contains a tab', 'trailing whitespace', 'CRLF line ending',
                      'no newline at end', 'first line is not a markdown heading',
                      'a heading has no space', 'format: FAILED'):
            self.assertIn(issue, result)

    @unittest.skipUnless(os.name == 'posix', 'needs Bash; use WSL on Windows')
    def test_trailing_whitespace(self):
        check = ('bash', 'scripts/check-format.sh')
        self.command('git', 'init', '-q')
        (self.root / 'demo.c').write_bytes(b'int example;\n')
        (self.root / 'demo.sh').write_bytes(b':\n')
        source = self.root / 'demo.py'
        clean = b'if True:\n\tpass\n'
        source.write_bytes(clean)
        self.command('git', 'add', '--', 'demo.c', 'demo.sh', 'demo.py')
        self.assertIn('format: OK', self.command(*check))
        for tail in (b' \n', b'\t\n', b' \t\n', b'\t\r\n', b'\t'):
            with self.subTest(tail=tail):
                source.write_bytes(clean.rstrip(b'\n') + tail)
                output = self.command(*check, status=1)
                self.assertIn('demo.py: trailing whitespace', output)

    def test_anchor_tokens(self):
        check = (sys.executable, 'scripts/check_lifecycle_anchors.py')
        doc = self.root / 'docs/LIFECYCLE.md'
        doc.parent.mkdir()
        for ext, symbol, source, valid in (
            ('c', 'open_item', 'void reopen_item(void);', False),
            ('c', 'open_item', '// void open_item(void);', False),
            ('cpp', 'open_item', '/* old\nvoid open_item(); */', False),
            ('cpp', 'open_item', 'const char *msg = "open_item()";', False),
            ('c', 'open_item', 'void open_item (void);', True),
            ('cpp', 'Box::open_item', 'void OtherBox::open_item();', False),
            ('cpp', 'Box::open_item', 'void Box::open_item /* note */\n();', True),
            ('cpp', 'open_item', 'auto s = "//"; void open_item();', True),
            ('cpp', 'open_item', 'auto s = R"tag(a "open_item()")tag";', False),
            ('py', 'open_item', '# def open_item(): pass', False),
            ('py', 'open_item', '"""old\nopen_item()"""', False),
            ('py', 'open_item', 'def open_item(): pass', True),
            ('sh', 'open_item', '# open_item() { :; }', False),
            ('sh', 'open_item', 'echo "#"; open_item () { :; }', True),
        ):
            with self.subTest(ext=ext, source=source):
                name = f'example.{ext}'
                doc.write_text(f'`{name}: {symbol}()`', encoding='utf-8')
                (self.root / name).write_text(source, encoding='utf-8')
                if valid:
                    self.assertIn('1 OK', self.command(*check))
                else:
                    message = f'renamed or gone: {symbol}() not in {name}'
                    self.assertIn(message, self.command(*check, status=1))

    def test_document_anchors(self):
        check = (sys.executable, 'scripts/check_lifecycle_anchors.py')
        doc = self.root / 'docs/LIFECYCLE.md'
        doc.parent.mkdir()
        doc.write_text('empty')
        self.assertIn('no anchors', self.command(*check, status=1))
        doc.write_text('`example.c: a()` `example.c: b()` `example.c: a()`')
        self.assertIn('missing file: example.c', self.command(*check, status=1))
        source = self.root / 'example.c'
        source.write_text('void a();')
        self.assertIn('renamed or gone: b()', self.command(*check, status=1))
        source.write_text('void a(); void b();')
        self.assertIn('2 OK', self.command(*check))


if __name__ == '__main__':
    unittest.main()
