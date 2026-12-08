#!/bin/sh
# Build both feature variants, then prove a migration on a disposable DB.
set -eu
cd "$(dirname "$0")/.."
build_dir="$(mktemp -d)"
trap 'rm -rf "$build_dir"' EXIT
trap 'exit 130' HUP INT TERM
export RUSTUP_TOOLCHAIN=1.94.0
export CARGO_PROFILE_DEV_DEBUG="${CARGO_PROFILE_DEV_DEBUG:-0}"
export PYTHONDONTWRITEBYTECODE=1
: "${CARGO_TARGET_DIR:=$(pwd)/target}"
case "$CARGO_TARGET_DIR" in /*) ;; *) CARGO_TARGET_DIR="$(pwd)/$CARGO_TARGET_DIR" ;; esac
export CARGO_TARGET_DIR
cargo fmt --check
cargo build --locked --no-default-features
cp "$CARGO_TARGET_DIR/debug/classdesk-composite" "$build_dir/v1"
cargo build --locked
cp "$CARGO_TARGET_DIR/debug/classdesk-composite" "$build_dir/v2"
python3 -u tests/upgrade.py "$build_dir/v1" "$build_dir/v2"
