#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
export RUSTUP_TOOLCHAIN=1.94.0
export CARGO_PROFILE_DEV_DEBUG="${CARGO_PROFILE_DEV_DEBUG:-0}"
: "${CARGO_TARGET_DIR:=$(pwd)/target}"
case "$CARGO_TARGET_DIR" in /*) ;; *) CARGO_TARGET_DIR="$(pwd)/$CARGO_TARGET_DIR" ;; esac
export CARGO_TARGET_DIR
cargo build --locked --features approval-receipts
python3 -u tests/receipts.py "$CARGO_TARGET_DIR/debug/classdesk-enrolment"
