#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
export RUSTUP_TOOLCHAIN=1.94.0
export CARGO_PROFILE_DEV_DEBUG="${CARGO_PROFILE_DEV_DEBUG:-0}"
export PYTHONDONTWRITEBYTECODE=1
: "${CARGO_TARGET_DIR:=$(pwd)/target}"
case "$CARGO_TARGET_DIR" in /*) ;; *) CARGO_TARGET_DIR="$(pwd)/$CARGO_TARGET_DIR" ;; esac
export CARGO_TARGET_DIR
for tool in age age-keygen; do command -v "$tool" >/dev/null || { echo "$tool is required" >&2; exit 1; }; done
cargo build --locked --features enrolment-format
python3 -u tests/enrolment-recovery.py "$CARGO_TARGET_DIR/debug/classdesk-composite" scripts/synthetic_snapshot.py
