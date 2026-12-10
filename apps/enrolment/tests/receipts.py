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


if __name__ == "__main__":
    verify(str(Path(sys.argv[1]).resolve()))
