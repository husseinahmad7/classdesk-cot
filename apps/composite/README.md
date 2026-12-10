# School and Help Desk in one Cot installation

This example installs the **same School and Help Desk modules** as the
standalone apps in a single Cot 0.8.0 Project. The School, School Admin,
and Help Desk are mounted at `/school/`, `/school/admin/`, and
`/helpdesk/` respectively. Cot generates the mounted links and redirects
through its native named-URL lookups. The app binds only to loopback.

There is one SQLite database and one Cot user store/session per browser.
The School operator can administer classes and students, the School viewer
can read their counts, and Help Desk requester/agent roles are checked
independently. The School admin does not register the shared user model
for editing. Use separate browser profiles if you want to test different
accounts simultaneously; signing in changes the session for this installation.

For a clean first visit to all three apps, see the
[combined preview quickstart](../../docs/combined-quickstart.md).

## Exercise both versions

From the repository root, with Rust 1.94.0 and Python available:

```sh
apps/composite/tests/run.sh
```

The runner first boots the current version directly on an empty disposable
database, creates and reads one record in each app with different roles, and
restarts without supplying the original bootstrap passwords. It then exercises
the independent upgrade path with a second disposable database. The
initial binary excludes only Help Desk's `category` feature. The second
binary uses normal Cot startup migrations to add a nullable Help Desk
column. The test drives real login, form, redirect and app reads over
HTTP, verifies permission boundaries, compares the sibling's exact stable
tables and migration records before any new writes, and confirms that
new writes in both apps persist across a second restart. It compares the
complete logical SQLite schema and the set of applied app migrations from the
clean and upgraded paths, ignoring physical creation order and timestamps.
This test needs no browser or external database. The full release gate also
covers the standalone examples, backup/restore, and optional Chromium test.

For manual use, build `apps/composite/Cargo.toml`, then run the
`classdesk-composite --port 8000` binary from a new, private scratch
directory with `HELPDESK_MODE=demo`. Use the same synthetic bootstrap
environment variables documented in the School and [Help Desk](../helpdesk)
instructions. Omit `HELPDESK_DB_FILE`; the composite refuses overrides
and uses a separate `classdesk-composite.sqlite3`.

This is a local integration proof, not a production configuration,
multi-tenant isolation scheme, zero-downtime upgrade, or app-specific
backup/rollback procedure. A snapshot of the shared SQLite database
includes **both** apps and restoring it can rewind writes in both.

### Upgrade only Course Enrolment

Run `apps/composite/tests/run-enrolment.sh` to build two local binaries rather
than altering an existing installation. Both register the same School and
Help Desk, with the same Help Desk category migration. Both register Course
Enrolment through `AppBuilder::register_with_views` using the same SQLite
database and account store. Only the second binary adds Enrolment's nullable
attendance preference field. Existing applications show **Not specified**
without guessing or losing their prior approval. New applications can
choose online or in person. The existing reviewer CSV columns do not change.

The test creates data with real signed-in forms, upgrades that same database
through normal startup, directly installs the new version on a separate
database, and then compares the logical schemas and migration records. It
checks sibling schema, rows, role boundaries and post-upgrade writes, plus
former approval attribution and the new preference after restart. The pinned
Cot 0.8.0 binaries are for loopback proof only. This does not establish online
migration, rollback, production security or tenant isolation.

### Recover the combined preview into a separate directory

From a clean checkout with Rust 1.94.0, Python 3.12, `age` and
`age-keygen` installed, run `apps/composite/tests/run-enrolment-recovery.sh`.
It generates temporary synthetic accounts and a receiver identity, seals
the running SQLite database with SQLite's online backup API and the existing
age wrapper, and restores into a different, empty private directory.
The standalone Help Desk snapshot CLI is unchanged: its configured mode
rejects demo accounts. This rehearsal instead uses the opt-in
`scripts/synthetic_snapshot.py` transport adapter, which accepts the
expected combined preview schema and synthetic fixture accounts only.
It is not a supported backup command for real installations. Only the
ciphertext is copied in the proof, not a live SQLite database. The expected
digest is handed to the receiver by the test runner separately; a real
operator should keep that authenticated outside the backup channel and
protect the age private identity separately from the ciphertext.

The restored operator can sign in with the recovered accounts without
passing any bootstrap passwords to the process. The proof checks complete
before/after state, earlier approval attribution and preference, unchanged
sibling rows and permissions, absent later source writes, no overwrite, and
new writes surviving another restart. It is **same-host** and uses two
private runtime directories with the same binaries from one clean
checkout. It is not proof of off-host availability, secret distribution,
an individual app rollback, or zero downtime. Treat a restored file as a
new installation candidate for all three apps, not a patch to the source.
