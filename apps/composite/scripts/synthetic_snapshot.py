#!/usr/bin/env python3
"""SQLite-only adapter for the synthetic combined preview, not the standalone Help Desk."""
import contextlib
import os
from pathlib import Path
import sqlite3
import stat
import sys
import tempfile

EXPECTED_MEMBERS = [("learner-a", 0), ("learner-b", 0), ("reviewer", 1)]
EXPECTED_ROLES = [("agent", 1), ("requester-a", 0), ("requester-b", 0)]
EXPECTED_USERS = ["agent", "demo", "learner-a", "learner-b", "requester-a", "requester-b", "reviewer", "viewer"]


def direct(raw):
    path = Path(raw)
    if not path.is_absolute() or path.resolve(strict=False) != path:
        raise ValueError("provide a normalized absolute path with no symlinks")
    return path


def readonly(path):
    return sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=5)


def validate(db):
    if (
        db.execute("PRAGMA integrity_check").fetchall() != [("ok",)]
        or db.execute("PRAGMA foreign_key_check").fetchone() is not None
    ):
        raise ValueError("SQLite integrity or foreign-key validation failed")
    enrolment_migrations = db.execute(
        "SELECT name FROM cot__migrations WHERE app='course_enrolment' ORDER BY name"
    ).fetchall()
    if enrolment_migrations != [("m_0001_initial",), ("m_0002_approval",), ("m_0003_attendance_format",)]:
        raise ValueError("unsupported Course Enrolment schema version")
    tables = {name for (name,) in db.execute("SELECT name FROM sqlite_schema WHERE type='table'")}
    required = {"classdesk__school_class", "classdesk__student", "helpdesk_roles", "helpdesk_tickets",
                "classdesk_enrolment__course_enrolment_application",
                "classdesk_enrolment__course_enrolment_member"}
    users = [table for table in tables if table.endswith("__database_user")]
    if not required.issubset(tables) or len(users) != 1:
        raise ValueError("not the expected combined schema")
    # Table names are from SQLite metadata, not a payload. Quote the identifier.
    user_table = '"' + users[0].replace('"', '""') + '"'
    if (
        db.execute(f"SELECT username FROM {user_table} ORDER BY username").fetchall()
        != [(name,) for name in EXPECTED_USERS]
        or db.execute("SELECT username,is_agent FROM helpdesk_roles ORDER BY username").fetchall()
        != EXPECTED_ROLES
        or db.execute(
            "SELECT username,reviewer FROM classdesk_enrolment__course_enrolment_member ORDER BY username"
        ).fetchall() != EXPECTED_MEMBERS
    ):
        raise ValueError("not the expected synthetic fixture users and roles")


def snapshot(source, target, operation):
    if not source.is_file():
        raise ValueError("expected a SQLite source file")
    if os.path.lexists(target):
        raise ValueError("destination exists; refusing to overwrite")
    parent = target.parent.stat()
    if not stat.S_ISDIR(parent.st_mode) or parent.st_uid != os.getuid() or parent.st_mode & 0o077:
        raise ValueError("destination requires an owner-only directory")
    with tempfile.TemporaryDirectory(prefix="cot-combined-stage-", dir=target.parent) as staging:
        staged = Path(staging) / "staged.sqlite3"
        fd = os.open(staged, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        os.close(fd)
        with contextlib.closing(readonly(source)) as input_db:
            if operation == "restore-db":
                validate(input_db)
            with contextlib.closing(sqlite3.connect(staged)) as output_db:
                # SQLite's native online backup API gives a consistent view of a live source.
                input_db.backup(output_db, pages=-1, sleep=0)
        with contextlib.closing(readonly(staged)) as readback:
            validate(readback)
        with staged.open("rb") as stream:
            os.fsync(stream.fileno())
        os.link(staged, target)
        if not hasattr(os, "O_DIRECTORY"):
            raise ValueError("snapshot published; directory sync unavailable, inspect it before retrying")
        fd = os.open(target.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(fd)
        except OSError as error:
            raise ValueError("snapshot published; directory sync failed, inspect it before retrying") from error
        finally:
            os.close(fd)


def main():
    try:
        if os.environ.get("COT_COMBINED_SYNTHETIC_RECOVERY") != "1":
            raise ValueError("synthetic rehearsal only; explicit fixture opt-in required")
        if len(sys.argv) != 3 or sys.argv[1] not in {"backup-db", "restore-db"}:
            raise ValueError("expected backup-db or restore-db and one destination")
        source = os.environ.get("HELPDESK_DB_FILE")
        if not source:
            raise ValueError("expected the transport adapter's SQLite source file")
        snapshot(direct(source), direct(sys.argv[2]), sys.argv[1])
    except (OSError, sqlite3.Error, ValueError) as error:
        raise SystemExit(str(error)) from None


if __name__ == "__main__":
    main()
