# ClassDesk: two narrow Python-to-Rust bridges

These are different tools for fictional, curated inputs. Neither runs an
existing Django or Frappe application, migrates production data, or certifies
that an application or its access controls work identically.

| | [Cot schema CLI](https://husseinahmad7.github.io/classdesk-cot/) | [Loom DocType bridge](https://husseinahmad7.github.io/classdesk-loom/) |
| --- | --- | --- |
| Input | Normalized Django-shaped schema JSON, not arbitrary Django models or migration files | Curated Frappe-style DocType JSON, not an arbitrary Frappe export |
| Output | SQL for creating tables in fresh SQLite 3.37+; not an upgrade script | One Loom schema JSON; no documents, accounts, or role assignments |
| Preserves | Integer auto IDs, integer/text/Boolean fields, nullability, simple and compound uniqueness, and declared foreign keys with CASCADE or nullable SET_NULL | Plain text fields, bilingual labels, ordering, title/search references and list visibility; explicit demo-only ID/role mappings |
| Stops rather than weakening | Unsupported field types or defaults, undeclared reference targets, PROTECT, invalid SET_NULL and unknown keys | Required, Select, Links, child tables, custom naming, owner-scoped or unrecognized grants, and unknown keys |
| Writing boundary | `check` and `emit-sql` never open a database. When applying the SQL, enable foreign keys on each SQLite writing connection. | `check` reports JSON and never writes. `convert` requires explicit acceptance of the demo mappings and refuses to overwrite a destination. |

## Local rerun

Both locked Rust builds succeeded offline from populated dependency caches
with Rust 1.94.0. The quickstarts used disposable directories and fictional
fixtures. No external services or real application databases were used.

- **Cot:** The exact `check` and `emit-sql` commands ran for the quiz fixture.
  Python's bundled SQLite 3.53.1 applied the SQL in memory and verified the
  three resulting tables; the standalone `sqlite3` command was unavailable.
  The schema suite applied both quiz and workshop fixtures and refused 15
  malformed or unsupported inputs. Fresh and restarted Cot passed migration
  and admin smoke tests: duplicate and orphan quiz answers were rejected,
  mixed-script student data persisted, and class deletion cascaded.
- **Loom:** The full quickstart ran under `bash -eu`. Registration and the
  admin-only notes fixture passed; the refusal fixture returned exit 2 with
  five diagnostics. A repeat conversion left its output unchanged. All
  14 CLI tests passed. The Loom/PostgreSQL runtime was not rerun in this
  offline check.
- No live application, arbitrary schema, route rewrite, or production upgrade
  was tested; the Django source oracle was not rerun here.

## Included documentation patches

Apply each patch from the root of the named repository. Both passed
`git apply --check` against the unmodified local source.

- `cot-readme.patch`: adds a checked in-memory SQLite fallback for systems
  with Python but no standalone SQLite command.
- `loom-readme.patch`: explicitly verifies the expected failure, so the
  quickstart works under Bash error checking, and uses a new output directory
  on each run.
