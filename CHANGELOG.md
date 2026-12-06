# Changelog

## First public preview

- Added a Rust CLI with read-only schema validation and forward SQLite DDL generation.
- Added independent quiz and workshop fixtures, deterministic Django metadata exports,
  and SQLite tests for supported constraints and refusal paths.
- Kept the runnable Cot admin example and wired its quiz migration through the same
  schema compiler. Added repeatable local and CI verification.
- Documented the normalized snapshot format and what cannot be translated.

## Full-app starter preview

- Scaffold a standalone, dependency-locked Cot school app without the schema importer.
- Add an authenticated ORM dashboard and JSON overview for the school records.
- Gate the stock admin to the designated local operator; ordinary signed-in viewers
  can read aggregate counts only.
- Exercise admin changes, viewer denial, aggregate updates and database persistence
  using the real HTTP app, including a project freshly emitted by the scaffolder.

## Help-desk app proof

- Added a second independent Cot app with owner-scoped requester views, a
  read/write agent queue, and validated state transitions.
- Verified an in-place Cot v1 → v2 migration adding nullable ticket category,
  restarted data retention, and two independent requester sessions.
