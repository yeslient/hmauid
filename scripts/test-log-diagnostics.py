#!/usr/bin/env python3
"""Host-only checks for file error labels and the diagnostic log assertions."""
import os
from pathlib import Path
import shlex
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]


def function(path, signature):
    # Like test-debug-build.py, compile only the helpers under test. A changed
    # signature must fail the test, never silently switch to a copied version.
    source = (ROOT / path).read_text(encoding="utf-8")
    if source.count(signature) != 1:
        raise ValueError(f"expected one {signature} in {path}")
    start = source.index(signature)
    return source[start:source.index("\n}", start) + 2]


mapping = function("src/tools/apk_collector.cpp", "std::string_view failure_kind(")
matcher = function("scripts/sync_flow_test.cpp", "bool scan_summary_is(")
program = r'''
#include <cassert>
#include <filesystem>
#include <fstream>
#include <iostream>
#include <ranges>
#include <string>
#include <string_view>
#include <system_error>
#include <unistd.h>
namespace fs = std::filesystem;
''' + mapping + "\n" + matcher + r'''

int main() {
    // Only the mapping from filesystem status to a diagnostic label is under
    // test. Never touch installed applications, Android paths or device state.
    auto check = [](const fs::path &path, std::string_view expected) {
        std::error_code ec;
        const bool regular = fs::is_regular_file(path, ec);
        assert(!regular && failure_kind(ec) == expected);
    };
    std::ofstream("file").put('x');
    fs::create_directory("folder");
    check("absent", "missing");
    check("file/child", "not_directory");
    check("folder", "not_regular");
    check(std::string(5000, 'x'), "other_error");
    if (geteuid() != 0) {
        fs::permissions("folder", fs::perms::none);
        check("folder/child", "denied");
        fs::permissions("folder", fs::perms::owner_all);
    } else {
        std::cout << "SKIP: directory access denial needs a non-root user\n";
    }
    // Do not induce a physical I/O failure to test the EIO mapping.
    using enum std::errc;
    assert(failure_kind(make_error_code(io_error)) == "io");
    assert(failure_kind(make_error_code(permission_denied)) == "denied");
    assert(failure_kind(make_error_code(operation_not_permitted)) == "denied");
    std::cout << "filesystem labels and simulated errors: passed\n" << std::flush;

    const std::string prefix = "[sync-tool 12-26 01:10:00] ! APK scan issues: ";
    for (std::string key : {"missing", "denied", "io", "not_directory", "other_error",
                            "not_regular", "no_path", "no_apk", "ambiguous"}) {
        const auto one = key + "=1";
        const auto line = prefix + one + "\n";
        assert(scan_summary_is("another line\n" + line + "end\n", one));
        assert(scan_summary_is(prefix + one, one));
        assert(!scan_summary_is(prefix + key + "=10\n", one));
        assert(!scan_summary_is(prefix + key + "=100\n", one));
        assert(!scan_summary_is(prefix + one + " extra=1\n", one));
        assert(!scan_summary_is(prefix + one + " /tmp/demo\n", one));
        assert(!scan_summary_is(line + line, one));
        assert(!scan_summary_is(one, one));
        const auto unrelated = "[other] ! APK scan issues: " + one + "\n";
        assert(!scan_summary_is(unrelated, one));
        assert(scan_summary_is(unrelated + line + unrelated, one));
        assert(!scan_summary_is("[sync-tool 12-26 01:10:00] quoted: " + line, one));
    }
    assert(scan_summary_is(prefix + "denied=2 missing=10\n", "denied=2 missing=10"));
    std::cout << "exact log records: passed\n";
}
'''

with tempfile.TemporaryDirectory(prefix="log-diagnostics-") as temp:
    compiler = shlex.split(os.environ.get("CXX", "g++"))
    subprocess.run(compiler + ["-std=c++23", "-UNDEBUG", "-Wall", "-Wextra", "-Werror",
                               "-x", "c++", "-", "-o", "diagnostics"],
                   cwd=temp, input=program, text=True, check=True, timeout=60)
    subprocess.run(["./diagnostics"], cwd=temp, check=True, timeout=10)
