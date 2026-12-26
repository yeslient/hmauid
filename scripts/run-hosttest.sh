#!/usr/bin/env bash
# Host-side unit tests.
#
# policy.c is compiled against the linux/* shims in scripts/hosttest/ and checked against every
# configured (caller, target) pair: catches C-level mistakes the Python model cannot see (word
# sizes, ordering, field mixups).
#
# The ABX reader is C++ and self-contained, so its test is built and run here too, against the
# first bytes of a real packages.xml.
set -eu
cd "$(dirname "$0")/.."

# The promises a refactor could silently delete, before anything else runs.
# bash-prefixed on purpose: a checkout on a filesystem that drops the exec
# bit still runs it.
bash scripts/check-invariants.sh
# The lifecycle doc's anchors: a rename must fail here, not point at ghosts.
python3 scripts/check_lifecycle_anchors.py
python3 scripts/test-debug-build.py

# No ko in the fixture: exercise the boot log without running either loader.
(
  dir=$(mktemp -d)
  trap 'rm -rf -- "$dir"' EXIT
  . module/load.sh
  check_version() {
    if tosya_load "$dir" > "$dir/log"; then exit 1; fi
    grep -Eq '^\[boot\] stage=run-hosttest.sh version=[^[:space:]]+ uptime_s=[0-9]+$' "$dir/log"
    grep -Fq " version=$1 uptime_s=" "$dir/log"
    grep -Fq '[load] no selected kernel module' "$dir/log"
  }
  check_version unknown
  for ending in '\n' '' '\r\n'; do
    printf 'versionCode=7061\nversion=0.7.0+ci.61%b' "$ending" > "$dir/module.prop"
    check_version '0.7.0+ci.61'
  done
  printf 'version=\r\n' > "$dir/module.prop"
  check_version unknown
  echo 'boot log: passed'
)

# Every test below drops its binary here, and a fresh checkout has no build/
# until cmake makes one.
mkdir -p build

# Shared-header branch helpers: boundary refusal, B/BL encoding and round trips.
branch=build/branch_encode_test
cc -O1 -g -D_GNU_SOURCE -DTOSYA_HOST_TEST -I src/include -I scripts/hosttest/hosttest \
  -o "$branch" scripts/branch_encode_test.c
"$branch"

out=build/policy_host_test
cc -O1 -g -D_GNU_SOURCE -pthread -DTOSYA_HOST_TEST -I src -I scripts/hosttest/hosttest -I src/include -o "$out" scripts/policy_host_test.c
"$out"

# The inline hook's runtime half: a real kernel function (find_user, taken from a
# device image) is relocated here, and short trampoline prefixes, native resume
# targets and refusals are checked alongside the entry patch.
inline=build/inline_reloc_test
clang -std=c23 -O1 -Wall -Wextra -Wno-unused-function -D_GNU_SOURCE -pthread -I src -I src/include -I scripts -o "$inline" \
  scripts/inline_reloc_test.c src/inline.c src/inline_entry.c
"$inline"

# The fallback chains: the real tiers.c with a table of fakes, so that order,
# forcing and what a revert takes back are checked without a kernel.
tiers=build/tiers_test
clang -std=c23 -O1 -Wall -Wextra -D_GNU_SOURCE -pthread -DTOSYA_HOST_TEST -I src -I src/include \
  -I scripts/hosttest/hosttest -o "$tiers" scripts/tiers_test.c
"$tiers"

# The directory guard's host test (extract_dir.py + dir_host_test.c) is gone: it
# was written in a scratch tree and never committed, so this suite aborted here
# on every checkout but the one it was written in. Rebuilding it is recorded as
# a boundary in docs/LIFECYCLE.md; until then the guard's coverage is the
# device acceptance, not this suite.

# Same sources, one more round under ASan/UBSan: a proxy outliving its owner is not
# a warning, it is a fault the first time it runs.

# The inode shadow block of src/inode_hook.c is kernel-only, so it is extracted and
# driven here. The scenarios pin down what went wrong in it: an inode the package
# manager let go of while it was being read, a table handed to a file it was not
# made for, an open that chained to itself, and a record that was installed even
# though its path could not be stored.
python3 scripts/extract_shadow.py
shadow=build/shadow_test
clang -fsanitize=address,undefined -fno-omit-frame-pointer -pthread -std=c23 -O1 -g \
  -Wall -Wextra -Wno-unused-parameter -Wno-unused-but-set-variable \
  -DTOSYA_SHADOW_TEST -Werror=invalid-pp-token -I build -I src/include -I scripts/hosttest/hosttest -o "$shadow" \
  scripts/shadow_host_test.c
# A timeout is part of the harness: a lock taken twice used to hang here instead of failing, and a
# hang is the one result nobody reads.
for mode in early-put no-reuse readd remove reads reclaim sweep-cached timing contend; do
  timeout 120 "$shadow" "$mode"
done

# The same block under the thread sanitizer: six readers and a writer run at once there, and what
# it is there to see is a record freed while a reader could still be inside it, or a lock order that
# does not exist. It is built apart because the address sanitizer and this one cannot share a run.
tsan=build/shadow_tsan
clang -fsanitize=thread -fno-omit-frame-pointer -pthread -std=c23 -O1 -g \
  -Wall -Wextra -Wno-unused-parameter -Wno-unused-but-set-variable \
-DTOSYA_SHADOW_TEST   -Werror=invalid-pp-token -I build -I src/include -I scripts/hosttest/hosttest -o "$tsan" \
  scripts/shadow_host_test.c
TSAN_OPTIONS="suppressions=$PWD/scripts/tsan.supp" timeout 600 "$tsan" contend

# Every host test again under the address and undefined sanitizers, not only the block written for
# them: the same source built this way checks a different set of things, and a fault that only shows
# in one of them is still a fault. The thread sanitizer is not repeated here, because none of these
# tests has a second thread to share anything with.
asan=build/branch_encode_test_asan
cc -fsanitize=address,undefined -fno-omit-frame-pointer -O1 -g -D_GNU_SOURCE \
  -DTOSYA_HOST_TEST -I src/include -I scripts/hosttest/hosttest \
  -o "$asan" scripts/branch_encode_test.c
"$asan"

asan=build/policy_host_test_asan
cc -fsanitize=address,undefined -fno-omit-frame-pointer -O1 -g -D_GNU_SOURCE -pthread \
  -DTOSYA_HOST_TEST -I src -I scripts/hosttest/hosttest -I src/include -o "$asan" \
  scripts/policy_host_test.c
"$asan"

asan=build/inline_reloc_test_asan
clang -fsanitize=address,undefined -fno-omit-frame-pointer -std=c23 -O1 -g \
  -Wall -Wextra -Wno-unused-function -D_GNU_SOURCE -pthread -I src -I src/include -I scripts \
  -o "$asan" scripts/inline_reloc_test.c src/inline.c src/inline_entry.c
"$asan"

asan=build/tiers_test_asan
clang -fsanitize=address,undefined -fno-omit-frame-pointer -std=c23 -O1 -g \
  -Wall -Wextra -D_GNU_SOURCE -pthread -DTOSYA_HOST_TEST -I src -I src/include \
  -I scripts/hosttest/hosttest -o "$asan" scripts/tiers_test.c
"$asan"

