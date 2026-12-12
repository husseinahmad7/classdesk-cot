# ClassDesk application starter

A standalone Cot app. It includes local SQLite, database auth, a generated
admin, typed class/student models, migrations, a dashboard and a JSON endpoint.

```sh
cargo build --locked
read -rs -p "Choose a throwaway demo password: " CLASSDESK_BOOTSTRAP_PASSWORD; echo
export CLASSDESK_BOOTSTRAP_PASSWORD
cargo run --locked -- --listen 127.0.0.1:8000
```

Sign in at <http://127.0.0.1:8000/> as `demo`, then use **Manage records** to add
a class and one or more students. Return to the dashboard to see the counts.
Use fictional data only. After stopping the server, clear the shell variable
with `unset CLASSDESK_BOOTSTRAP_PASSWORD`.

- Edit models and choose which are exposed in admin in `src/lib.rs`.
- Add routes and handlers in `src/views.rs`; customize HTML in
  `templates/dashboard.html`.
- Install the matching migration CLI with
  `cargo install cot-cli --version 0.8.0 --locked`, then run
  `cot migration make`. Review and commit new files; do not rewrite a migration
  that was already applied. Do not rename the `classdesk` migration app ID of
  an existing database.
- Run `python3 tests/app_flow.py target/debug/classdesk-starter` to check the starter's
  login, admin writes, live overview, restart persistence and cascade behavior.

A starter is a copy of the source, not a dependency on the CLI or origin project.
Its executable is named `classdesk-starter` so a shared Cargo target directory
does not replace the origin example executable.
The school models are examples, not a full school management product. The demo
has a fixed operator and optional read-only viewer, local HTTP, and no hardened session/CSRF, deployment,
backup, or production security story; do not expose it to other machines.

To test a separate read-only account, set a different throwaway
`CLASSDESK_VIEWER_BOOTSTRAP_PASSWORD` before first startup. The `viewer` login
can read aggregate counts and is denied access to admin. Because the upstream
login always redirects to admin, viewers land on a denial page after signing
in; go back to the dashboard with the same session.
