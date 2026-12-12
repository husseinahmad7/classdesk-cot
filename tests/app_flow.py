"""Run the actual school flow against the local server, with fictional data."""
import json
import os
import re
import secrets
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
from contextlib import closing, contextmanager
from http.cookiejar import CookieJar
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urljoin
from urllib.request import HTTPCookieProcessor, ProxyHandler, Request, build_opener

binary = Path(sys.argv[1]).resolve()
expected_heading = sys.argv[2] if len(sys.argv) > 2 else "School overview"
password = secrets.token_urlsafe(24)
viewer_password = secrets.token_urlsafe(24)
opener = build_opener(ProxyHandler({}), HTTPCookieProcessor(CookieJar()))


def request(url, *, data=None, method=None):
    body = None if data is None else urlencode(data, doseq=True).encode()
    try:
        return opener.open(Request(url, data=body, method=method), timeout=3)
    except HTTPError as error:
        return error


@contextmanager
def server(directory, bootstrap):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    root = f"http://127.0.0.1:{port}/"
    env = os.environ.copy()
    env.pop("CLASSDESK_BOOTSTRAP_PASSWORD", None)
    env.pop("CLASSDESK_VIEWER_BOOTSTRAP_PASSWORD", None)
    if bootstrap:
        env["CLASSDESK_BOOTSTRAP_PASSWORD"] = password
        env["CLASSDESK_VIEWER_BOOTSTRAP_PASSWORD"] = viewer_password
    proc = subprocess.Popen([binary, "--listen", f"127.0.0.1:{port}"], cwd=directory, env=env)
    try:
        for _ in range(100):
            assert proc.poll() is None, "server exited before startup"
            try:
                with request(root) as response:
                    assert response.status == 200
                break
            except URLError:
                time.sleep(0.1)
        else:
            raise AssertionError("server never responded")
        yield root
    finally:
        proc.terminate()
        proc.wait(timeout=10)


def assert_overview(root, values):
    with request(root) as response:
        assert response.status == 200 and response.url == root
        assert response.headers["Cache-Control"] == "private, no-store"
        html = response.read().decode()
    assert f"<h1>{expected_heading}</h1>" in html, html
    for key, value in zip(("classes", "students", "active-students"), values):
        assert f'id="{key}">{value}</dd>' in html, (key, value, html)
    assert "ليان" not in html
    with request(urljoin(root, "api/overview/")) as response:
        assert response.status == 200
        assert response.headers["Cache-Control"] == "private, no-store"
        assert json.load(response) == dict(zip(("classes", "students", "active_students"), values))


def sign_in(root):
    with request(urljoin(root, "admin/login/"), data={"username": "demo", "password": password}) as response:
        assert response.status == 200 and "Choose a model to manage" in (html := response.read().decode())
    return {
        model: urljoin(root, re.search(r'<a[^>]*href="([^"]+)"[^>]*>\s*' + model + r'\s*</a>', html)[1]).split("?", 1)[0]
        for model in ("SchoolClass", "Student")
    }


with tempfile.TemporaryDirectory() as directory:
    with server(directory, bootstrap=True) as root:
        with request(root) as response:
            assert response.url.endswith("/admin/login/")
        with request(urljoin(root, "api/overview/")) as response:
            assert response.status == 401
            assert json.load(response) == {"error": "authentication required"}
        urls = sign_in(root)
        with request(urljoin(root, "api/overview/"), method="POST") as response:
            assert response.status == 405
        assert_overview(root, (0, 0, 0))
        with request(urls["SchoolClass"] + "create/", data={"name": "Class A"}) as response:
            assert response.status == 200
        with closing(sqlite3.connect(Path(directory) / "classdesk.sqlite3")) as db:
            class_id, = db.execute("SELECT id FROM classdesk__school_class").fetchone()
        for name, active in (("ليان / Layan", ["0", "1"]), ("Synthetic student B", ["0"])):
            with request(urls["Student"] + "create/", data={
                "full_name": name, "school_class": class_id, "active": active, "note": "fictional"
            }) as response:
                assert response.status == 200, response.read().decode()
        assert_overview(root, (1, 2, 1))
        with closing(sqlite3.connect(Path(directory) / "classdesk.sqlite3")) as db:
            student_id, = db.execute(
                "SELECT id FROM classdesk__student WHERE full_name = 'Synthetic student B'"
            ).fetchone()
        with request(urls["Student"] + f"{student_id}/edit/", data={
            "full_name": "Synthetic student B", "school_class": class_id,
            "active": ["0", "1"], "note": "fictional"
        }) as response:
            assert response.status == 200, response.read().decode()
        assert_overview(root, (1, 2, 2))

        # A real authenticated viewer session may read counts but not use any
        # stock admin entry point or see records. Login itself redirects to admin.
        opener = build_opener(ProxyHandler({}), HTTPCookieProcessor(CookieJar()))
        with request(urljoin(root, "admin/login/"), data={"username": "viewer", "password": viewer_password}) as response:
            assert response.status == 403
        assert_overview(root, (1, 2, 2))
        for restricted in ("admin/", urls["Student"], urls["Student"] + f"{student_id}/edit/"):
            with request(urljoin(root, restricted)) as response:
                assert response.status == 403
                assert "Synthetic student B" not in response.read().decode()
        with request(urls["SchoolClass"] + "create/", data={"name": "Denied class"}) as response:
            assert response.status == 403
        with request(urls["SchoolClass"] + f"{class_id}/remove/", data={}) as response:
            assert response.status == 403
        assert_overview(root, (1, 2, 2))

    opener = build_opener(ProxyHandler({}), HTTPCookieProcessor(CookieJar()))
    with server(directory, bootstrap=False) as root:
        urls = sign_in(root)
        assert_overview(root, (1, 2, 2))
        with request(urls["SchoolClass"] + f"{class_id}/remove/", data={}) as response:
            assert response.status == 200
        assert_overview(root, (0, 0, 0))

print("PASS: guest and viewer protections; operator create/edit/delete; dashboard and API update, restart and cascade")
