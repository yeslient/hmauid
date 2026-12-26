#!/usr/bin/env python3
"""Run independent maintenance, JSON and diagnostic regressions with Python 3."""
import importlib
from pathlib import Path
import sys
import subprocess
import unittest


# Per-module floors catch lost coverage without rejecting newly added tests.
SUITES = {'test_maintenance': 5, 'test_json_fields': 14}
TOOLS = ('check-format.sh', 'check_lifecycle_anchors.py', 'check_json_fields.py')
DIAGNOSTICS = 'test-log-diagnostics.py'
WINDOWS_SKIPS = {
    'test_maintenance.MaintenanceChecks.test_format',
    'test_maintenance.MaintenanceChecks.test_trailing_whitespace',
}


class RegressionResult(unittest.TextTestResult):
    unexpected_skip = False

    def addSkip(self, test, reason):
        if sys.platform != 'win32' or test.id() not in WINDOWS_SKIPS:
            self.unexpected_skip = True
            reason = f'unexpected skip (fails this run): {reason}'
        super().addSkip(test, reason)

    def wasSuccessful(self):
        return super().wasSuccessful() and not self.expectedFailures and not self.unexpected_skip


def load_suite():
    sys.dont_write_bytecode = True
    scripts_dir = Path(__file__).resolve().parent
    required = [f'{name}.py' for name in SUITES] + list(TOOLS) + [DIAGNOSTICS]
    missing = [name for name in required if not (scripts_dir / name).is_file()]
    if missing:
        sys.exit('Missing regression files: ' + ', '.join(missing))

    # -P omits the script directory; sibling modules must still come from here.
    if sys.path[:1] != [str(scripts_dir)]:
        sys.path.insert(0, str(scripts_dir))
    suite = unittest.TestSuite()
    loader = unittest.TestLoader()
    for name, minimum in SUITES.items():
        tests = loader.loadTestsFromModule(importlib.import_module(name))
        count = tests.countTestCases()
        if count < minimum:
            sys.exit(f'{name}: found {count} tests, expected at least {minimum}')
        suite.addTests(tests)
    return suite


if __name__ == '__main__':
    suite = load_suite()
    scripts_dir = Path(__file__).resolve().parent
    runner = unittest.TextTestRunner(verbosity=2, resultclass=RegressionResult)
    expected = suite.countTestCases()
    result = runner.run(suite)
    if result.testsRun != expected:
        sys.exit(f'Incomplete run: ran {result.testsRun} of {expected} tests')
    if not result.wasSuccessful():
        sys.exit(1)
    skipped = len(result.skipped)
    # This standalone compile-and-run regression is not a unittest suite. Run it
    # in its own interpreter so its imports and output cannot alter the suite.
    subprocess.run([sys.executable, '-B', str(scripts_dir / DIAGNOSTICS)],
                   cwd=scripts_dir.parent, check=True, timeout=60)
    print(f'Independent regressions: {result.testsRun - skipped} passed, {skipped} skipped',
          file=sys.stderr)
    print('Independent log diagnostics: passed', file=sys.stderr)
