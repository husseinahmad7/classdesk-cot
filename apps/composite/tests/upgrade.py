"""One real Cot installation, two apps, one native Help Desk-only upgrade."""
import contextlib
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
from html.parser import HTMLParser
from http.cookiejar import CookieJar
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urljoin, urlsplit
from urllib.request import HTTPCookieProcessor, ProxyHandler, Request, build_opener

WORKING_DB = "classdesk-composite.sqlite3"
OPERATOR, VIEWER, REQUESTER, OTHER, AGENT = "demo", "viewer", "requester-a", "requester-b", "agent"
PASSWORDS = {name: secrets.token_urlsafe(24) for name in (OPERATOR, VIEWER, REQUESTER, OTHER, AGENT)}
BOOTSTRAP = {
    OPERATOR: "CLASSDESK_BOOTSTRAP_PASSWORD",
    VIEWER: "CLASSDESK_VIEWER_BOOTSTRAP_PASSWORD",
    REQUESTER: "HELPDESK_REQUESTER_A_PASSWORD",
    OTHER: "HELPDESK_REQUESTER_B_PASSWORD",
    AGENT: "HELPDESK_AGENT_PASSWORD",
}
SCHOOL = "/school/"
ADMIN = "/school/admin/"
DESK = "/helpdesk/"
API = SCHOOL + "api/overview/"
OLD_TICKET = "بطاقة قبل التحديث / Before upgrade"
OLD_BODY = "تماسك البيانات · Incident 1"
NEW_TICKET = "بطاقة بعد التحديث / After upgrade"
OTHER_TICKET = "مشكلة مستقلة / Separate requester"
CATEGORY = "تقارير / Reports"
SCHOOL_CLASS = "الصف الأول / First class"
OLD_STUDENT = "ليان / Layan"
NEW_STUDENT = "سمير / Samir"


class Markup(HTMLParser):
    def __init__(self, source):
        super().__init__(convert_charrefs=True)
        self.forms = []
        self.links = []
        self.feed(source)

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "form" and attrs.get("method", "get").lower() == "post":
            self.forms.append((attrs.get("action"), {}))
        if tag == "input" and attrs.get("type") == "hidden" and self.forms:
            self.forms[-1][1][attrs["name"]] = attrs.get("value", "")
        if tag == "a" and "href" in attrs:
            self.links.append(attrs["href"])


class Client:
    def __init__(self, base):
        self.base = base
        self.http = build_opener(ProxyHandler({}), HTTPCookieProcessor(CookieJar()))

    def request(self, path, data=None, expected=200):
        assert path.startswith("/") and not path.startswith("//"), path
        payload = None if data is None else urlencode(data, doseq=True).encode()
        try:
            response = self.http.open(Request(self.base + path, data=payload), timeout=8)
        except HTTPError as error:
            response = error
        with response:
            html = response.read().decode()
            assert response.status == expected, (path, response.status, expected, html[:260])
            return html, urlsplit(response.url).path

    def form(self, current, action, fields, expected=200):
        html, _ = self.request(current)
        found = [(urljoin(current, path or current), inputs) for path, inputs in Markup(html).forms]
        hits = [inputs for path, inputs in found if path == action]
        assert len(hits) == 1, (current, action, found)
        return self.request(action, {**hits[0], **fields}, expected)

    def login_school(self, name):
        post = {"username": name, "password": PASSWORDS[name]}
        _, path = self.form(ADMIN + "login/", ADMIN + "login/", post, 403 if name != OPERATOR else 200)
        assert path == ADMIN
        return self

    def login_helpdesk(self, name, valid=True):
        post = {"username": name, "password": PASSWORDS[name]}
        page, path = self.form(DESK + "login/", DESK + "login/", post, 200 if valid else 401)
        if valid:
            assert f"Signed in as {name}" in page and path == DESK
        return self

    def ticket(self, subject, body, category=None):
        data = {"subject": subject, "body": body}
        if category is not None:
            data["category"] = category
        page, path = self.form(DESK, DESK + "tickets/new/", data)
        assert path == DESK
        match = re.search(r'href="(/helpdesk/tickets/\d+/)" dir="auto">' + re.escape(subject) + "</a>", page)
        assert match, page
        return match[1]


