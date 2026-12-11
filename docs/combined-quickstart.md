# Try the three-app Cot preview locally

Run School, Help Desk and Course Enrolment in one browser, with one local
SQLite database. This is a synthetic, loopback-only Cot 0.8.0 preview, not
a public service or a Django drop-in replacement.

## 1. Start with an empty database

You need Bash, Git, rustup, Rust 1.94.0 and a native linker/build toolchain.
The first build downloads the locked Rust dependencies. No database server,
API token, default credentials or paid service is needed.

```sh
git clone --branch preview-cot-reproducible-receipts https://github.com/husseinahmad7/classdesk-cot.git
cd classdesk-cot
rustup toolchain install 1.94.0 --profile minimal
bash apps/composite/scripts/quickstart.sh start
```

Choose five distinct throwaway passwords when asked; they are not echoed.
Keep the app running in that terminal. The launcher prints the private
directory containing the demo SQLite file and the three browser addresses.
If port 8000 is occupied, pass another free local port after `start`.
Each `start` creates a new demo rather than opening an earlier database.

## 2. Try one workflow

Open [Course Enrolment](http://127.0.0.1:8000/enrol/) as **learner-a**. Choose
a fictional course and submit an application. Open the same address in a
different browser profile as **reviewer**. Approve it, then download the
reviewer CSV. The learner can reload and see **Approved** but cannot export.
The CSV covers the whole Course Enrolment desk within the 10,000-row limit;
it does not include School or Help Desk records.

- **School:** open [School Admin](http://127.0.0.1:8000/school/admin/) as
  **demo**. Add a fictional SchoolClass, then add a Student to it.
- **Help Desk:** open the [Help Desk](http://127.0.0.1:8000/helpdesk/) as
  **requester-a** and submit a fictional ticket. In a separate profile, sign
  in as **agent** to update its status.

The installation uses one session per browser profile. Different accounts
need different profiles (or sign out before switching). The names above are
fixed demo roles, not a general staff-account setup. There is no public signup.

## 3. Stop or reopen the same demo

Press **Ctrl+C** to stop. To resume, substitute the exact directory printed by
the launcher. The same passwords and records work without any new prompts:

```sh
bash apps/composite/scripts/quickstart.sh resume '/path/the-launcher-printed'
```

The optional port can follow the directory. When finished, stop the server
and delete only the exact temporary directory that the launcher printed.
Do not enter real student or customer data. The demo binds to 127.0.0.1,
uses local HTTP, and must not be proxied onto a shared network.

## What recovery means here

The [combined recovery rehearsal](../apps/composite/README.md#recover-the-combined-preview-into-a-separate-directory)
uses synthetic fixtures. It restores an encrypted SQLite snapshot into a
separate directory on the **same machine**, covering all three apps as one
database. It is not an operator backup command for real data, off-host
recovery, or selective rollback of one app. It is unnecessary for trying the
demo itself.

## Try the optional approval worker separately

The three-app launcher above does not run a receipt worker. The standalone
Course Enrolment app has an opt-in local receipt queue. See its
[operator steps](../apps/enrolment/README.md#optional-approval-receipt-worker-local-proof)
to approve a synthetic enrolment, defer the receipt on purpose, then retry.
It creates a local receipt, not an email or notification.

To run the same isolated check as CI, from this repository's root:

```sh
sh apps/enrolment/tests/run-receipts.sh
```
