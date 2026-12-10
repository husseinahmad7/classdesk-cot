# Course Enrolment on Cot

A separate, code-first Cot 0.8.0 example. It has no dependency on the
ClassDesk core crate or either existing app. A learner applies to a
fictional course and sees only their own applications. A separate
reviewer account can see the queue, but cannot submit as a learner.

## Run the proof

From the repository root with Rust 1.94.0 (including rustfmt), Python 3 and
any native build tools required by Cot:

```sh
apps/enrolment/tests/run.sh
```

The proof creates a disposable SQLite database, uses generated passwords,
drives the actual mounted HTML forms in independent cookie sessions,
and restarts without the bootstrap values. It covers validation,
cross-session form tokens, escaped bilingual input and role-scoped reads.
It removes the disposable files afterward; no outside service is needed.

## Try the standalone app

Build with `cargo +1.94.0 build --locked --manifest-path apps/enrolment/Cargo.toml`
then run its `classdesk-enrolment` binary from an empty private directory.
Set `ENROLMENT_LEARNER_A_PASSWORD`, `ENROLMENT_LEARNER_B_PASSWORD` and
`ENROLMENT_REVIEWER_PASSWORD` privately to unique throwaway values of at
least 12 bytes to create the fictional accounts on first start. Open
http://127.0.0.1:8000/enrol/ and sign in as `learner-a`, `learner-b` or
`reviewer`. No account has a default password. A pre-existing account
with the same name is not granted a role. Use separate browser profiles
for separate sessions. The preview server intentionally binds only to
loopback and its HTTP session cookie is not suitable for production.

## How it attaches

The host's [registration](src/main.rs) uses Cot's public
`Project::register_apps` / `AppBuilder::register_with_views` extension points.
The enrolment package owns its router, named links, migration, templates
and membership records. Its table names and form token are namespaced.
The host supplies Cot's database auth plus session/auth middleware:

```rust
apps.register(DatabaseUserApp::new()); // only once per host
apps.register_with_views(Enrolment::unseeded(), "/enrol/");
```

`unseeded()` does not provision users or grant roles. The local
host uses `preview()` with its own disposable database. A real integration
would need supported account/role provisioning tied to immutable
identities and a proper HTTPS host before use.

## Boundary

This is an independently authored registration and submission/review read
flow. It does not yet include approval transitions, export, multi-tenant
hosting, or an upgrade/recovery proof for this specific app. Do not treat
this preview as a production application.
