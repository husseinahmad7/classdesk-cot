# Course Enrolment on Cot

A separate, code-first Cot 0.8.0 example. It has no dependency on the
ClassDesk core crate or either existing app. A learner applies to a
fictional course and sees only their own applications. A separate
reviewer account can see the queue and approve a pending application,
but cannot submit as a learner.

## Run the proof

From the repository root with Rust 1.94.0 (including rustfmt), Python 3 and
any native build tools required by Cot:

```sh
apps/enrolment/tests/run.sh
```

The proof creates a disposable SQLite database, uses generated passwords,
drives the actual mounted HTML forms in independent cookie sessions,
and restarts without the bootstrap values. It covers validation,
cross-session form tokens, escaped bilingual input, role-scoped reads,
concurrent approval attempts, stored reviewer attribution, and the reviewer
CSV download, including Arabic, embedded quotes, and the row cap.
It removes the disposable files afterward; no outside service is needed.

## Try the standalone app

Build with `cargo +1.94.0 build --locked --manifest-path apps/enrolment/Cargo.toml`
then run its `classdesk-enrolment` binary from an empty private directory.
Set `ENROLMENT_LEARNER_A_PASSWORD`, `ENROLMENT_LEARNER_B_PASSWORD` and
`ENROLMENT_REVIEWER_PASSWORD` privately to unique throwaway values of at
least 12 bytes to create the fictional accounts on first start. Open
http://127.0.0.1:8000/enrol/ and sign in as `learner-a`, `learner-b` or
`reviewer`. No account has a default password. A pre-existing account
with the same name is not granted a role. Use separate browser profiles
for separate sessions. The preview server intentionally binds only to
loopback and its HTTP session cookie is not suitable for production.

## How it attaches

The host's [registration](src/main.rs) uses Cot's public
`Project::register_apps` / `AppBuilder::register_with_views` extension points.
The enrolment package owns its router, named links, migration, templates
and membership records. Its table names and form token are namespaced.
The host supplies Cot's database auth plus session/auth middleware:

```rust
apps.register(DatabaseUserApp::new()); // only once per host
apps.register_with_views(Enrolment::unseeded(), "/enrol/");
```

`unseeded()` does not provision users or grant roles. The local
host uses `preview()` with its own disposable database. A real integration
would need supported account/role provisioning tied to immutable
identities and a proper HTTPS host before use.

## Boundary

This standalone SQLite preview adds one irreversible-in-the-UI decision:
pending → approved. The second migration adds a nullable reviewer username
without altering the initial migration. The decision and attribution are
stored atomically, and repeat submissions do not replace the first reviewer.
Learners see their own status, not reviewer identities. Attribution records
the username at approval time; it is not a tamper-evident audit trail.
There is no rejection, reversal, multi-tenancy, or production recovery workflow.
Do not treat this preview as a production application.


## Reviewer CSV

The reviewer queue has a **Download applications (CSV)** button. Its
signed-in, CSRF-protected POST returns exactly the records for this single
Course Enrolment desk, pending and approved, in ascending application ID
order. Learners and signed-out visitors cannot download it. Exports include
application ID, applicant username, course, note, status and the recorded
reviewer, but no passwords, sessions or records from other apps. The file
includes personal data if the preview is populated with real details; keep
it private and do not use real data in the loopback preview.

The file is UTF-8 with BOM, comma-delimited with CRLF row endings. Text
fields are quoted and embedded quotes doubled. Formula-like prefixes
(ASCII/full-width = + - @ after whitespace/common invisible marks, or an
initial tab/CR/LF) get a leading ASCII apostrophe in the **export only**.
This means such CSV values deliberately differ from the database by one
character. The safeguard is not a guarantee across spreadsheet applications
or resaves: import text columns as text and do not enable formula evaluation
for untrusted files. The 10,000-row cap refuses the entire export rather
than returning partial data. There are no filters or per-tenant exports.

## Optional approval receipt worker (local proof)

Build the standalone preview with `--features approval-receipts`. In a new
private preview directory, start that binary with the normal synthetic
accounts. Submit and approve one application; the approval and its queued
receipt commit together in the same SQLite transaction. Read the application
ID from the reviewer's CSV. From the **same** private directory, with the
same feature-enabled binary, try:

```sh
# Set APP_ID to the numeric application_id from the CSV.
"$BIN" receipts-once "$APP_ID" --simulate-transient
"$BIN" receipts-once "$APP_ID"
"$BIN" receipts-once "$APP_ID"
```

Here `BIN` is the absolute path to `classdesk-enrolment`. The first command
records a failed attempt and leaves the job pending; the second records a
local receipt; the third reports no pending receipt. The worker does not use
login passwords or start a server. It only opens an existing standalone
preview database. It is a separate process, so the pending job remains after
worker and app restart. One unique row per application and an atomic pending
check prevent another local receipt on replay. Old approvals are not queued
retroactively.

From the repository root run `sh apps/enrolment/tests/run-receipts.sh` to
verify the role boundary, persisted retry, and concurrent duplicate delivery.
This is an app-owned opt-in extension using Cot's normal migration and
database APIs, not a built-in Cot scheduler, an automatic retry daemon, a
provider idempotency guarantee, or a notification system. Only synthetic
data and a disposable SQLite file are supported; no external work is sent.

## Rehearse restoring and resuming receipts

The same `run-receipts.sh` command also runs a separate, synthetic
SQLite test. It takes an online backup of the standalone database
while the app is running and restores that snapshot into a new private
directory. The restored web app starts without a worker. It confirms
that an already-issued receipt remains recorded, that a deferred job
can be delivered exactly once even after restart and retry, that a
pending application has no receipt, and that an application approved
only after the snapshot remains absent from the restoration. It also
checks that the source applications and jobs are unchanged by the
restore and resume.

This is a same-host test, not a backup command for real data. The
test does not exercise backup encryption, off-host storage, restoring
the combined preview, or replaying effects in an external system.
