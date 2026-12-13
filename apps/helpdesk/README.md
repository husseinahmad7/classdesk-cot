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
registration, recovery, email, hosted deployment, automated backup policy, rollback or concurrency
claim. Do not downgrade a real database by starting v1 on an upgraded file.
This app calls Cot's database API with bound parameters for owner-scoped reads
and a compare-and-set status update. It does not run Python apps or establish
Django compatibility.

## Native SQLite backup and restore

In **configured** mode only, use a new absolute filename in a directory owned by
the service account with no group or public permissions (for example, mode
0700). Treat every snapshot as sensitive: it includes tickets and password
hashes. Protect it with the same access controls as the live database.

```sh
# Set HELPDESK_DB_FILE to the running source database before backing it up.
target/debug/classdesk-helpdesk database-report
target/debug/classdesk-helpdesk backup-db /private/snapshots/helpdesk-01.sqlite3

# Restore into a different, unused path. The snapshot is read-only input.
HELPDESK_DB_FILE=/private/snapshots/helpdesk-01.sqlite3 \
  target/debug/classdesk-helpdesk restore-db /private/restores/helpdesk-copy.sqlite3
```

These commands do not stop or modify the live database, switch the application
to the restore, or overwrite existing names. They use Cot's bundled SQLite
connection and [bound `VACUUM INTO`](https://sqlite.org/lang_vacuum.html#vacuuminto),
not a raw copy of a running database. The generated database is checked with
SQLite integrity and foreign-key checks and compared to the binary's known
help-desk schema version. It is staged under the private destination, synced,
and then placed with an atomic no-overwrite link; the destination filesystem
must support regular files, hard links and directory sync. Staging starts at
0600 and is private. A power cut can leave incomplete hidden staging files;
inspect and remove stale staging artifacts only after confirming no operation
is still writing them. If directory sync fails after the final filename was
created, the command reports that ambiguity rather than silently retrying.
Check the restore separately before any operator decides to use it.

`tests/backup_restore.py target/debug/classdesk-helpdesk` additionally needs
Python 3.12 and OpenSSL for an ephemeral **loopback-only** TLS proxy. It proves
an online snapshot contains ticket A and not later ticket B; restoration into a
fresh path preserves IDs, ownership, roles, migration history and mixed-script
text; an old session requires re-login; and a new restored ticket survives
another restart. It verifies an invalid source is not published, destination
collisions are refused, and a held-reader WAL test still includes a previously
committed ticket. It checks the source's final records and hashes the original
backup before/after restoration.

Only the app's matching schema version is supported; don't use these commands
as a cross-version downgrade or migration path. This is a same-machine
backup/restore proof, not an operational backup policy: off-machine recovery,
rotation/retention, takeover, access audits and production disaster recovery
remain unverified. Concurrent application startup during
a restore is not supported; restore into a separate file.

### On-demand encrypted recovery rehearsal (preview)

Use a matching help-desk preview binary, Python 3, an authenticated copy of
age (including age-keygen), and owner-only, separate staging directories. On
the recovery machine, generate a disposable identity and send **only** the
public recipient to the source. Never paste or send the identity file:

~~~sh
umask 077
age-keygen -o /private/receiver/rehearsal.key
age-keygen -y /private/receiver/rehearsal.key
~~~

On the source, with the live configured app still running:

~~~sh
python3 scripts/encrypted_backup.py target/debug/classdesk-helpdesk seal \
  /private/source/helpdesk.sqlite3 "$PUBLIC_RECIPIENT" \
  /private/sender/helpdesk.age
~~~

Transfer only the ciphertext and send the printed SHA-256 receipt through
an already trusted channel. An age recipient or a digest copied next to an
untrusted file is not proof of who created it. On the recovery machine,
restore into an unused path while the restored app is stopped:

~~~sh
python3 scripts/encrypted_backup.py target/debug/classdesk-helpdesk recover \
  /private/receiver/helpdesk.age /private/receiver/rehearsal.key \
  "$EXPECTED_SHA256" /private/receiver/recovered.sqlite3
~~~

Both paths containing sensitive staged data must be private, owned by the
operator, and on a filesystem that supports regular files and hard links.
The wrapper checks the expected digest while capturing a private ciphertext
copy, waits for age to authenticate that copy, and asks Cot to verify and
publish the database.
Existing destinations are refused. The plaintext snapshot exists briefly in
each side's private directory; use a protected volume where required. Process
termination or power loss can leave staging files; remove them only after
checking no operation is still writing. This example does not implement
durable key storage, retention, authenticated receipt delivery, or takeover.

Opt-in same-host regression, from this directory, with age and age-keygen on PATH:

~~~sh
python3 -u tests/backup_restore.py target/debug/classdesk-helpdesk --encrypted
~~~

It uses separate sender and receiver directories and processes with the
source application stopped before recovery. It is not an independent-host
or production test. For an off-host drill, keep the two machines and disks
separate and make the source unavailable before opening the recovery copy.

## Try an optional offline reply suggestion

Start the synthetic loopback demo with
`HELPDESK_DRAFT_PROVIDER=offline-template` in the server environment.
Sign in as the demo agent, open any ticket, choose Arabic or English and
a topic, then choose **Suggest an unsent reply**. The result is a generic
local template for review; it does not read or quote the ticket's subject,
body, owner, or category. It does not save a draft, send a reply, modify
the ticket, call a network service, or require an API key.

Omit the setting to keep the feature off. Unsupported provider settings
leave it off, and it is unavailable in configured mode. The shared
provider boundary accepts only a small topic enum and a language enum.
There is no hosted model adapter in this preview.
`tests/run.sh` includes the real loopback form and role checks.
