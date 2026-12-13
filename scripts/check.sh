#!/usr/bin/env bash
# Everything but the live Prometheus run (scripts/live-test.sh):
#
#  1. okkama fmt --check, okkama lint and okkama check on every source;
#  2. the unit tests: `okkama run -t` on the package's modules (their test
#     blocks and doc examples) and on every tests/*.ok suite;
#  3. the README's quickstart is examples/quickstart.ok, byte for byte;
#  4. a clean external Blade project with a copy of this repository as its
#     dependency: blade sync, blade build and blade run of the quickstart,
#     whose output must be examples/quickstart.expected; the server example
#     must build too.
#
# Needs okkama and blade (0.7.5) on PATH, rsync and python3.
set -euo pipefail
here="$(cd "$(dirname "$0")/.." && pwd)"
cd "$here"
status=0
step() { echo "== $*"; }

step "format"
okkama fmt --check src/*.ok tests/*.ok examples/*.ok || status=1

step "lint and check (package and suites)"
for f in src/*.ok tests/*.ok; do
    okkama check "$f" || status=1
    okkama lint "$f" || status=1
done

step "unit tests"
for f in src/*.ok tests/*.ok; do
    echo "-- okkama run -t $f"
    okkama run -t "$f" || status=1
done

step "README quickstart is examples/quickstart.ok"
python3 -I - "$here" <<'PY' || status=1
import re, sys, pathlib
root = pathlib.Path(sys.argv[1])
readme = (root / "README.md").read_text(encoding="utf-8")
m = re.search(r"<!-- quickstart:begin -->\n```typescript\n(.*?)```\n<!-- quickstart:end -->", readme, re.S)
if not m:
    sys.exit("README.md has no quickstart block between the markers")
if m.group(1) != (root / "examples/quickstart.ok").read_text(encoding="utf-8"):
    sys.exit("README.md quickstart differs from examples/quickstart.ok")
m = re.search(r"<!-- output:begin -->\n```text\n(.*?)```\n<!-- output:end -->", readme, re.S)
if not m or m.group(1) != (root / "examples/quickstart.expected").read_text(encoding="utf-8"):
    sys.exit("README.md quickstart output differs from examples/quickstart.expected")
print("README quickstart and its output match the examples")
PY

step "clean Blade project: quickstart (sync, build, run)"
app="$("$here/scripts/blade-project.sh" "$here/.test/quickstart" examples/quickstart.ok)"
(cd "$app" && okkama lint src/main.ok && blade build && blade run > ../output.txt) || status=1
if ! diff -u examples/quickstart.expected "$here/.test/quickstart/output.txt"; then
    echo "quickstart output differs from examples/quickstart.expected" >&2
    status=1
fi

step "clean Blade project: server example (sync, build)"
app="$("$here/scripts/blade-project.sh" "$here/.test/server" examples/server.ok)"
(cd "$app" && okkama lint src/main.ok && blade build) || status=1

[[ $status == 0 ]] && echo "all checks passed" || echo "CHECKS FAILED" >&2
exit $status
