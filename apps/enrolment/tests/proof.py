"""Exercise the actual loopback app from an empty SQLite database."""
import contextlib
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from html import unescape
import os
import re
import secrets
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
from http.cookiejar import CookieJar
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPCookieProcessor, ProxyHandler, Request, build_opener

BASE = "/enrol/"
APPROVE = BASE + "approve/"
USERS = {
    "learner-a": "ENROLMENT_LEARNER_A_PASSWORD",
    "learner-b": "ENROLMENT_LEARNER_B_PASSWORD",
    "reviewer": "ENROLMENT_REVIEWER_PASSWORD",
}
PASSWORDS = {name: secrets.token_urlsafe(24) for name in USERS}
MARKER = 'طالب · <script>alert("x")</script>'
OTHER = "Separate synthetic learner · طالب ثانٍ"


class Client:
    def __init__(self, host):
        self.host = host
        self.http = build_opener(ProxyHandler({}), HTTPCookieProcessor(CookieJar()))

    def request(self, path, form=None, status=200):
        data = None if form is None else urlencode(form).encode()
        try:
            res = self.http.open(Request(self.host + path, data=data), timeout=4)
        except HTTPError as error:
            res = error
        with res:
            assert res.status in ((status,) if isinstance(status, int) else status), (path, status, res.status)
            assert res.headers["cache-control"] == "private, no-store"
            return res.read().decode(), urlsplit(res.url).path

    def csrf(self, path):
        page, _ = self.request(path)
        return re.search(r'name="csrf" value="([a-f0-9]{64})"', page)[1]

    def sign_in(self, user):
        url = BASE + "login/"
        _, path = self.request(
            url, {"username": user, "password": PASSWORDS[user], "csrf": self.csrf(url)}
        )
        assert path == BASE
        return self


@contextlib.contextmanager
def serve(binary, directory, bootstrap):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    host = f"http://127.0.0.1:{port}"
    env = {k: v for k, v in os.environ.items() if k not in USERS.values()}
    if bootstrap:
        env.update({key: PASSWORDS[name] for name, key in USERS.items()})
    with tempfile.TemporaryFile(mode="w+t", encoding="utf-8") as log:
        process = subprocess.Popen([binary, "--port", str(port)], cwd=directory, env=env,
                                   stdout=log, stderr=log)
        try:
            for _ in range(160):
                if process.poll() is not None:
                    log.seek(0)
                    raise RuntimeError(log.read())
                try:
                    Client(host).request(BASE + "login/")
                    break
                except (URLError, ConnectionResetError, TimeoutError):
                    time.sleep(0.1)
            else:
                raise RuntimeError("Enrolment did not start")
            yield host
        finally:
            if process.poll() is None:
                process.terminate()
                process.wait(timeout=8)


def main(binary):
    with tempfile.TemporaryDirectory(prefix="cot-enrolment-") as directory:
        db = Path(directory, "classdesk-enrolment.sqlite3")
        assert not db.exists()
        with serve(binary, directory, True) as host:
            guest = Client(host)
            assert guest.request(BASE)[1] == BASE + "login/"
            guest.request(BASE, {"course": "rtl", "note": MARKER}, status=401)
            a = Client(host).sign_in("learner-a")
            b = Client(host).sign_in("learner-b")
            reviewer = Client(host).sign_in("reviewer")
            request = {"course": "rtl", "note": MARKER, "csrf": b.csrf(BASE)}
            a.request(BASE, request, status=403)  # another session's token
            request["csrf"] = a.csrf(BASE)
            a.request(BASE, {**request, "course": "unlisted"}, status=400)
            a.request(BASE, {**request, "note": "x" * 241}, status=400)
            page, path = a.request(BASE, {**request, "applicant": "learner-b"})
            assert path == BASE and "طالب" in page and "learner-a" in page
            assert "<script>" not in page and MARKER in unescape(page)
            assert "طالب" not in b.request(BASE)[0]
            b.request(BASE, {"course": "web", "note": OTHER, "csrf": b.csrf(BASE)})
            assert OTHER not in a.request(BASE)[0]
            queue = reviewer.request(BASE)[0]
            assert "Review queue" in queue and OTHER in queue and "طالب" in queue
            denial, _ = reviewer.request(BASE, {**request, "csrf": a.csrf(BASE)}, status=403)
            assert "Reviewers do not apply." in denial
            assert "Pending" in page and "Approve application" not in page
            assert "Pending" in queue
            ids = re.findall(r'name="application_id" value="([0-9]+)"', queue)
            assert len(ids) == 2
            row = next(item for item in queue.split("<li>")[1:] if "طالب ·" in item)
            app_id = re.search(r'name="application_id" value="([0-9]+)"', row)[1]
            guest.request(APPROVE, {"application_id": app_id}, status=401)
            a.request(APPROVE, {"application_id": app_id, "csrf": a.csrf(BASE)}, status=403)
            reviewer.request(APPROVE, {"application_id": app_id, "csrf": a.csrf(BASE)}, status=403)
            reviewer.request(APPROVE, {"application_id": "no", "csrf": reviewer.csrf(BASE)}, status=400)
            reviewer.request(APPROVE, {"application_id": "999999", "csrf": reviewer.csrf(BASE)}, status=409)
            second = Client(host).sign_in("reviewer")
            barrier = Barrier(2, timeout=10)

            def attempt(client):
                form = {"application_id": app_id, "csrf": client.csrf(BASE), "approved_by": "forged"}
                barrier.wait()
                return client.request(APPROVE, form, status=(200, 409))[1]

            with ThreadPoolExecutor(max_workers=2) as pool:
                assert sorted(pool.map(attempt, (reviewer, second))) == [BASE, APPROVE]
            reviewer.request(APPROVE, {"application_id": app_id, "csrf": reviewer.csrf(BASE)}, status=409)
            own = a.request(BASE)[0]
            assert "Approved" in own and "Approved by" not in own and OTHER not in own
            assert "Pending" in b.request(BASE)[0] and "Approved" not in b.request(BASE)[0]
            assert "Approved by <bdi>reviewer</bdi>" in reviewer.request(BASE)[0]
            assert "forged" not in reviewer.request(BASE)[0]
        with serve(binary, directory, False) as host:
            a = Client(host).sign_in("learner-a")
            own = a.request(BASE)[0]
            assert "طالب" in own and OTHER not in own and "Approved" in own
            reviewer = Client(host).sign_in("reviewer")
            assert "Approved by <bdi>reviewer</bdi>" in reviewer.request(BASE)[0]
        with contextlib.closing(sqlite3.connect(f"file:{db}?mode=ro", uri=True)) as conn:
            assert conn.execute(
                "SELECT applicant,note,approved_by FROM classdesk_enrolment__course_enrolment_application ORDER BY id"
            ).fetchall() == [("learner-a", MARKER, "reviewer"), ("learner-b", OTHER, None)]
            assert conn.execute(
                "SELECT name FROM cot__migrations WHERE app='course_enrolment' ORDER BY name"
            ).fetchall() == [("m_0001_initial",), ("m_0002_approval",)]
    print("PASS clean install, sign-in, CSRF and validation")
    print("PASS bilingual submission, escaping and applicant versus reviewer scope")
    print("PASS reviewer-only approvals, CSRF, concurrent and duplicate decision handling")
    print("PASS persistent rows after restart without bootstrap credentials")


if __name__ == "__main__":
    main(Path(sys.argv[1]).resolve())
