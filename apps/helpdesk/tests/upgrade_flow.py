"""Drive the real Cot server with independent cookies and disposable SQLite."""
import contextlib
import os
import re
import secrets
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
from html import unescape
from http.cookiejar import CookieJar
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import HTTPCookieProcessor, ProxyHandler, Request, build_opener

v1, v2 = map(lambda name: Path(name).resolve(), sys.argv[1:])
passwords = {name: secrets.token_urlsafe(20) for name in ("requester-a", "requester-b", "agent")}
a_subject, a_body = "عطل في لوحة التقارير / Reports", "تقرير صف 8 · Room B"
b_subject, b_body = "مشكلة الشبكة / Network", "SW-02 لا يستجيب"


class Client:
    def __init__(self, base):
        self.base = base
        self.http = build_opener(ProxyHandler({}), HTTPCookieProcessor(CookieJar()))

    def request(self, path, data=None, expected=200):
        req = Request(self.base + path, data=urlencode(data).encode() if data is not None else None)
        try:
            response = self.http.open(req, timeout=8)
        except HTTPError as error:
            response = error
        with response:
            text = response.read().decode()
            assert response.status == expected, (path, expected, response.status, text[:300])
            return unescape(text), response.url

    def login(self, username):
        login, _ = self.request("/login/")
        self.request("/login/", {"csrf": token(login), "username": username, "password": passwords[username]})
        page, _ = self.request("/")
        assert f"Signed in as {username}" in page
        return self

    def create(self, subject, body, category="", **extra):
        page, _ = self.request("/")
        self.request("/tickets/new/", {
            "csrf": token(page), "subject": subject, "body": body, "category": category, **extra
        })
        return get_id(self.request("/")[0], subject)

    def transition(self, ticket_id, status, expected=200):
        page, _ = self.request("/")
        self.request(f"/tickets/{ticket_id}/transition/", {
            "csrf": token(page), "status": status
        }, expected=expected)


def token(page):
    return re.search(r'name="csrf" value="([0-9a-f]{64})"', page)[1]


def get_id(page, subject):
    return int(re.search(r'href="/tickets/(\d+)/" dir="auto">' + re.escape(subject) + "</a>", page)[1])


@contextlib.contextmanager
def run(binary, mode, directory, bootstrap=False, draft_provider=None):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    base = f"http://127.0.0.1:{port}"
    env = os.environ.copy()
    env["HELPDESK_MODE"] = "demo"
    env.pop("HELPDESK_DB_FILE", None)
    env.pop("HELPDESK_DRAFT_PROVIDER", None)
    if draft_provider is not None:
        env["HELPDESK_DRAFT_PROVIDER"] = draft_provider
    for name, password in passwords.items():
        key = "HELPDESK_" + name.upper().replace("-", "_") + "_PASSWORD"
        env.pop(key, None)
        if bootstrap:
            env[key] = password
    with open(Path(directory) / f"server-{mode}.log", "w+", encoding="utf-8") as log:
        proc = subprocess.Popen([binary, "--listen", f"127.0.0.1:{port}"], cwd=directory,
                                env=env, stdout=log, stderr=log)
        try:
            deadline = time.monotonic() + 60
            while time.monotonic() < deadline:
                if proc.poll() is not None:
                    log.seek(0)
                    raise RuntimeError(log.read())
                try:
                    Client(base).request("/login/")
                    break
                except (URLError, TimeoutError):
                    time.sleep(0.1)
            else:
                raise AssertionError("server not ready")
            yield base
        finally:
            if proc.poll() is None:
                proc.terminate()
                proc.wait(timeout=10)


def open_db(directory):
    return contextlib.closing(sqlite3.connect(Path(directory) / "helpdesk.sqlite3"))


def snapshot(directory, category):
    with open_db(directory) as db:
        migration_names = {
            row[0] for row in db.execute(
                "SELECT name FROM cot__migrations WHERE app='helpdesk'"
            )
        }
        assert migration_names == ({"m_0001_initial", "m_0002_category"} if category else {"m_0001_initial"})
        fields = {row[1]: row for row in db.execute("PRAGMA table_info(helpdesk_tickets)")}
        assert ("category" in fields) == category
        if category:
            assert fields["category"][3] == 0, "category not nullable"
        roles = db.execute("SELECT id,username,is_agent FROM helpdesk_roles ORDER BY id").fetchall()
        assert [(name, bool(is_agent)) for _, name, is_agent in roles] == [
            ("requester-a", False), ("requester-b", False), ("agent", True)
        ]
        records = db.execute(
            "SELECT id,owner,subject,body,status," +
            ("category" if category else "NULL") + " FROM helpdesk_tickets ORDER BY id"
        ).fetchall()
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []
    return roles, records


def auth_checks(base, a_id, b_id):
    browser = Client(base)
    assert browser.request(f"/tickets/{a_id}/")[1].endswith("/login/")
    browser.request("/tickets/new/", {"csrf": "invalid"}, expected=401)
    a, b, agent = [Client(base).login(name) for name in passwords]
    a_page, _ = a.request("/")
    b_page, _ = b.request("/")
    agent_page, _ = agent.request("/")
    assert a_subject in a_page and b_subject not in a_page
    assert b_subject in b_page and a_subject not in b_page
    assert a_subject in agent_page and b_subject in agent_page
    a.request(f"/tickets/{b_id}/", expected=404)
    b.request(f"/tickets/{a_id}/", expected=404)
    a.transition(a_id, "in_progress", expected=403)
    a.request(f"/tickets/{b_id}/transition/", {
        "csrf": token(a_page), "status": "resolved"
    }, expected=403)
    agent.request(f"/tickets/{a_id}/transition/", {
        "csrf": "invalid", "status": "resolved"
    }, expected=403)
    agent.request("/tickets/new/", {"csrf": token(agent_page)}, expected=403)
    return a, b, agent


