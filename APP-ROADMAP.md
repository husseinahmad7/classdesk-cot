# ClassDesk application frameworks

## Goal
Build and deploy new end-to-end apps without a Python runtime. Cot is the
code-first, Django-inspired lane; Loom is the metadata-first, Frappe-inspired
lane. The existing schema importers remain optional tools, not the framework.
This is not a promise of Python plugin compatibility or ERPNext replacement.

## Milestone 1: prove the complete development loop
- Cot: create a new project from a maintained starter. Use typed models,
  migrations, sign-in, a role-protected user workflow, and admin. Test the
  actual application routes and verify saved records survive a restart.
- Loom: install a metadata-defined app. Use the generated Desk and REST
  resources, named roles with least privilege, and a server-enforced business
  rule. Test a non-admin's normal workflow against real PostgreSQL.
- Both: use fictional records. Document exact runtime pins and quickstarts,
  fresh install and repeated startup, and what was and was not tested.
  No seeded credentials outside explicit disposable demos.
- Do not call a framework ready for general use on the strength of one app.
  Build a second app without modifying the starter or the underlying framework;
  capture every step that still requires editing framework internals.

## Milestone 2: remove friction revealed by the second app
Prefer upstream facilities; add ClassDesk code only for observed gaps.
- Cot: reusable project creation, configuration, form/API validation, reusable
  access policies, upgrade tests and a practical deployment example.
- Loom: repeatable app install and version upgrades, workflow and permission
  recipes, reusable Desk views, and a supported backup/restore example.
- Both: add documented production configuration, test isolation, CI and a
  minimal deployment guide. Expand to jobs, file storage and localization once
  the apps need them. Verify tenant separation before claiming multi-tenancy.

## Release rule
A named release must state known limits. A Pages site is documentation, not a
live backend. Every advertised feature needs a reproducible check in the
locked environment. Keep real school data out of examples and public artifacts.

## Second-app acceptance example: small help desk
Use the same fictional brief on each lane after its first runnable starter is
verified. A requester creates a ticket with a title and description and can
see their tickets. An agent triages tickets and records resolution. An
unsupported transition is rejected server-side; changing an owner or status
cannot extend access. Test the requester and agent journeys in independent
sessions, test restart and an upgrade that adds one optional field, and preserve
existing records. Compare new app code and setup steps, not synthetic speed.