def create_school_routes(operator, existing_class=None):
    admin, path = operator.request(ADMIN)
    assert path == ADMIN
    def model(name):
        match = re.search(r'<a[^>]*href="([^"]+)"[^>]*>\s*' + name + r'\s*</a>', admin)
        assert match, admin
        path = urlsplit(urljoin(ADMIN, match[1])).path
        assert path.startswith(ADMIN)
        return path
    classes, students = model("SchoolClass"), model("Student")
    assert "Ticket" not in admin and "DatabaseUser" not in admin
    operator.request(ADMIN + "DatabaseUser/", expected=404)
    if existing_class is None:
        _, path = operator.form(classes + "create/", classes + "create/", {"name": SCHOOL_CLASS})
        assert path == classes, path
    return classes, students


def create_student(operator, students, class_id, name):
    _, path = operator.form(students + "create/", students + "create/", {
        "full_name": name, "school_class": class_id, "active": ["0", "1"], "note": "Fictional · وهمي",
    })
    assert path == students, path
    assert name in operator.request(students)[0]


def access_checks(base):
    guest = Client(base)
    assert guest.request(SCHOOL)[1] == ADMIN + "login/"
    assert guest.request(DESK)[1] == DESK + "login/"
    guest.request(API, expected=401)
    operator = Client(base).login_school(OPERATOR)
    viewer = Client(base).login_school(VIEWER)
    requester = Client(base).login_helpdesk(REQUESTER)
    other = Client(base).login_helpdesk(OTHER)
    agent = Client(base).login_helpdesk(AGENT)
    Client(base).login_helpdesk(OPERATOR, valid=False)
    assert operator.request(DESK)[1] == DESK + "login/"
    operator.request(DESK + "tickets/new/", {"subject": "denied", "body": "denied"}, expected=401)
    viewer.request(SCHOOL)
    viewer.request(ADMIN, expected=403)
    assert viewer.request(DESK)[1] == DESK + "login/"
    for helper in (requester, other, agent):
        helper.request(SCHOOL, expected=403)
        helper.request(API, expected=403)
        helper.request(ADMIN, expected=403)
    overview, _ = operator.request(SCHOOL)
    links = Markup(overview).links
    assert ADMIN in links and API in links, links
    return operator, viewer, requester, other, agent


@contextlib.contextmanager
def serve(binary, directory, bootstrap):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    addr = f"127.0.0.1:{port}"
    base = f"http://{addr}"
    env = os.environ.copy()
    env["HELPDESK_MODE"] = "demo"
    env.pop("HELPDESK_DB_FILE", None)
    for name, variable in BOOTSTRAP.items():
        env.pop(variable, None)
        if bootstrap:
            env[variable] = PASSWORDS[name]
    with tempfile.TemporaryFile(mode="w+t", encoding="utf-8") as log:
        proc = subprocess.Popen([binary, "--port", str(port)], cwd=directory, env=env, stdout=log, stderr=log)
        try:
            deadline = time.monotonic() + 50
            while time.monotonic() < deadline:
                if proc.poll() is not None:
                    log.seek(0)
                    raise RuntimeError(log.read())
                try:
                    Client(base).request(DESK + "login/")
                    break
                except (URLError, TimeoutError):
                    time.sleep(0.1)
            else:
                raise RuntimeError("Cot composite did not become ready")
            yield base
        finally:
            if proc.poll() is None:
                proc.terminate()
                proc.wait(timeout=10)


def read_db(directory):
    return contextlib.closing(sqlite3.connect(f"file:{Path(directory, WORKING_DB)}?mode=ro", uri=True))


