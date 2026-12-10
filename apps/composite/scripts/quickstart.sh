#!/usr/bin/env bash
# Interactive, synthetic and loopback-only. Never pass these sample passwords on argv.
set -euo pipefail
repo="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../../.." && pwd -P)"
usage() {
    echo "Usage: $0 start [port] | resume PRIVATE_RUN_DIRECTORY [port]" >&2
    exit 2
}
case ${1:-} in
    start) (( $# <= 2 )) || usage; mode=start; port=${2:-8000} ;;
    resume) (( $# == 2 || $# == 3 )) || usage; mode=resume; port=${3:-8000} ;;
    *) usage ;;
esac
[[ $port =~ ^[1-9][0-9]{0,4}$ ]] && (( port <= 65535 )) || usage

# The demo never inherits existing account or database overrides.
unset HELPDESK_DB_FILE CLASSDESK_BOOTSTRAP_PASSWORD CLASSDESK_VIEWER_BOOTSTRAP_PASSWORD
unset HELPDESK_REQUESTER_A_PASSWORD HELPDESK_REQUESTER_B_PASSWORD HELPDESK_AGENT_PASSWORD
unset ENROLMENT_LEARNER_A_PASSWORD ENROLMENT_LEARNER_B_PASSWORD ENROLMENT_REVIEWER_PASSWORD
export HELPDESK_MODE=demo
umask 077

if [[ $mode == resume ]]; then
    directory="$(cd -- "$2" && pwd -P)"
    [[ -f "$directory/classdesk-composite.sqlite3" && ! -L "$directory/classdesk-composite.sqlite3" ]] || {
        echo "No preview database in that directory; refusing to create one." >&2
        exit 2
    }
fi

cd -- "$repo"
target=${CARGO_TARGET_DIR:-"$repo/apps/composite/target"}
[[ $target = /* ]] || target="$repo/$target"
export CARGO_TARGET_DIR="$target"
cargo +1.94.0 build --locked --manifest-path apps/composite/Cargo.toml --features enrolment-format

if [[ $mode == start ]]; then
    prompt() {
        local name=$1 key=$2 value seen
        printf 'Choose a unique throwaway password for %s (12+ characters): ' "$name" >&2
        if ! IFS= read -rs value; then
            printf '\nSetup cancelled; no demo database created.\n' >&2
            exit 2
        fi
        printf '\n' >&2
        if (( ${#value} < 12 )); then
            echo "Password too short; start again with five distinct throwaway passwords." >&2
            exit 2
        fi
        for seen in "${passwords[@]}"; do
            if [[ $seen == "$value" ]]; then
                echo "Use a different throwaway password for each account." >&2
                exit 2
            fi
        done
        passwords+=("$value")
        export "$key=$value"
    }
    passwords=()
    prompt demo CLASSDESK_BOOTSTRAP_PASSWORD
    prompt requester-a HELPDESK_REQUESTER_A_PASSWORD
    prompt agent HELPDESK_AGENT_PASSWORD
    prompt learner-a ENROLMENT_LEARNER_A_PASSWORD
    prompt reviewer ENROLMENT_REVIEWER_PASSWORD
    unset passwords
    directory="$(mktemp -d "${TMPDIR:-/tmp}/classdesk-cot-preview.XXXXXXXX")"
fi

cd -- "$directory"
printf 'Preview directory: %s\nSchool: http://127.0.0.1:%s/school/admin/\nHelp Desk: http://127.0.0.1:%s/helpdesk/\nCourse Enrolment: http://127.0.0.1:%s/enrol/\n' "$directory" "$port" "$port" "$port"
exec "$target/debug/classdesk-composite" --port "$port"
