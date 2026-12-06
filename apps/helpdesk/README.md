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
validation and a separate bad form-token rejection. It inspects SQLite rows
and Cot's migration table to verify upgrade rather than a reset.

## Limits

Loopback and synthetic data only. The demo contains a fixed two-role policy and
session-bound form tokens, not general RBAC or production auth. It has no TLS,
registration, recovery, email, hosted deployment, backup, rollback or concurrency
claim. Do not downgrade a real database by starting v1 on an upgraded file.
This app calls Cot's database API with bound parameters for owner-scoped reads
and a compare-and-set status update. It does not run Python apps or establish
Django compatibility.
