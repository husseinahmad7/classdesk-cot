# Verification

Local baseline: Rust 1.94.0, Cot 0.8.0, Python 3.12, Django 5.2.11 and SQLite.
All test databases and data are disposable.

| Check | Evidence |
| --- | --- |
| Schema CLI | Both fixture schemas applied to SQLite. Valid records accepted; duplicate pairs, orphan foreign keys, invalid Boolean and missing non-null fields rejected; workshop parent deletion set its link to NULL. Fifteen malformed or unsupported inputs refused without output SQL. |
| Cot startup | The real app created the quiz schema, accepted three distinct pairs and rejected both orphans and the duplicate. Rows and constraints survived restart. Deleting an attempt cascaded only to its answers. |
| Cot admin HTTP | Guests redirected to sign-in; a mixed-script student persisted after restart; deleting the class removed its student. |
| Django oracle | Real Django schema matched the serialized metadata for both fixture families. Verified source-side duplicate rejection and quiz foreign-key errors. |

Neither a live Django application migration nor production deployment was tested.

## App starter preview

- Ran the actual school HTTP flow with both the root binary and a fresh generated
  project's binary. The generated project built with the included lockfile.
- Guest dashboard requests redirected to login and guest API reads got 401.
  A real viewer session read only the aggregate overview; admin listing, edit,
  creation and deletion requests got 403.
- The operator created a class and two students using the admin, marked the
  second student active, restarted the application, and deleted the class.
  Dashboard and JSON counts agreed at every step and both students were removed.
- A second generation attempt refused to overwrite the generated directory.
- The existing schema CLI tests, quiz startup migration and admin smoke all pass.

Tests use loopback and disposable SQLite only. The seeded operator/viewer split
is not general RBAC, and public deployment, TLS and hardened authentication
are not part of this preview.

## Cot help-desk online backup and restore

The loopback-only synthetic test in `apps/helpdesk/tests/backup_restore.py`
passed with the bundled SQLite **3.54.1**. `database-report` used the app's Cot
connection settings and reported rollback journal `delete`, full synchronous
`2`, and foreign keys enabled. An explicit WAL fixture reported `wal` with
the same synchronous and foreign-key settings.

- Under active HTTPS loopback traffic, native backup captured Arabic ticket A
  after an agent advanced its status, and before ticket B was submitted.
- Restoring into a new file preserved roles, owners, IDs, text, status,
  category, and migration history. The source session cookie did not grant
  access: sign-in was required. Agent and requester permissions held after
  restore. Ticket C written on the restored instance survived restart.
- The original source retained its own A/B data; the immutable backup matched
  its original SHA-256 and contents. An independent held reader kept a
  committed ticket in WAL, and a native snapshot included that ticket.
- Existing names (including source and symlink), non-private destinations,
  corrupted files and foreign-key violations were rejected. Invalid output
  never acquired its final filename.

No live deployment, off-machine copy, retention policy, or crash/power-loss
experiment was performed.

## Optional Course Enrolment approval receipts

[Hosted check 48669030871](https://github.com/husseinahmad7/classdesk-cot/actions/runs/48669030871)
passed on source revision `bbdf851374b46f871059ad029881a51ebd8475f4`.
It exercises approval and enqueue in one SQLite transaction, a forced
temporary deferral, retry after a separate worker process starts, and
overlapping receipt attempts with only one local receipt. The app needs the
opt-in `approval-receipts` Cargo feature. This is one application-specific
local worker, not a general task scheduler or an external delivery guarantee.