def versioned_state(directory, has_category):
    with read_db(directory) as db:
        fetch = lambda sql: db.execute(sql).fetchall()
        fields = {r[1]: r for r in fetch("PRAGMA table_info(helpdesk_tickets)")}
        assert ("category" in fields) == has_category
        if has_category:
            assert fields["category"][3] == 0
        assert fetch("PRAGMA foreign_key_check") == []
        assert fetch("PRAGMA quick_check") == [("ok",)]
        migrations = fetch("SELECT id,app,name,applied FROM cot__migrations ORDER BY id")
        hd_migrations = [name for _, app, name, _ in migrations if app == "helpdesk"]
        assert hd_migrations == ["m_0001_initial"] + (["m_0002_category"] if has_category else [])
        # Cot creates one shared user table; only stable, nonsecret account identity is compared.
        names = [name for (name,) in fetch("SELECT name FROM sqlite_schema WHERE type='table' ORDER BY name")]
        user_tables = [name for name in names if name.endswith("__database_user")]
        assert len(user_tables) == 1, names
        users = fetch(f'SELECT id,username FROM "{user_tables[0]}" ORDER BY id')
        assert sorted(name for _, name in users) == sorted(PASSWORDS)
        sibling_prefix = ("classdesk__", "quiz_")
        sibling_tables = [name for name in names if name.startswith(sibling_prefix)]
        assert "classdesk__school_class" in sibling_tables and "classdesk__student" in sibling_tables
        sibling_schema = [(k, n, t, s) for k, n, t, s in fetch(
            "SELECT type,name,tbl_name,sql FROM sqlite_schema ORDER BY type,name"
        ) if t in sibling_tables]
        sibling = (
            sibling_schema,
            [(table, fetch(f'SELECT * FROM "{table}" ORDER BY 1')) for table in sibling_tables],
            [row for row in migrations if row[1] == "classdesk"],
            [(i, u) for i, u in users if u in {OPERATOR, VIEWER}],
        )
        roles = fetch("SELECT id,username,is_agent FROM helpdesk_roles ORDER BY id")
        records = fetch("SELECT id,owner,subject,body,status," + ("category" if has_category else "NULL")
                        + " FROM helpdesk_tickets ORDER BY id")
        return sibling, roles, records, migrations


def counts(operator):
    return json.loads(operator.request(API)[0])


def schema_fingerprint(directory):
    """Compare logical schema, not table creation order or migration timestamps."""
    with read_db(directory) as db:
        return db.execute(
            "SELECT type,name,tbl_name,sql FROM sqlite_schema "
            "WHERE name NOT LIKE 'sqlite_%' ORDER BY type,name"
        ).fetchall()


def clean_install(v2):
    """Boot the current release directly; the user need not install v1 first."""
    with tempfile.TemporaryDirectory(prefix="classdesk-composite-clean-") as directory:
        assert not Path(directory, WORKING_DB).exists()
        with serve(v2, directory, bootstrap=True) as base:
            operator, viewer, requester, other, _ = access_checks(base)
            assert counts(viewer) == {"classes": 0, "students": 0, "active_students": 0}
            _, students = create_school_routes(operator)
            with read_db(directory) as db:
                class_id, = db.execute("SELECT id FROM classdesk__school_class").fetchone()
            create_student(operator, students, class_id, OLD_STUDENT)
            ticket = requester.ticket(NEW_TICKET, OLD_BODY, CATEGORY)
            other.request(ticket, expected=404)
        with serve(v2, directory, bootstrap=False) as base:
            _, viewer, requester, other, _ = access_checks(base)
            assert counts(viewer) == {"classes": 1, "students": 1, "active_students": 1}
            assert CATEGORY in requester.request(ticket)[0]
            other.request(ticket, expected=404)
        _, _, _, migrations = versioned_state(directory, True)
        print("PASS current Cot version cold-installs directly, enforces roles and retains writes")
        return schema_fingerprint(directory), {(app, name) for _, app, name, _ in migrations}


