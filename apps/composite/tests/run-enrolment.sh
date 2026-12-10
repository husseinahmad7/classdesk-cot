#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
binaries="$(mktemp -d)"
trap 'rm -rf "$binaries"' EXIT
trap 'exit 130' HUP INT TERM
export RUSTUP_TOOLCHAIN=1.94.0
export CARGO_PROFILE_DEV_DEBUG="${CARGO_PROFILE_DEV_DEBUG:-0}"
export PYTHONDONTWRITEBYTECODE=1
: "${CARGO_TARGET_DIR:=$(pwd)/target}"
case "$CARGO_TARGET_DIR" in /*) ;; *) CARGO_TARGET_DIR="$(pwd)/$CARGO_TARGET_DIR" ;; esac
export CARGO_TARGET_DIR
cargo fmt --check
cargo build --locked --features enrolment
cp "$CARGO_TARGET_DIR/debug/classdesk-composite" "$binaries/v1"
cargo build --locked --features enrolment-format
cp "$CARGO_TARGET_DIR/debug/classdesk-composite" "$binaries/v2"
python3 -u tests/enrolment-upgrade.py "$binaries/v1" "$binaries/v2"
