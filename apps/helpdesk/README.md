# Help desk | Cot application proof

A second runnable Cot 0.8.0 application, independent of the school starter and
schema importer. It has a simple server-rendered sign-in, requester desk, ticket
details, and agent queue. The local accounts are synthetic, and there is no
public registration or credential reset.

## Try it locally

Requires Rust 1.94, Python 3.12 for the tests, and SQLite via Cargo's bundled
dependency. From this directory, use a **new directory/database for demo data**:

```sh
# Bash: choose three distinct throwaway passwords, one for each demo account.
read -rs -p 'Requester A password: ' HELPDESK_REQUESTER_A_PASSWORD; echo
read -rs -p 'Requester B password: ' HELPDESK_REQUESTER_B_PASSWORD; echo
read -rs -p 'Agent password: ' HELPDESK_AGENT_PASSWORD; echo
export HELPDESK_MODE=demo
export HELPDESK_REQUESTER_A_PASSWORD HELPDESK_REQUESTER_B_PASSWORD HELPDESK_AGENT_PASSWORD
cargo run --locked -- --listen 127.0.0.1:8010
```

Open <http://127.0.0.1:8010/>. Sign in as `requester-a`, `requester-b`, or
`agent`. Requesters can submit tickets and read their own only. The agent sees
both queues and can move tickets `open → in_progress → resolved`. A requester
cannot choose an owner or initial state; those are supplied by the server. The
agent cannot open a ticket through the requester form. Use the separate local
credentials and sign out before switching accounts.

The bootstrap values create accounts only if missing; they do not change
passwords or roles. Cot stores account hashes and the app's roles and tickets in
`helpdesk.sqlite3` in the current directory. Do not commit this database. Unset
the three environment variables after the first run.

## Separate configured profile and offline accounts

The application requires an explicit `HELPDESK_MODE`: `demo` or `configured`.
Only demo accepts the three bootstrap password variables and an omitted
`HELPDESK_DB_FILE`. Configured mode requires an existing writable SQLite file
at a normalized absolute Unix path. Its path segments may use letters, numbers,
dots, underscores and dashes; URL syntax, traversal and implicit database
creation are rejected. A disposable database you inspect in both test profiles
is not an installation strategy. Use a separate database for each mode.

Configured mode has no built-in accounts or web signup. Provision accounts
while the server is stopped, so schema startup and provisioning do not race.
The offline task uses Cot's migration engine and password storage; it creates
both account and role in one transaction and never updates an existing account.
It does not attach a web listener. For example, from a private disposable
directory, set `HELPDESK_DB_FILE` to a file path which does not yet exist:

```sh
export HELPDESK_MODE=configured
export HELPDESK_DB_FILE=/absolute/private/helpdesk.sqlite3
# Create only a new file. Keep the private directory writable by the app
# so SQLite can create sidecar files.
(umask 077; set -C; : > "$HELPDESK_DB_FILE")
unset HELPDESK_REQUESTER_A_PASSWORD HELPDESK_REQUESTER_B_PASSWORD HELPDESK_AGENT_PASSWORD
read -rs -p 'New agent password: ' password; echo
printf '%s\n' "$password" | cargo run --locked -- create-account support-admin agent
unset password
```

Use the same command with a different username and `requester` for a requester.
The task reads one line from stdin, not command-line arguments. Provide 12–256
bytes and use a strong unique password. The three demo names are reserved. The
web runtime refuses to serve configured databases with demo accounts or demo
databases with configured roles. Cot's `check` verifies inputs and database
connectivity; it does not run startup migrations or initialization checks.

Configured mode always emits a host-only `__Host-helpdesk` session cookie with
`Secure`, `HttpOnly` and `SameSite=Strict`. Do not run it publicly or clear
the Secure flag to make ordinary HTTP login work. A real deployment would need
verified HTTPS termination, operations and recovery controls, and a security
review. The optional browser smoke test below exercises a loopback HTTPS
proxy using a temporary self-signed certificate. It explicitly skips browser
certificate trust for that fixture and does not verify a production proxy.

```sh
cargo build --locked
# Requires Python Playwright, Chromium and OpenSSL.
python3 tests/tls_smoke.py target/debug/classdesk-helpdesk
```

Set `CHROMIUM` if you use a custom local Chromium executable. The test creates
its own database, credentials and certificate, and tears down both listeners.

## Verify the upgrade

```sh
tests/run.sh
```

The script builds **v1** without the category feature and **v2** with the default
features, using the same lockfile. It starts v1 in a disposable directory and
creates tickets through real HTTP requests with independent browser-style cookie
jars. The closed v1 server's database is reopened by v2, which runs Cot's normal
startup migrations and records application of `m_0002_category`. That migration
uses Cot's built-in add-field operation to add nullable `category` and performs
no data-copy/reseed step. The test compares exact rows and roles immediately
after migration, before new writes; it then creates a categorized ticket and
restarts. A separate fresh v2 database repeats the UI and permission checks.

The test verifies mixed Arabic/English text, stable IDs/owners/roles/status,
old NULL categories, new category persistence, disjoint requester lists,
cross-owner detail 404s, requester state-change 403s, agent transition
validation and a separate bad form-token rejection. The configured-profile tests also check
fail-closed inputs, offline account provisioning, the configured cookie flags,
and startup rejection of populated databases opened through the wrong mode. It inspects SQLite rows
and Cot's migration table to verify upgrade rather than a reset.

## Limits

Keep this preview on loopback and use synthetic data only. The demo contains a fixed two-role policy and
session-bound form tokens, not general RBAC or production auth. It has no TLS,
registration, recovery, email, hosted deployment, backup, rollback or concurrency
claim. Do not downgrade a real database by starting v1 on an upgraded file.
This app calls Cot's database API with bound parameters for owner-scoped reads
and a compare-and-set status update. It does not run Python apps or establish
Django compatibility.
