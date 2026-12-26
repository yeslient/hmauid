#!/usr/bin/env python3
"""In-process rule checks plus real CLI smoke tests, using only synthetic data."""
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

if __package__:
    from .check_json_fields import main
else:
    from check_json_fields import main

TOOL = Path(__file__).with_name("check_json_fields.py")
FLAG = ("--optional", "/enabled=boolean")


class JsonFieldsTest(unittest.TestCase):
    def check_cli(self, data, *rules, status=0, path=None):
        if path is None:
            stdin = io.TextIOWrapper(io.BytesIO(data))
            out, err = io.StringIO(), io.StringIO()
            with stdin, patch.multiple(sys, stdin=stdin, stdout=out, stderr=err):
                try:
                    code = main(["-", *rules])
                except SystemExit as exc:  # argparse reports usage errors this way.
                    code = exc.code
            output, errors = out.getvalue(), err.getvalue()
        else:
            result = subprocess.run([sys.executable, str(TOOL), str(path), *rules],
                                    input=data, capture_output=True, timeout=10)
            code = result.returncode
            output, errors = result.stdout.decode(), result.stderr.decode()
        self.assertNotIn("Traceback", errors)
        self.assertEqual(code, status, errors)
        if status == 0:
            self.assertEqual(output.strip(), "OK")
            self.assertFalse(errors)
        else:
            self.assertFalse(output)
            self.assertTrue(errors)
        return errors

    def test_optional_boolean(self):
        for data in (b'{}', b'{"enabled":false}', b'{"enabled":true}'):
            with self.subTest(data=data):
                self.check_cli(data, *FLAG)

    def test_no_implicit_conversion(self):
        for value, kind in [(None, "null"), (0, "number"), (1, "number"),
                            (0.5, "number"), ("true", "string"), ("", "string"),
                            ([], "array"), ({}, "object")]:
            with self.subTest(value=value):
                raw = json.dumps({"enabled": value}).encode()
                self.assertIn(f"expected boolean, got {kind}",
                              self.check_cli(raw, *FLAG, status=1))
        self.assertIn("got boolean", self.check_cli(b'true', '--required', '=number', status=1))

    def test_multiple_errors_without_values(self):
        errors = self.check_cli(b'{"name":"do-not-print","rows":[{}]}',
                                '--required', '/name=object', '--required', '/rows/0/id=number',
                                '--optional', '/rows/1=object', status=1)
        self.assertIn('/name', errors)
        self.assertIn('/rows/0/id', errors)
        self.assertIn('missing', errors)
        self.assertNotIn('do-not-print', errors)
        self.assertEqual(len(errors.splitlines()), 2)

    def test_paths_and_types(self):
        self.check_cli(b'{"a/b":{"~":[null,1.25,"text"]}}',
                       '--required', '=object', '--required', '/a~1b/~0=array',
                       '--required', '/a~1b/~0/0=null', '--required', '/a~1b/~0/1=number',
                       '--required', '/a~1b/~0/2=string')
        self.check_cli(b'{"":true,"01":false}', '--required', '/=boolean',
                       '--required', '/01=boolean')
        for path in ('/01', '/-1', '/x', '/' + '9' * 5000):
            with self.subTest(path=path[:8]):
                self.check_cli(b'[1]', '--required', path + '=number', status=1)

    def test_optional_child_does_not_allow_wrong_parent_type(self):
        self.check_cli(b'{}', '--optional', '/settings/enabled=boolean')
        for data in (b'{"settings":null}', b'{"settings":1}', b'{"settings":[]}'):
            with self.subTest(data=data):
                self.check_cli(data, '--optional', '/settings/enabled=boolean', status=1)

    def test_reject_invalid_documents(self):
        for data in (b'', b'{"x":}', b'true false', b'\xff', b'NaN', b'Infinity',
                     b'-Infinity', b'{"x":{"flag":true,"fl\\u0061g":false}}',
                     b'[' * 2000 + b']' * 2000):
            with self.subTest(data=data[:24]):
                self.check_cli(data, status=1)
        errors = self.check_cli(b'{\n"x":\n}', status=1)
        self.assertIn('line 3', errors)

    def test_nesting_limit_ignores_quoted_brackets(self):
        payload = json.dumps('"' + '[{' * 300 + '\\').encode()
        self.check_cli(b'[' * 256 + payload + b']' * 256)
        errors = self.check_cli(b'[' * 256 + b'{"a":0}' + b']' * 256, status=1)
        self.assertIn('256', errors)
        self.check_cli(b'{"x":' * 257 + b'0' + b'}' * 257, status=1)

    def test_depth_is_not_total_container_count(self):
        # Many siblings, quoted openers and escaped quotes must not count as nesting.
        # Unmatched openers expose a scanner that counts brackets inside strings.
        siblings = json.dumps([{'label': '"[{'}] * 300).encode()
        self.check_cli(siblings, '--required', '/299/label=string')
        # Both kinds of opener count, even when neither alone exceeds the limit.
        outer = b'[{"value":' * 128
        close = b'}]' * 128
        self.check_cli(outer + b'false' + close)
        error = self.check_cli(outer + b'[]' + close, status=1)
        self.assertIn('nesting exceeds 256', error)

    def test_invalid_rules(self):
        for rule in ('enabled=boolean', '/a~2b=number', '/a=', '/x=bool', '/x'):
            with self.subTest(rule=rule):
                self.check_cli(b'{}', '--required', rule, status=2)

    def test_repeated_rules(self):
        errors = self.check_cli(b'{}', *FLAG, '--required', '/enabled=boolean', *FLAG, status=1)
        self.assertEqual(errors.splitlines(), ['"/enabled": missing required field'])
        self.check_cli(b'{"enabled":true}', *FLAG, *FLAG, '--required', '/enabled=boolean')
        for option in ('--optional', '--required'):
            errors = self.check_cli(b'{}', *FLAG, option, '/enabled=string', status=2)
            self.assertIn('conflicting types', errors)

    def test_size_boundary(self):
        limit = 8 * 1024 * 1024
        payload = b'"' + b'a' * (limit - 2) + b'"'
        self.check_cli(payload, '--required', '=string')
        self.assertIn('exceeds', self.check_cli(payload + b' ', status=1))

    def test_pointer_display_does_not_change_lookup(self):
        prefix = '名' * 500
        data = json.dumps({prefix + 'a': True}).encode()
        errors = self.check_cli(data, '--required', '/' + prefix + 'a=boolean',
                                '--required', '/' + prefix + 'b=boolean', status=1)
        self.assertIn('b": missing', errors)
        self.assertLess(len(errors), 256)

    def test_numeric_tokens_on_stdin(self):
        self.check_cli(b'[1e9999,' + b'9' * 5000 + b']', '--required', '/0=number',
                       '--required', '/1=number', path='-')

    def test_file_is_read_only(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'input file.json'
            self.check_cli(b'', path=path, status=2)
            self.assertFalse(path.exists())
            data = '{"label":"中文","enabled":null}'.encode()
            path.write_bytes(data)
            self.check_cli(b'', path=path)
            self.check_cli(b'', *FLAG, path=path, status=1)
            self.assertEqual(path.read_bytes(), data)
            self.assertEqual(list(path.parent.iterdir()), [path])


if __name__ == "__main__":
    unittest.main()
