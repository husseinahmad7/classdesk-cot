"""Upgrade only enrolment with actual Cot binaries sharing one SQLite file."""
import csv
import io
import secrets
import sys
import tempfile
from pathlib import Path

import upgrade as composite

BASE = "/enrol/"
APP, REVIEWER = "learner-a", "reviewer"
NOTE = 'طلب سابق / Previously approved'
NEW_NOTE = 'طلب جديد / New request'
TABLE = "classdesk_enrolment__course_enrolment_application"
for name, env_key in (
    (APP, "ENROLMENT_LEARNER_A_PASSWORD"),
    ("learner-b", "ENROLMENT_LEARNER_B_PASSWORD"),
    (REVIEWER, "ENROLMENT_REVIEWER_PASSWORD"),
):
    composite.BOOTSTRAP[name] = env_key
    composite.PASSWORDS[name] = secrets.token_urlsafe(24)


def login(base, name, allowed=True):
    c = composite.Client(base)
    page, path = c.form(
        BASE + "login/", BASE + "login/",
        {"username": name, "password": composite.PASSWORDS[name]},
        200 if allowed else 401,
    )
    if allowed:
        assert path == BASE and f"Signed in as {name}" in page
    return c


def application(client, note, fmt=None, status=200):
    fields = {"course": "rtl", "note": note}
    if fmt is not None:
        fields["attendance_format"] = fmt
    return client.form(BASE, BASE, fields, status)[0]


def state(directory, has_format):
    with composite.read_db(directory) as db:
        fields = {x[1]: x for x in db.execute(f"PRAGMA table_info({TABLE})")}
        assert ("attendance_format" in fields) == has_format
        if has_format:
            assert fields["attendance_format"][3:5] == (0, None)
        rows = db.execute(
            f"SELECT id,applicant,note,approved_by,{('attendance_format' if has_format else 'NULL')}"
            f" FROM {TABLE} ORDER BY id"
        ).fetchall()
        return rows


def sibling_schema(directory):
    return [
        row for row in composite.schema_fingerprint(directory)
        if not row[2].startswith("classdesk_enrolment__")
    ]


