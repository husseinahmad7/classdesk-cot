# Reproduce the release checks

Use a clean checkout on Ubuntu 24.04 Linux x86_64 with Python 3.12, Rustup,
OpenSSL and normal native build tools. The app and probe bind only to loopback.
Use the test commands as ordinary users; they use no external accounts,
deployment environments or credentials. Any passwords and TLS keys are
generated independently in disposable directories for each run.

```sh
rustup toolchain install 1.94.0 --profile minimal --component rustfmt
python3 -m venv .venv
. .venv/bin/activate
python3 -m pip install -r tests/requirements-release.txt \
  -r apps/helpdesk/tests/requirements-browser.txt
python3 -m playwright install --with-deps --only-shell chromium
tests/verify-release.sh --browser
```

This is the same entry point used by GitHub Actions for `main`, `preview-*`,
version tags and pull requests, and available for manual runs. The workflow pins
its checkout and Python setup actions to commit IDs and does not persist Git
credentials after checkout. Cargo uses both checked-in lockfiles, and the Python
test requirements pin the test packages and their Linux dependencies.
Playwright 1.62.0 selects Chrome Headless Shell 151.0.7922.34. Environments where
the Playwright CDN is unavailable can set `CHROMIUM=/absolute/path/to/chrome-headless-shell`
to an already installed **151.0.7922.34** browser. The browser check refuses a
different version instead of silently passing.

Expected output includes the commit, toolchain versions, the school app and
Django bridge checks, demo v1-to-v2 upgrade and fresh-v2 help desk checks, the
configured account and session checks, the live native snapshot/restore and held
WAL reader checks, and configured sign-in in Chromium over local HTTPS. It
prints actual app SQLite engine settings. No real database, real accounts or
hosted service is used. Test passwords and database files are not uploaded as
artifacts.

For a recovery-only rerun (no Django or Playwright required):

```sh
cd apps/helpdesk
cargo +1.94.0 build --locked
python3 -u tests/backup_restore.py target/debug/classdesk-helpdesk
```

For help-desk checks without Chromium, use `apps/helpdesk/tests/run.sh`. This
still restores through loopback HTTPS, but does not execute the configured
sign-in in a browser. CI always requests the browser.

## Release boundary

The gate proves application behavior and native same-machine recovery with
synthetic fixtures. It does not prove a real deployment, crash/power-loss
durability, rotated and encrypted off-machine backups, or recovery on a
different host. Before a production claim, rehearse restoring an encrypted
off-machine copy on an independent disposable host, measure actual data loss
and downtime, and document which operator owns retention, integrity checks and
the recovery decision.