def create_v1_data(base):
    a = Client(base).login("requester-a")
    b = Client(base).login("requester-b")
    a_id = a.create(a_subject, a_body, owner="requester-b", status="resolved")
    b_id = b.create(b_subject, b_body)
    a, b, agent = auth_checks(base, a_id, b_id)
    agent.transition(a_id, "resolved", expected=409)
    agent.transition(a_id, "in_progress")
    agent.transition(a_id, "open", expected=409)
    return a_id, b_id, a, agent


def check_categories(a, ids):
    page, _ = a.request(f"/tickets/{ids[0]}/")
    assert a_subject in page and a_body in page
    assert 'id="status">in_progress</b>' in page
    assert 'id="category" dir="auto">Not set</span>' in page
    new_id = a.create("طلب فئة جديدة", "Fictional category test", "الفواتير / Billing")
    page, _ = a.request(f"/tickets/{new_id}/")
    assert "الفواتير / Billing" in page
    return new_id


with tempfile.TemporaryDirectory() as directory:
    with run(v1, "v1", directory, bootstrap=True) as base:
        a_id, b_id, _, _ = create_v1_data(base)
        before = snapshot(directory, category=False)
        assert before[1] == [
            (a_id, before[0][0][0], a_subject, a_body, "in_progress", None),
            (b_id, before[0][1][0], b_subject, b_body, "open", None),
        ]
    print("PASS v1: browser workflow seeded disjoint owners, persisted roles and two statuses")
    with run(v2, "upgrade", directory) as base:
        assert snapshot(directory, category=True) == before
        a, b, agent = auth_checks(base, a_id, b_id)
        new_id = check_categories(a, (a_id, b_id))
        b.request(f"/tickets/{new_id}/", expected=404)
        agent.transition(a_id, "resolved")
        after = snapshot(directory, category=True)
        assert after[0] == before[0] and after[1][1] == before[1][1]
        assert after[1][0][:4] == before[1][0][:4] and after[1][0][4:] == ("resolved", None)
        assert after[1][2] == (
            new_id, before[0][0][0], "طلب فئة جديدة", "Fictional category test", "open", "الفواتير / Billing"
        )
    with run(v2, "restart", directory) as base:
        assert snapshot(directory, category=True) == after
        a, _, agent = auth_checks(base, a_id, b_id)
        agent.transition(a_id, "in_progress", expected=409)
        page, _ = a.request(f"/tickets/{new_id}/")
        assert "الفواتير / Billing" in page
    print("PASS upgrade/restart: identical v1 rows before writes; old NULL category; IDs, owners, roles and text unchanged; new category persists")

with tempfile.TemporaryDirectory() as directory:
    with run(v2, "fresh", directory, bootstrap=True) as base:
        a_id, b_id, a, _ = create_v1_data(base)
        new_id = check_categories(a, (a_id, b_id))
        after = snapshot(directory, category=True)
        assert [row[-1] for row in after[1]] == [None, None, "الفواتير / Billing"]
    with run(v2, "fresh-restart", directory) as base:
        assert snapshot(directory, category=True) == after
        auth_checks(base, a_id, b_id)
    print("PASS fresh v2/restart: same owner/state permissions and nullable category")

with tempfile.TemporaryDirectory() as directory:
    secret_marker = "synthetic private ticket marker"
    with run(v2, "draft-disabled", directory, bootstrap=True) as base:
        a, agent = [Client(base).login(u) for u in ("requester-a", "agent")]
        tid = a.create("draft fixture", secret_marker, "Billing")
        ticket = f"/tickets/{tid}/"
        path = ticket + "draft/"
        page, _ = agent.request(ticket)
        assert "Suggest an unsent reply" not in page
        agent.request(path, {"csrf": token(page), "language": "ar", "topic": "access"}, expected=404)
        before = snapshot(directory, category=True)
    with run(v2, "draft-enabled", directory, draft_provider="offline-template") as base:
        a, agent = [Client(base).login(u) for u in ("requester-a", "agent")]
        a_page, _ = a.request(ticket)
        page, _ = agent.request(ticket)
        assert "Suggest an unsent reply" not in a_page and "Suggest an unsent reply" in page
        requester_csrf = token(a.request("/")[0])
        form = {"csrf": token(page), "language": "ar", "topic": "access"}
        Client(base).request(path, form, expected=401)
        a.request(path, {**form, "csrf": requester_csrf}, expected=403)
        agent.request(path, {**form, "csrf": requester_csrf}, expected=403)
        agent.request(path, {**form, "topic": secret_marker}, expected=400)
        agent.request(path, {**form, "language": "unsupported"}, expected=400)
        agent.request("/tickets/999999/draft/", form, expected=404)
        response, _ = agent.request(path, form)
        assert "لا ترسل كلمة المرور أو رمز التحقق" in response
        assert "Unsent reply suggestion" in response
        assert secret_marker not in response and "Billing" not in response
        assert response == agent.request(path, form)[0]
        # The provider never writes tickets, roles, or migrations.
        assert snapshot(directory, category=True) == before
    with run(v2, "draft-unknown", directory, draft_provider="unknown") as base:
        agent = Client(base).login("agent")
        page, _ = agent.request(ticket)
        assert "Suggest an unsent reply" not in page
        agent.request(path, {"csrf": token(page), "language": "en", "topic": "general"}, expected=404)
print("PASS optional drafts: opt-in only, scoped to the agent session, Arabic, no reflected text or ticket changes")