def prove(v1, v2):
    with tempfile.TemporaryDirectory(prefix="cot-enrolment-clean-") as fresh:
        with composite.serve(v2, fresh, bootstrap=True) as base:
            _, _, requester, other, _ = composite.access_checks(base)
            ticket = requester.ticket("Fresh fixture", "Fresh Notes", composite.CATEGORY)
            other.request(ticket, expected=404)
            a = login(base, APP)
            assert 'name="attendance_format"' in a.request(BASE)[0]
            assert "Not specified / غير محدد" in application(a, "No preference")
        _, _, _, fresh_migrations = composite.versioned_state(fresh, True)
        fresh_schema = composite.schema_fingerprint(fresh)
        assert state(fresh, True)[0][4] is None

    with tempfile.TemporaryDirectory(prefix="cot-enrolment-upgrade-") as working:
        with composite.serve(v1, working, bootstrap=True) as base:
            operator, viewer, requester, other, agent = composite.access_checks(base)
            _, students = composite.create_school_routes(operator)
            with composite.read_db(working) as db:
                class_id, = db.execute("SELECT id FROM classdesk__school_class").fetchone()
            composite.create_student(operator, students, class_id, composite.OLD_STUDENT)
            assert composite.counts(viewer)["students"] == 1
            old_ticket = requester.ticket(composite.OLD_TICKET, composite.OLD_BODY, composite.CATEGORY)
            hidden_ticket = other.ticket(composite.OTHER_TICKET, "Independent")
            agent.form(old_ticket, old_ticket + "transition/", {"status": "in_progress"})
            requester.request(hidden_ticket, expected=404)
            other.request(old_ticket, expected=404)
            a, reviewer = login(base, APP), login(base, REVIEWER)
            assert 'name="attendance_format"' not in a.request(BASE)[0]
            application(a, NOTE)
            assert "Approved by <bdi>reviewer</bdi>" in reviewer.form(
                BASE, BASE + "approve/", {},
            )[0]
            assert "Approved" in a.request(BASE)[0]
            assert reviewer.request(composite.DESK)[1] == composite.DESK + "login/"
            login(base, composite.REQUESTER, allowed=False)
        prior = composite.versioned_state(working, True)
        old_rows = state(working, False)
        prior_sibling_schema = sibling_schema(working)
        assert old_rows[0][1:] == (APP, NOTE, REVIEWER, None)
        assert not any(x[2] == "m_0003_attendance_format" for x in prior[3])

        with composite.serve(v2, working, bootstrap=False) as base:
            current = composite.versioned_state(working, True)
            assert current[:3] == prior[:3], "Unchanged School/Help Desk state drifted"
            assert sibling_schema(working) == prior_sibling_schema
            assert current[3][:-1] == prior[3], "An existing migration entry changed"
            assert current[3][-1][1:3] == ("course_enrolment", "m_0003_attendance_format")
            assert state(working, True) == old_rows
            assert composite.schema_fingerprint(working) == fresh_schema
            assert {(r[1], r[2]) for r in current[3]} == {(r[1], r[2]) for r in fresh_migrations}
            _, viewer, requester, other, _ = composite.access_checks(base)
            assert composite.counts(viewer)["students"] == 1
            assert composite.CATEGORY in requester.request(old_ticket)[0]
            requester.request(hidden_ticket, expected=404)
            other.request(old_ticket, expected=404)
            a, reviewer = login(base, APP), login(base, REVIEWER)
            assert "Approved" in a.request(BASE)[0] and "Not specified / غير محدد" in a.request(BASE)[0]
            assert "Approved by <bdi>reviewer</bdi>" in reviewer.request(BASE)[0]
            application(a, NEW_NOTE, "invalid", 400)
            assert "Online / عن بُعد" in application(a, NEW_NOTE, "online")
            new_ticket = requester.ticket(composite.NEW_TICKET, "After enrolment upgrade", composite.CATEGORY)
            other.request(new_ticket, expected=404)
            requester.request(BASE + "export/", {"csrf": ""}, expected=401)
            a.request(BASE + "export/", {"csrf": ""}, expected=403)
            report, _ = reviewer.form(BASE, BASE + "export/", {})
            rows = list(csv.DictReader(io.StringIO(report.removeprefix("\ufeff"))))
            assert [(r["note"], r["status"], r["approved_by"]) for r in rows] == [
                (NOTE, "Approved", REVIEWER), (NEW_NOTE, "Pending", ""),
            ]
            assert "attendance_format" not in rows[0], "Published CSV schema changed"

        with composite.serve(v2, working, bootstrap=False) as base:
            _, viewer, requester, other, _ = composite.access_checks(base)
            assert composite.counts(viewer)["students"] == 1
            assert composite.OLD_BODY in requester.request(old_ticket)[0]
            assert "After enrolment upgrade" in requester.request(new_ticket)[0]
            other.request(old_ticket, expected=404)
            assert "Online / عن بُعد" in login(base, REVIEWER).request(BASE)[0]
            rows = state(working, True)
            assert rows[0] == old_rows[0] and rows[1][1:] == (APP, NEW_NOTE, None, "online")
            resumed = composite.versioned_state(working, True)
            assert resumed[0:2] == prior[0:2] and resumed[2][:-1] == prior[2] and resumed[3] == current[3]

    print("PASS actual old→new Cot binaries; only enrolment migration applied")
    print("PASS fresh/upgraded schema parity and prior approved application attribution")
    print("PASS exact School/Help Desk schema, roles and records kept; new writes survived restart")


if __name__ == "__main__":
    prove(*(Path(p).resolve() for p in sys.argv[1:]))
