"""The optional app-local receipt worker has its own real process boundaries."""
import contextlib
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import sys
import tempfile

from proof import APPROVE, BASE, Client, USERS, serve

DB_NAME = "classdesk-enrolment.sqlite3"
JOB_TABLE = "classdesk_enrolment__approval_receipt_job"
APP_TABLE = "classdesk_enrolment__course_enrolment_application"


def read(directory, sql):
    with contextlib.closing(sqlite3.connect(Path(directory, DB_NAME))) as conn:
        return conn.execute(sql).fetchall()


def worker(binary, directory, *args, ok=True):
    result = subprocess.run(
        [binary, "receipts-once", *args], cwd=directory, text=True,
        env={key: val for key, val in os.environ.items() if key not in USERS.values()},
        capture_output=True, timeout=15,
    )
    assert (result.returncode == 0) is ok, (result.stdout, result.stderr)
    return result.stdout.strip()


def verify(binary):
    def jobs(directory):
        return read(directory, f"SELECT application_id, attempts, receipt FROM {JOB_TABLE} ORDER BY 1")

    with tempfile.TemporaryDirectory(prefix="cot-receipts-proof-") as directory:
        worker(binary, directory, "1", ok=False)
        assert not Path(directory, DB_NAME).exists()
        with serve(binary, directory, True) as host:
            learner = Client(host).sign_in("learner-a")
            reviewer = Client(host).sign_in("reviewer")
            for note in ["طلب تجريبي · receipt fixture", "Second synthetic application"]:
                learner.request(BASE, {"course": "rtl", "note": note, "csrf": learner.csrf(BASE)})
            queue, _ = reviewer.request(BASE)
            first, second = sorted(re.findall(r'name="application_id" value="([0-9]+)"', queue), key=int)
            assert jobs(directory) == []
            learner.request(APPROVE, {"application_id": first, "csrf": learner.csrf(BASE)}, status=403)
            assert jobs(directory) == []
            reviewer.request(APPROVE, {"application_id": first, "csrf": reviewer.csrf(BASE)})
            reviewer.request(APPROVE, {"application_id": first, "csrf": reviewer.csrf(BASE)}, status=409)
            assert jobs(directory) == [(int(first), 0, None)]
            assert worker(binary, directory, second) == "No pending receipt for this application"
            assert worker(binary, directory, first, "--simulate-transient") == (
                "Transient failure simulated; receipt remains pending"
            )
            assert jobs(directory) == [(int(first), 1, None)]
            assert "Approved" in learner.request(BASE)[0]
        with serve(binary, directory, False) as host:
            with ThreadPoolExecutor(max_workers=2) as pool:
                outputs = list(pool.map(lambda _: worker(binary, directory, first), range(2)))
            assert sorted(outputs) == [
                "Local approval receipt recorded", "No pending receipt for this application",
            ]
            assert worker(binary, directory, first) == "No pending receipt for this application"
            assert jobs(directory) == [(int(first), 2, "approval-recorded")]
            assert read(directory, f"SELECT approved_by FROM {APP_TABLE} ORDER BY id") == [
                ("reviewer",), (None,),
            ]
            assert "Approved" in Client(host).sign_in("learner-a").request(BASE)[0]
    print("PASS optional receipts: post-approval job, persisted deferral, restart, one local effect across duplicate delivery")



def recover_and_resume(binary):
    """Use a live SQLite backup, then resume only the restored standalone worker."""
    def state(directory):
        return (
            read(directory, f"SELECT id, note, approved_by FROM {APP_TABLE} ORDER BY id"),
            read(directory, f"SELECT application_id, attempts, receipt FROM {JOB_TABLE} ORDER BY 1"),
        )

    def clone_db(source, target):
        assert not target.exists()
        with contextlib.closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)) as src:
            with contextlib.closing(sqlite3.connect(target)) as dst:
                src.backup(dst)
                assert dst.execute("PRAGMA integrity_check").fetchall() == [("ok",)]
                assert dst.execute("PRAGMA foreign_key_check").fetchall() == []

    def submit(learner, reviewer, note):
        learner.request(BASE, {"course": "rtl", "note": note, "csrf": learner.csrf(BASE)})
        return next(row[0] for row in reviewer.export()[1:] if row[3] == note)

    def approve(reviewer, app_id):
        reviewer.request(APPROVE, {"application_id": app_id, "csrf": reviewer.csrf(BASE)})

    def deliveries(job_rows):
        return {app_id: int(receipt == "approval-recorded") for app_id, _, receipt in job_rows}

    done = "Local approval receipt recorded"
    idle = "No pending receipt for this application"
    a_note = "A · إيصال مكتمل"
    b_note = "B · إيصال مؤجل"
    c_note = "C · طلب قيد الانتظار"
    d_note = "D · طلب بعد النسخة"

    with tempfile.TemporaryDirectory(prefix="cot-receipts-restore-") as work:
        source, target = Path(work, "source"), Path(work, "restored")
        source.mkdir(mode=0o700)
        target.mkdir(mode=0o700)
        snapshot = Path(work, "snapshot.sqlite3")
        with serve(binary, source, True) as host:
            learner = Client(host).sign_in("learner-a")
            reviewer = Client(host).sign_in("reviewer")
            a, b, c = [submit(learner, reviewer, note) for note in (a_note, b_note, c_note)]
            approve(reviewer, a)
            approve(reviewer, b)
            assert worker(binary, source, a) == done
            assert worker(binary, source, b, "--simulate-transient") == (
                "Transient failure simulated; receipt remains pending"
            )
            before = (
                [(int(a), a_note, "reviewer"), (int(b), b_note, "reviewer"), (int(c), c_note, None)],
                [(int(a), 1, "approval-recorded"), (int(b), 1, None)],
            )
            assert state(source) == before
            clone_db(source / DB_NAME, snapshot)
            d = submit(learner, reviewer, d_note)
            approve(reviewer, d)
        original = (before[0] + [(int(d), d_note, "reviewer")], before[1] + [(int(d), 0, None)])
        assert state(source) == original

        snapshot_bytes = snapshot.read_bytes()
        clone_db(snapshot, target / DB_NAME)
        # Web service start and sign-in do not start a worker or consume the deferred job.
        with serve(binary, target, False) as host:
            restored = Client(host).sign_in("reviewer")
            assert [(row[3], row[4]) for row in restored.export()[1:]] == [
                (a_note, "Approved"), (b_note, "Approved"), (c_note, "Pending"),
            ]
            assert state(target) == before
            assert worker(binary, target, a) == idle
            assert worker(binary, target, c) == idle
            assert worker(binary, target, d) == idle
            assert state(target) == before
            assert worker(binary, target, b) == done
        with serve(binary, target, False) as host:
            assert worker(binary, target, b) == idle
            assert worker(binary, target, b) == idle
            assert d_note not in Client(host).sign_in("reviewer").request(BASE)[0]
            apps, jobs = state(target)
            assert apps == before[0]
            assert jobs == [(int(a), 1, "approval-recorded"), (int(b), 2, "approval-recorded")]
            assert [deliveries(jobs).get(int(app_id), 0) for app_id in (a, b, c)] == [1, 1, 0]
            assert all(app_id != int(d) for app_id, *_ in apps + jobs)
        assert state(source) == original
        assert snapshot.read_bytes() == snapshot_bytes
    print("PASS standalone recovery: saved receipt preserved; deferred receipt resumed once; pending and post-snapshot records excluded from delivery; source unchanged")


if __name__ == "__main__":
    executable = str(Path(sys.argv[1]).resolve())
    verify(executable)
    recover_and_resume(executable)
