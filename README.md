# ClassDesk Cot

A Rust prototype for moving a **small, explicit subset of Django schema metadata**
to SQLite. The public CLI checks normalized JSON and emits SQL without opening a
database. A companion Cot demo applies a fixture through a real Rust migration
and provides a Django-style admin for two independent school models.

[Project walkthrough](https://husseinahmad7.github.io/classdesk-cot/) ·
[Frappe-style sister project](https://husseinahmad7.github.io/classdesk-loom/) ·
[Schema contract](COMPATIBILITY.md) · [Verification](VERIFIED.md)

## Try the three-app preview

[Local quickstart: School, Help Desk and Course Enrolment](docs/combined-quickstart.md).
Start with an empty demo database and follow one applicant-to-reviewer workflow.

## Run the schema compiler

Requires Rust 1.94.0+ and SQLite 3.37+ to apply the emitted SQL.

```sh
cargo build --locked
./target/debug/classdesk-schema check schema/quiz-django.json
./target/debug/classdesk-schema emit-sql schema/quiz-django.json > quiz.sql
sqlite3 quiz-example.sqlite3 < quiz.sql  # use a new, disposable database
```

If the `sqlite3` command is unavailable, Python's standard library can apply
the SQL to a disposable in-memory database instead. The SQLite bundled with
Python must be 3.37 or later:

```sh
python3 - <<'PYSQL'
from pathlib import Path
import sqlite3

assert sqlite3.sqlite_version_info >= (3, 37)
with sqlite3.connect(":memory:") as db:
    db.executescript(Path("quiz.sql").read_text(encoding="utf-8"))
    tables = db.execute(
        "SELECT name FROM sqlite_schema WHERE type='table' "
        "AND name GLOB 'quiz_*' ORDER BY name"
    ).fetchall()
    assert [name for (name,) in tables] == [
        "quiz_answer", "quiz_attempt", "quiz_question",
    ]
PYSQL
```

Cot's schema command has no database side effects: `check` reads the input,
and `emit-sql` writes statements to stdout. Applying them is a separate step.
For rule-by-rule behavior, see [the schema contract](COMPATIBILITY.md).

The input is a **normalized schema snapshot**, not a Django migration file.
Two fictional examples are included:

- **Quiz:** Attempt, Question, and Answer; one answer per attempt/question
  pair. The pair `(1,1)` can coexist with `(1,2)` and `(2,1)`, not another
  `(1,1)`.
- **Workshop:** Workshop and SeatHold; a unique title, integer capacity,
  nullable Boolean, a compound unique group, and a nullable relation that
  becomes null when its workshop is deleted.

Unsupported input fails without emitting SQL. For any SQLite connection used
for writes, enable `PRAGMA foreign_keys = ON` outside a transaction; the flag
is not stored permanently in the database file.

## Run the Cot admin demo

On Bash:

```sh
read -rs -p "Choose a throwaway demo password: " CLASSDESK_BOOTSTRAP_PASSWORD; echo
export CLASSDESK_BOOTSTRAP_PASSWORD
./target/debug/classdesk --listen 127.0.0.1:8000
```

Open <http://127.0.0.1:8000/admin/> as `demo`. Create a SchoolClass and then a
Student using that class's ID. Cot creates `classdesk.sqlite3` in your current
directory, applies the quiz-table migration on startup, and leaves those quiz
tables outside the admin. The bootstrap password creates the user only if it
does not exist. Use fictitious data, keep the demo on loopback and unset the
password variable afterward.

## Verify locally

```sh
cargo fmt --check
cargo build --locked
python3 tests/schema_cli.py target/debug/classdesk-schema
python3 tests/quiz_migration.py target/debug/classdesk
python3 tests/smoke.py target/debug/classdesk
```

For actual Django source checks, install Django 5.2.11 in a disposable venv:

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install Django==5.2.11
python tests/django_oracle.py
python tools/export_django_fixture.py --fixture quiz | diff -u schema/quiz-django.json -
python tools/export_django_fixture.py --fixture workshop | diff -u schema/workshop-django.json -
```

The extractor loads the two fictional fixture definitions in its own file. It
does not import your Django application or inspect its database.

Compare both tools in the [ClassDesk bridge guide](BRIDGES.md).

## Scaffold a complete local Cot app

```sh
cargo build --locked
./target/debug/classdesk-new ./my-school-app
cd ./my-school-app
cargo build --locked
```

The generated folder is standalone and carries its locked dependencies,
configuration, initial migration, typed ORM models, database login, stock Cot
admin, HTML dashboard, read-only JSON, and HTTP smoke test. It omits the schema
bridge and the quiz migration. The generator refuses to overwrite a directory.
Follow the generated README to start on loopback. The release check customizes
the dashboard in the generated folder and exercises the separately built
`classdesk-starter` executable, including login and persistence after restart.

Try it: sign in as the local operator, create one class and two students, change
a student's active flag, then check the dashboard and `/api/overview/`. The numbers
come from the same database. A separately bootstrapped viewer may read only
the counts, not open or change admin records. This is a reusable app starter
built on Cot, not a new ORM/auth implementation or a Django-compatible runtime.

## A second complete app: help desk

[Run the local Cot help-desk app](apps/helpdesk/README.md). Two requesters can
submit and read their own tickets, an agent can transition allowed states, and
the SQLite upgrade adds an optional category without replacing v1 rows.
Run `apps/helpdesk/tests/run.sh` to verify both an in-place v1 → v2 upgrade and a
fresh v2 install.

## Reproduce the no-secret release gate

See [release checks](docs/verify-release.md) for the pinned toolchain, browser,
and the same single command used in CI. The entry point verifies the school
starter, schema bridge, help-desk upgrade and native snapshot/restore without
contacting or deploying a real service.

### Two apps in one installation

The [composite preview](apps/composite/) installs School and Help Desk in one
Cot project and tests upgrading Help Desk without changing the School records.
Run `apps/composite/tests/run.sh` from the repository root for the focused
candidate check. It first starts the current version directly on an empty
SQLite database, then independently upgrades a v1 installation. Both paths
exercise login, scoped forms, and restart with no external services; the
resulting schemas and applied migration sets must agree. The walkthrough
and limitations are in the [composite guide](apps/composite/README.md).

### Add an independent app

The [Course Enrolment starter](apps/enrolment/) shows a separate Rust
package mounted through Cot's public app interface. Run
`apps/enrolment/tests/run.sh` for the local signed-in submission and
role-scoped review proof.