def main(v1, v2):
    clean_schema, clean_migrations = clean_install(v2)
    with tempfile.TemporaryDirectory(prefix="classdesk-composite-") as directory:
        with serve(v1, directory, bootstrap=True) as base:
            operator, viewer, requester, other, agent = access_checks(base)
            _, students = create_school_routes(operator)
            with read_db(directory) as db:
                class_id, = db.execute("SELECT id FROM classdesk__school_class").fetchone()
            create_student(operator, students, class_id, OLD_STUDENT)
            assert counts(viewer) == {"classes": 1, "students": 1, "active_students": 1}
            assert 'name="category"' not in requester.request(DESK)[0]
            old_path = requester.ticket(OLD_TICKET, OLD_BODY)
            other_path = other.ticket(OTHER_TICKET, "Separate fixture")
            requester.request(other_path, expected=404)
            other.request(old_path, expected=404)
            body, path = agent.form(old_path, old_path + "transition/", {"status": "in_progress"})
            assert path == old_path and 'id="status">in_progress' in body
        sibling, roles, old_rows, prior_migrations = versioned_state(directory, False)
        assert [(r[2], r[3], r[4], r[5]) for r in old_rows] == [
            (OLD_TICKET, OLD_BODY, "in_progress", None), (OTHER_TICKET, "Separate fixture", "open", None),
        ]

        with serve(v2, directory, bootstrap=False) as base:
            current_sibling, current_roles, current_tickets, current_migrations = versioned_state(directory, True)
            assert (current_sibling, current_roles, current_tickets) == (sibling, roles, old_rows)
            assert current_migrations[:-1] == prior_migrations
            assert current_migrations[-1][1:3] == ("helpdesk", "m_0002_category")
            operator, viewer, requester, other, _ = access_checks(base)
            assert OLD_TICKET in requester.request(old_path)[0] and counts(viewer)["students"] == 1
            requester.request(other_path, expected=404)
            other.request(old_path, expected=404)
            new_path = requester.ticket(NEW_TICKET, "متابعة · Follow-up", CATEGORY)
            assert CATEGORY in requester.request(new_path)[0]
            _, students = create_school_routes(operator, class_id)
            create_student(operator, students, class_id, NEW_STUDENT)
            assert counts(viewer)["students"] == 2
            assert requester.form(DESK, DESK + "logout/", {})[1] == DESK + "login/"

        final_sibling, final_roles, final_tickets, final_migrations = versioned_state(directory, True)
        assert schema_fingerprint(directory) == clean_schema, "fresh and upgraded schemas differ"
        assert {(app, name) for _, app, name, _ in final_migrations} == clean_migrations
        assert final_roles == roles and final_migrations == current_migrations
        assert final_tickets[:2] == old_rows
        assert final_tickets[2][2:] == (NEW_TICKET, "متابعة · Follow-up", "open", CATEGORY)
        assert final_sibling[0] == sibling[0] and final_sibling[2:] == sibling[2:]
        expected_rows = dict(sibling[1])
        actual_rows = dict(final_sibling[1])
        new = actual_rows["classdesk__student"].pop()
        assert new[1:] == (NEW_STUDENT, class_id, 1, "Fictional · وهمي")
        assert actual_rows == expected_rows

        with serve(v2, directory, bootstrap=False) as base:
            operator, viewer, requester, other, _ = access_checks(base)
            assert counts(viewer) == {"classes": 1, "students": 2, "active_students": 2}
            _, students = create_school_routes(operator, class_id)
            page, _ = operator.request(students)
            assert OLD_STUDENT in page and NEW_STUDENT in page
            assert OLD_BODY in requester.request(old_path)[0]
            assert CATEGORY in requester.request(new_path)[0]
            other.request(old_path, expected=404)
    print("PASS one Cot installation and one SQLite file; prefixed HTML submits and redirects")
    print("PASS separate school/requester/agent permissions before and after restart")
    print("PASS Help Desk-only nullable category migration; exact sibling schema, records and account IDs preserved")
    print("PASS new writes in both apps persist across the second restart")
    print("PASS clean and upgraded current versions have the same logical schema and migration set")


if __name__ == "__main__":
    main(*(Path(p).resolve() for p in sys.argv[1:]))
