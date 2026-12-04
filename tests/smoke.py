"""Loopback HTTP test; runs with a disposable database and temporary password."""
import os
import re
import secrets
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from urllib.parse import urljoin

from http.cookiejar import CookieJar
from types import SimpleNamespace
from urllib.error import URLError
from urllib.parse import urlencode
from urllib.request import HTTPCookieProcessor, ProxyHandler, build_opener


class Browser:
    def __init__(self):
        self.opener = build_opener(ProxyHandler({}), HTTPCookieProcessor(CookieJar()))

    def get(self, url, *, timeout):
        return self._request(url, None, timeout)

    def post(self, url, *, data=None, timeout):
        return self._request(url, urlencode(data or {}).encode(), timeout)

    def _request(self, url, body, timeout):
        with self.opener.open(url, data=body, timeout=timeout) as response:
            return SimpleNamespace(
                url=response.url,
                ok=200 <= response.status < 300,
                text=response.read().decode("utf-8"),
            )

binary = Path(sys.argv[1]).resolve()
name = "ليان خالد (Layan)"
password = secrets.token_urlsafe(24)
with tempfile.TemporaryDirectory() as work:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    root = f"http://127.0.0.1:{port}/admin/"

    def run(*, bootstrap=False):
        env = os.environ.copy()
        env.pop("CLASSDESK_BOOTSTRAP_PASSWORD", None)
        if bootstrap:
            env["CLASSDESK_BOOTSTRAP_PASSWORD"] = password
        return subprocess.Popen([binary, "--listen", f"127.0.0.1:{port}"], cwd=work, env=env)

    def signed_in(proc):
        browser = Browser()
        for _ in range(60):
            assert proc.poll() is None, "Server exited"
            try:
                guest = browser.get(root, timeout=1)
                break
            except URLError as error:
                if hasattr(error, "code"):
                    raise
                time.sleep(0.1)
        else:
            raise RuntimeError("Server did not start")
        assert guest.url.endswith("/login/") and "Choose a model to manage" not in guest.text
        logged_in = browser.post(guest.url, data={"username":"demo","password":password}, timeout=5)
        assert logged_in.ok and "Choose a model to manage" in logged_in.text, logged_in.text[:300]
        def model_url(text):
            relative = re.search(r'<a[^>]*href="([^"]+)"[^>]*>\s*'+text+r'\s*</a>', logged_in.text)
            assert relative, text
            return urljoin(root,relative.group(1)).split("?", 1)[0]
        return browser, model_url("SchoolClass"), model_url("Student")

    proc = run(bootstrap=True)
    try:
        browser, classes, students = signed_in(proc)
        assert browser.post(classes + "create/", data={"name":"الثامن أ"}, timeout=5).ok
        with sqlite3.connect(Path(work)/"classdesk.sqlite3") as db:
            class_id, = db.execute("SELECT id FROM classdesk__school_class").fetchone()
        created = browser.post(students + "create/", data={
            "full_name":name, "school_class":class_id, "active":"1", "note":""
        }, timeout=5)
        assert created.ok and name in browser.get(students, timeout=5).text, created.text[:700]
        with sqlite3.connect(Path(work)/"classdesk.sqlite3") as db:
            assert db.execute("SELECT full_name, school_class, note FROM classdesk__student").fetchone() == (name, class_id, None)
    finally:
        proc.terminate()
        proc.wait(timeout=10)

    proc = run()
    try:
        browser, classes, students = signed_in(proc)
        assert name in browser.get(students, timeout=5).text
        removed = browser.post(classes + f"{class_id}/remove/", timeout=5)
        assert removed.ok and name not in browser.get(students, timeout=5).text
        with sqlite3.connect(Path(work)/"classdesk.sqlite3") as db:
            assert db.execute("SELECT count(*) FROM classdesk__student").fetchone() == (0,)
            assert db.execute("SELECT count(*) FROM classdesk__school_class").fetchone() == (0,)
    finally:
        proc.terminate()
        proc.wait(timeout=10)
print("PASS: login required, mixed-script student persisted across reboot, class relationship and cascade deletion")
