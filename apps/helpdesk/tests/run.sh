#!/bin/sh
# Use one target to reuse dependency compilation, but test two distinct binaries.
set -eu
case "${1:-}" in
    --browser) browser=1 ;;
    '') browser=0 ;;
    *) echo 'Usage: apps/helpdesk/tests/run.sh [--browser]' >&2; exit 2 ;;
esac
export RUSTUP_TOOLCHAIN=1.94.0
export PYTHONDONTWRITEBYTECODE=1
cd "$(dirname "$0")/.."
build_dir="$(mktemp -d)"
trap 'rm -rf "$build_dir"' EXIT HUP INT TERM
if [ -z "${CARGO_TARGET_DIR:-}" ]; then
    CARGO_TARGET_DIR="$(pwd)/target"
elif [ "${CARGO_TARGET_DIR#/}" = "$CARGO_TARGET_DIR" ]; then
    CARGO_TARGET_DIR="$(pwd)/$CARGO_TARGET_DIR"
fi
export CARGO_TARGET_DIR
cargo fmt --check
cargo build --locked --no-default-features
cp "$CARGO_TARGET_DIR/debug/classdesk-helpdesk" "$build_dir/v1"
cargo build --locked
cp "$CARGO_TARGET_DIR/debug/classdesk-helpdesk" "$build_dir/v2"
python3 -u tests/upgrade_flow.py "$build_dir/v1" "$build_dir/v2"
python3 -u tests/settings_flow.py "$build_dir/v2"
python3 -u tests/backup_restore.py "$build_dir/v2"

if [ "$browser" -eq 1 ]; then
    python3 -u tests/tls_smoke.py "$build_dir/v2"
else
    echo 'NOTE: Chromium HTTPS UI check not requested; the native recovery test still runs behind loopback TLS.'
fi
