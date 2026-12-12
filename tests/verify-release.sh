#!/bin/sh
# Run the same no-secret release gate locally and in GitHub Actions.
set -eu
cd "$(dirname "$0")/.."
root="$(pwd)"
scratch="$(mktemp -d)"
trap 'rm -rf "$scratch"' EXIT
trap 'exit 130' HUP INT TERM
export RUSTUP_TOOLCHAIN=1.94.0
export CARGO_PROFILE_DEV_DEBUG="${CARGO_PROFILE_DEV_DEBUG:-0}"
export PYTHONDONTWRITEBYTECODE=1
: "${CARGO_TARGET_DIR:=$root/target}"
case "$CARGO_TARGET_DIR" in /*) ;; *) CARGO_TARGET_DIR="$root/$CARGO_TARGET_DIR" ;; esac
export CARGO_TARGET_DIR
case "${1:-}" in
    --browser) browser=--browser ;;
    '') browser= ;;
    *) echo 'Usage: tests/verify-release.sh [--browser]' >&2; exit 2 ;;
esac

python3 -c 'import sys; assert sys.version_info[:2] == (3, 12), "Python 3.12 is required"'
openssl version
echo "Release receipt: $(git rev-parse HEAD 2>/dev/null || printf 'source archive')"
rustc --version
python3 --version

cargo fmt --check
cargo build --locked
bin="$CARGO_TARGET_DIR/debug"
python3 tests/schema_cli.py "$bin/classdesk-schema"
python3 tests/quiz_migration.py "$bin/classdesk"
python3 tests/smoke.py "$bin/classdesk"
python3 tests/app_flow.py "$bin/classdesk"

"$bin/classdesk-new" "$scratch/scaffold"
if "$bin/classdesk-new" "$scratch/scaffold"; then
    echo 'Scaffold unexpectedly accepted an existing folder' >&2
    exit 1
fi
# Make an app-local change that the origin ClassDesk binary cannot satisfy.
# Both builds can share dependencies, but they produce distinct executables.
(
    cd "$scratch/scaffold"
    python3 - <<'PYCODE'
from pathlib import Path

template = Path("templates/dashboard.html")
original = template.read_text(encoding="utf-8")
assert original.count("<h1>School overview</h1>") == 1
template.write_text(
    original.replace("<h1>School overview</h1>", "<h1>Community Workshop</h1>"),
    encoding="utf-8",
)
PYCODE
    cargo build --locked
    python3 tests/app_flow.py "$bin/classdesk-starter" 'Community Workshop'
)

python3 tests/django_oracle.py
for fixture in quiz workshop; do
    python3 tools/export_django_fixture.py --fixture "$fixture" > "$scratch/$fixture.json"
    diff -u "schema/$fixture-django.json" "$scratch/$fixture.json"
done
if [ -n "$browser" ]; then
    apps/helpdesk/tests/run.sh "$browser"
else
    apps/helpdesk/tests/run.sh
fi
apps/composite/tests/run.sh
echo 'PASS full local release gate (no deployment or external secrets)'
