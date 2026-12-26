#!/usr/bin/env bash
# Check tracked files, or an explicit list of new files, for repository formatting rules.
# Tabs are allowed in sources and Makefiles, not in shell scripts and documentation.
# Usage: bash scripts/check-format.sh [--files REPO_RELATIVE_PATH ...]
set -eu
cd "$(dirname "$0")/.."

fail=0
# The CI step pins the formatter; local checks use whatever the host has.
clang_format=${CLANG_FORMAT:-clang-format}
note() {
  echo "  $1"
  fail=1
}

# Git Bash may resolve python3 to the Windows Store alias, not the interpreter.
python=python3
case "$OSTYPE" in
  msys*|cygwin*) if command -v python >/dev/null; then python=python; fi ;;
esac

usage() {
  echo 'NOT RUN: expected --files followed by nonempty repository-relative paths' >&2
  exit 2
}

files=()
if (( $# )); then
  [[ $1 == --files && $# -gt 1 ]] || usage
  shift
  for path in "$@"; do
    [[ -n $path ]] || usage
    files+=("$path")
  done
else
  list=$(mktemp)
  trap 'rm -f -- "$list"' EXIT
  if ! git ls-files -z >"$list"; then
    echo '  git ls-files failed; refusing to check an unknown set' >&2
    exit 1
  fi
  while IFS= read -r -d '' path; do
    files+=("$path")
  done < "$list"
fi
cxx=() text=() sh=()
for f in "${files[@]}"; do
  case "$f" in
  *.png | *.jpg | *.gif | *.zip | *.ko | *.apk | *.jar | *.so)
    (( $# )) || continue
    echo "format: FAILED: unsupported file type: $f" >&2
    exit 1 ;;
  *.c | *.cc | *.cpp | *.h | *.hpp) cxx+=("$f") ;;
  *.sh) sh+=("$f") ;;
  esac
  text+=("$f")
done
if (( $# == 0 && ( ${#cxx[@]} == 0 || ${#sh[@]} == 0 ) )); then
  echo '  tracked-file enumeration came back empty for C/C++ or shell; refusing' >&2
  exit 1
fi

if ! command -v "$python" >/dev/null; then
  echo "format: BLOCKED: $python unavailable" >&2
  exit 2
fi
if (( $# )); then
  # Validate the whole list before handing any path to a reader or formatter.
  "$python" - "${text[@]}" <<'PY'
from pathlib import Path
import sys

for name in sys.argv[1:]:
    path = Path(name)
    if (path.anchor or '..' in path.parts or '.git' in path.parts
            or any(p.is_symlink() for p in (path, *path.parents))
            or not path.is_file() or Path.cwd() not in path.resolve().parents):
        sys.exit(f'format: FAILED: missing or invalid repository file: {name!r}')
PY
fi

if (( ${#cxx[@]} )); then
  echo "clang-format: ${#cxx[@]} files"
  if ! command -v -- "$clang_format" >/dev/null; then
    echo "format: BLOCKED: $clang_format unavailable" >&2
    exit 2
  fi
  if ! diff=$("$clang_format" --dry-run -Werror -- "${cxx[@]}" 2>&1); then
    printf '%s\n' "$diff" | sed 's/^/  /'
    note 'clang-format found differences'
  fi
fi

# ---- whitespace and line endings -----------------------------------------
echo "whitespace: ${#text[@]} files"
# Read each text file once, without newline translation. Aggregate violations
# in one process rather than forking several utilities for each path.
if ! "$python" - "${text[@]}" <<'PY'
from pathlib import Path
import re
import sys


def has_bad_heading(data):
    # Only the heading rule ignores code. Whitespace checks still use all bytes.
    fence = None
    for line in data.splitlines():
        match = re.match(rb' {0,3}(`{3,}|~{3,})(.*)', line)
        if match:
            marker, info = match.groups()
            if fence:
                if marker.startswith(fence) and not info.strip():
                    fence = None
            elif marker.startswith(b'~') or b'`' not in info:
                fence = marker
        elif not fence and re.match(rb'#+[^ #]', line):
            return True
    return False


failed = False
for name in sys.argv[1:]:
    path = Path(name)
    label = repr(name) if not name.isprintable() else name
    try:
        data = path.read_bytes()
    except OSError as error:
        if path.is_dir():  # Git submodule
            continue
        print(f"  {label}: {error.strerror}")
        failed = True
        continue
    issues = []
    if name.endswith((".sh", ".yml", ".yaml", ".prop", ".md", ".txt", ".cmake")) and b"\t" in data:
        issues.append("contains a tab")
    if name.endswith(".md"):
        if not data.startswith(b"# "):
            issues.append("first line is not a markdown heading")
        if has_bad_heading(data):
            issues.append("a heading has no space after its hashes")
    if re.search(rb"[ \t]\r?$", data, re.M):
        issues.append("trailing whitespace")
    if b"\r" in data:
        issues.append("CRLF line ending")
    if data and not data.endswith(b"\n"):
        issues.append("no newline at end of file")
    for issue in issues:
        print(f"  {label}: {issue}")
        failed = True
sys.exit(int(failed))
PY
then
  fail=1
fi

echo "shell: ${#sh[@]} files"
for f in "${sh[@]}"; do bash -n -- "$f" || note "$f: syntax"; done

echo
if [ "$fail" = 0 ]; then
  echo 'format: OK'
else
  echo 'format: FAILED'
fi
exit "$fail"
