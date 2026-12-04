# Changelog

## First public preview

- Added a Rust CLI with read-only schema validation and forward SQLite DDL generation.
- Added independent quiz and workshop fixtures, deterministic Django metadata exports,
  and SQLite tests for supported constraints and refusal paths.
- Kept the runnable Cot admin example and wired its quiz migration through the same
  schema compiler. Added repeatable local and CI verification.
- Documented the normalized snapshot format and what cannot be translated.
