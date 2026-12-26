#!/usr/bin/env bash
# Check tracked C/C++ formatting, text whitespace, Markdown headings and shell syntax.
# Tabs are allowed in sources and Makefiles, not in shell scripts and documentation.
#
# Everything the check looks at is tracked by git, so build output and .scratch stay out of it.
set -eu
cd "$(dirname "$0")/.."

fail=0
# One formatter version everywhere: the DDK images bundle a different clang-format per
# KMI, and the oldest ones reject scripts/.clang-format's InheritParentConfig. The CI
# step pins the version and passes it here; unset means whatever the host has, which
# is how the tree is formatted locally.
clang_format=${CLANG_FORMAT:-clang-format}
note() {
  echo "  $1"
  fail=1
}

# Enumerate once, preserving literal paths. A failed git or an empty group
# must never turn into a successful run over zero files.
list=$(mktemp)
trap 'rm -f -- "$list"' EXIT
if ! git ls-files -z > "$list"; then
  echo "  git ls-files failed; refusing to check an unknown set" >&2
  exit 1
fi
cxx=() text=() sh=()
while IFS= read -r -d '' f; do
  case "$f" in
  *.png | *.jpg | *.gif | *.zip | *.ko | *.apk | *.jar | *.so) continue ;;
  *.c | *.cc | *.cpp | *.h | *.hpp) cxx+=("$f") ;;
  *.sh) sh+=("$f") ;;
  esac
  text+=("$f")
done < "$list"
if (( ${#cxx[@]} == 0 || ${#sh[@]} == 0 )); then
  echo "  tracked-file enumeration came back empty for C/C++ or shell; refusing" >&2
  exit 1
fi

echo "clang-format: ${#cxx[@]} files"
if ! diff=$("$clang_format" --dry-run -Werror -- "${cxx[@]}" 2>&1); then
  printf '%s\n' "$diff" | sed 's/^/  /'
  note 'clang-format found differences'
fi

# ---- whitespace and line endings -----------------------------------------
echo "whitespace: ${#text[@]} files"
# Read each text file once, without newline translation. Aggregate violations
# in one process rather than forking several utilities for each path.
if ! python3 - "${text[@]}" <<'PY'
from pathlib import Path
import re
import sys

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
        if re.search(rb"^#+[^ #\n]", data, re.M):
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
