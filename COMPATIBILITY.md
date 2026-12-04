# Normalized schema JSON v1

The supplied fixtures are the reference documents. An input root contains
`version: 1` and `tables`. Each table contains `table`, `fields`, and
`unique_together`. Every field has a logical `name`, its concrete SQLite
`column`, a `type`, and explicit `nullable`, `primary_key`, and `unique`
booleans. Compound groups reference concrete column names, not Django attribute
names. A foreign key includes `references` with the referenced `table`,
`column: "id"`, `on_delete` and `db_constraint: true`.

| Accepted input | Emitted representation |
| --- | --- |
| Exactly one `id` auto primary key per table (`AutoField` or `BigAutoField`) | SQLite signed 64-bit autoincrement ID |
| `IntegerField`, `TextField`, `BooleanField` | SQLite STRICT `INTEGER` / `TEXT`; Boolean checks 0/1 |
| `ForeignKey` to another included table's `id` (self-references allowed) | Immediate enforced reference on connections with FKs enabled |
| `CASCADE` or nullable `SET_NULL` | SQLite-level delete action |
| Nullability, per-column uniqueness and compound `unique_together` | `NOT NULL` and `UNIQUE`; SQLite's NULL behavior |

Up to 1 MiB, 64 tables, 128 columns per table, and 128 compound groups per
table (each with 2–16 distinct columns). Table/column/field names use lowercase
ASCII, digits and underscores, start with a letter and must not start with
`sqlite_`. Duplicate names, unknown input keys, unsupported field/deletion
types and absent target tables are errors.

## Not an application migration

- No migration history, row transfer, arbitrary Django projects, PostgreSQL,
  UUIDs, decimals, custom defaults, advanced constraints/indexes, signals,
  auth/permissions, media, or admin compatibility.
- Django's `on_delete` behavior normally runs through the ORM. The two
  supported actions are implemented in SQLite in the target. They are not
  a match for arbitrary Django raw SQL, deferred transactions, or signals.
- SQLite uses its own integer ranges, collations, affinity and NULL comparison
  semantics. No cross-database behavior is promised.
- `check` recognizes the declared snapshot only. It cannot detect expectations
  missing from the snapshot. `emit-sql` writes forward create statements
  for a fresh database; it does not inspect, apply, upgrade or back up a DB.
- The bundled Cot demo performs its own migration with the checked-in quiz
  snapshot. It does not dynamically import a snapshot at runtime. Treat the
  shipped migration and its fixture as immutable after use.
