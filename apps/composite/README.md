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
