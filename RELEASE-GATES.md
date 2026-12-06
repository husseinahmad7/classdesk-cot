# Gates for promoting a ClassDesk starter

This checklist applies separately to Cot and Loom. A green check on one
does not count for the other. Run against the exact code revision you publish.

## 1. Complete app proof
- From a clean checkout and lockfile, build the tool, create an app in
  a new directory, configure a disposable database, start and sign in.
- Use accounts with different permissions. Check reads and permitted writes
  through the actual application, not just database queries or hidden buttons.
- Use the same permissions after restart. Confirm tests remove only the
  database and processes they created.
- Test the existing schema-import path separately. Native starter capabilities
  do not imply that an existing Django or Frappe app can be converted.

## 2. Upgrade proof
- Boot exact v1 in a fresh disposable database. Use two users and an agent to
  create records. Save their IDs, owners, roles, statuses and one bilingual
  text value in the test's temporary directory.
- Stop the old app, then use the documented migration route to add an
  optional field in v2. Reuse the same database. Do not regenerate fixtures
  or silently recreate the database during upgrade.
- Assert unchanged IDs, users, owners, roles, statuses and text. Old rows
  should have no value in the new field; newly created rows can set it.
  Compare with fresh v2 and repeat the v2 startup.
- Check permission boundaries through every advertised access surface.
  If an access surface is unsupported, disable it or otherwise ensure it
  is not exposed; document that limit instead of claiming app-wide isolation.

## 3. Production-readiness proof (not part of a local preview)
- No public default accounts, throwaway passwords, auto-signup or insecure
  debug settings. Provision operator credentials out-of-band. A production
  start should fail closed on missing required configuration.
- Test session and access boundaries under real HTTPS. Document which database
  role serves the app, which role migrates, and how to back up and restore a
  pre-upgrade copy. Fail safely if migration is rejected.
- A second deployable example must run without unpublished framework edits.
  Keep attribution, license and exact upstream patch and dependency pins visible.
- Confirm CI on the exact remote commit. Publishing an example branch is
  not deploying a backend. Verify documentation links on the live Pages
  site only after the documentation actually goes live.

## Evidence to capture
Record commit, upstream/runtime and DB version, locked build result, app
entry-point results, fresh/upgrade/restart results and untested cases.
Never include credentials, real school tickets or unredacted session details.
