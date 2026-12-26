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
        selected = (*check, '--files')
        self.assertIn('untracked.txt: trailing whitespace',
                      self.command(*selected, 'untracked.txt', status=1))
        # Only literal arguments, even if an unselected file is invalid.
        for name in ('-new [1].py', 'new\nfile.md'):
            (self.root / name).write_bytes(b'# Title\n')
        self.env['CLANG_FORMAT'] = 'missing-formatter-for-test'
        # Explicit arguments already form a file list, even without a writable TMPDIR.
        self.env['TMPDIR'] = str(self.root / 'missing-temp')
        result = self.command(*selected, '-new [1].py', '中文 文件.txt', 'new\nfile.md')
        self.assertIn('whitespace: 3 files', result)
        self.assertIn('format: OK', result)
        self.assertIn('BLOCKED', self.command(*selected, '-sample.c', status=2))
        self.assertIn('NOT RUN', self.command(*selected, status=2))
        for paths in [('',), ('demo.sh', '')]:
            self.assertIn('NOT RUN', self.command(*selected, *paths, status=2))
        self.env.pop('TMPDIR')
        md = self.root / 'code.md'
        for fence in (b'~~~cpp\n#include <vector>\n~~~',
                      b'  ````cpp\n```\n~~~\n#code\n  ````` '):
            with self.subTest(fence=fence):
                sample = b'# Title\n' + fence.rstrip() + b'\n'
                md.write_bytes(sample)
                self.assertIn('format: OK', self.command(*selected, md.name))
                md.write_bytes(sample + b'##Missing space\n')
                self.assertIn('heading has no space', self.command(*selected, md.name, status=1))
        md.write_bytes(b'# Title\n~~~\n#code \n~~~\n')
        self.assertIn('trailing whitespace', self.command(*selected, md.name, status=1))
        self.assertIn('NOT RUN', self.command(*check, '--file', 'demo.sh', status=2))
        (self.root / 'link').symlink_to('scripts', target_is_directory=True)
        (self.root / 'asset.zip').touch()
        for name in ('missing.py', 'scripts', '../outside', 'link/check-format.sh', 'asset.zip'):
            with self.subTest(name=name):
                self.assertIn(name, self.command(*selected, name, status=1))
        (self.root / '中文 文件.txt').write_bytes(b'\tx \ny\r\nz')
        (self.root / 'two\nlines.md').write_bytes(b'bad\n##Heading\n')
        (self.root / 'demo.sh').write_bytes(b'if\n')
        self.env['CLANG_FORMAT'] = 'false'
        self.assertIn('demo.sh: syntax', self.command(*selected, 'demo.sh', status=1))
        self.assertIn('clang-format found differences',
                      self.command(*selected, '-sample.c', status=1))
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
            ('cpp', 'Box::open_item', 'void Box :: open_item() {}', True),
            ('cpp', 'Box::open_item', 'void Box /* x */ ::\nopen_item();', True),
            ('cpp', 'Box::open_item', 'void OtherBox :: open_item();', False),
            ('cpp', 'open_item', 'auto s = "//"; void open_item();', True),
            ('cpp', 'open_item', 'auto s = R"tag(a "open_item()")tag";', False),
            ('py', 'open_item', '# def open_item(): pass', False),
            ('py', 'open_item', '"""old\nopen_item()"""', False),
            ('py', 'open_item', 'def open_item(): pass', True),
            ('sh', 'open_item', '# open_item() { :; }', False),
            ('sh', 'open_item', 'echo "#"; open_item () { :; }', True),
            ('sh', 'open_item', "cat <<'END'\nopen_item()\nEND\n", False),
            ('sh', 'open_item', 'cat <<-"END"\n\tEND\nopen_item() { :; }', True),
            ('sh', 'open_item', 'cat <<A <<B\ndata\nA\nopen_item()\nB\n', False),
            ('sh', 'open_item', 'cat <<\\END\nEND extra\nopen_item()\nEND', False),
            ('sh', 'open_item', 'cat <<EOF\n"\nEOF\nopen_item() { :; }', True),
            ('sh', 'open_item', 'cat <<END/1\ndata\nEND/1\nopen_item() { :; }', True),
            ('sh', 'open_item', "cat <<'END/1'\ndata\nEND/1\nopen_item() { :; }", True),
            ('sh', 'open_item', 'cat <<END:+\nEND\nopen_item()\nEND:+', False),
            ('sh', 'open_item', 'cat <<E"ND"/1;\nEND/1\nopen_item() { :; }', True),
            ('sh', 'open_item', 'cat <<END\\ 1\nEND 1\nopen_item() { :; }', True),
            ('sh', 'open_item', "let 'x=1<<bits'\nopen_item() { :; }", True),
            # Bash parses unquoted << as redirection even after let.
            ('sh', 'open_item', 'let x=1<<bits\nopen_item() { :; }\nbits\n', False),
            ('sh', 'open_item', 'echo "<<END" # <<TAG\nopen_item() { :; }', True),
            ('sh', 'open_item', 'n=$((1 << bits))\nopen_item() { :; }', True),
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

    def test_runner_safe_path(self):
        # Load the real suites, but never run a second copy of this test or the JSON suite.
        runner = Path(__file__).resolve().with_name('run-independent-tests.py')
        self.env.pop('PYTHONPATH', None)
        flag = '-P' if sys.version_info >= (3, 11) else '-I'
        names = ('test_maintenance', 'test_json_fields', 'check_json_fields')
        probe = (
            'import runpy, sys\n'
            'from pathlib import Path\n'
            "runpy.run_path(sys.argv[1])['load_suite']()\n"
            'for name in sys.argv[2:]:\n'
            '    print(Path(sys.modules[name].__file__).resolve().as_uri())\n'
        )
        output = self.command(sys.executable, '-B', flag, '-c', probe, str(runner), *names)
        expected = [runner.with_name(name + '.py').as_uri() for name in names]
        self.assertEqual(output.splitlines(), expected)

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
