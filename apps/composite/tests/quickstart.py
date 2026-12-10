"""Exercise the documented operator launcher from a clean CI checkout."""
import contextlib
import os
from pathlib import Path
import socket
import subprocess
import tempfile
import time
from urllib.error import URLError

import upgrade as cot


LAUNCHER = Path(__file__).resolve().parents[1] / "scripts/quickstart.sh"
ROLES = {
    cot.OPERATOR: "CLASSDESK_BOOTSTRAP_PASSWORD",
    cot.REQUESTER: "HELPDESK_REQUESTER_A_PASSWORD",
    cot.AGENT: "HELPDESK_AGENT_PASSWORD",
    "learner-a": "ENROLMENT_LEARNER_A_PASSWORD",
    "reviewer": "ENROLMENT_REVIEWER_PASSWORD",
}
for name in ROLES:
    cot.PASSWORDS.setdefault(name, f"not-a-default-{name}-password-{os.urandom(8).hex()}")

ENROL = "/enrol/"


def enrolment(base, name, expected=200, password=None):
    c = cot.Client(base)
    page, _ = c.form(ENROL + "login/", ENROL + "login/", {
        "username": name, "password": password or cot.PASSWORDS[name],
    }, expected)
    if expected == 200:
        assert f"Signed in as {name}" in page
    return c


@contextlib.contextmanager
def launch(mode, temp, directory=None):
    args = ["bash", str(LAUNCHER), mode]
    if directory is not None:
        args.append(str(directory))
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    args.append(str(port))
    base = f"http://127.0.0.1:{port}"
    env = {**os.environ, "TMPDIR": str(temp), "HELPDESK_DB_FILE": "/must-not-use.sqlite3"}
    env.update({key: "must-not-inherit-password" for key in ROLES.values()})
    with tempfile.TemporaryFile(mode="w+t", encoding="utf-8") as log:
        proc = subprocess.Popen(args, cwd=LAUNCHER.parents[3], env=env, stdin=subprocess.PIPE,
                                stdout=log, stderr=log, text=True)
        try:
            with proc.stdin:
                if mode == "start":
                    proc.stdin.write("".join(cot.PASSWORDS[name] + "\n" for name in ROLES))
            for _ in range(750):
                if proc.poll() is not None:
                    log.seek(0)
                    raise RuntimeError(log.read())
                try:
                    cot.Client(base).request(ENROL + "login/")
                    break
                except (URLError, TimeoutError):
                    time.sleep(0.2)
            else:
                log.seek(0)
                raise RuntimeError(log.read())
            if mode == "start":
                dirs = list(temp.glob("classdesk-cot-preview.*"))
                assert len(dirs) == 1
                directory = dirs[0]
            assert (directory / cot.WORKING_DB).is_file()
            assert directory.stat().st_mode & 0o077 == 0
            yield base, directory
        finally:
            if proc.poll() is None:
                proc.terminate()
                proc.wait(timeout=10)
            log.seek(0)
            output = log.read()
            assert all(cot.PASSWORDS[name] not in output for name in ROLES)


def main():
    with tempfile.TemporaryDirectory(prefix="cot-launcher-test-") as raw:
        temp = Path(raw)
        invalid = subprocess.run(["bash", str(LAUNCHER), "resume", str(temp)],
                                 text=True, capture_output=True)
        assert invalid.returncode == 2 and "refusing to create one" in invalid.stderr
        with launch("start", temp) as (base, directory):
            assert cot.Client(base).login_school(cot.OPERATOR).request(cot.ADMIN)[1] == cot.ADMIN
            requester = cot.Client(base).login_helpdesk(cot.REQUESTER)
            ticket = requester.ticket("Sample quickstart request", "Fictional")
            agent = cot.Client(base).login_helpdesk(cot.AGENT)
            assert "Sample quickstart request" in agent.request(ticket)[0]
            enrolment(base, "learner-a", 401, "must-not-inherit-password")
            learner = enrolment(base, "learner-a")
            learner.form(ENROL, ENROL, {"course": "rtl", "note": "طلب تجريبي"})
            learner.request(ENROL + "export/", {"csrf": ""}, expected=403)
            reviewer = enrolment(base, "reviewer")
            assert "Approved by <bdi>reviewer</bdi>" in reviewer.form(
                ENROL, ENROL + "approve/", {})[0]
        with launch("resume", temp, directory) as (base, _):
            reviewer = enrolment(base, "reviewer")
            data, _ = reviewer.form(ENROL, ENROL + "export/", {})
            assert "طلب تجريبي" in data and "Approved" in data
            assert "Sample quickstart request" in cot.Client(base).login_helpdesk(cot.AGENT).request(ticket)[0]
    print("PASS documented launcher: clean synthetic setup, role separation, restart and persistence")


if __name__ == "__main__":
    main()
