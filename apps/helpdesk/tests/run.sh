#!/bin/sh
# Use one target to reuse dependency compilation, but test two distinct binaries.
set -eu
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
