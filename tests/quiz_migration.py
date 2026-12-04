"""Exercise actual Cot startup migrations on a temporary SQLite database."""
import contextlib
import os
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
from pathlib import Path

binary = Path(sys.argv[1]).resolve()
legacy_binary = Path(sys.argv[2]).resolve() if len(sys.argv) == 3 else None
valid = [(1, 1), (1, 2), (2, 1)]


@contextlib.contextmanager
def started(target, cwd):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    env = os.environ.copy()
    env.pop("CLASSDESK_BOOTSTRAP_PASSWORD", None)
    with subprocess.Popen(
        [target, "--listen", f"127.0.0.1:{port}"], cwd=cwd, env=env,
        stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True,
    ) as proc:
        try:
            deadline = time.monotonic() + 15
            while time.monotonic() < deadline:
                if proc.poll() is not None:
                    raise RuntimeError(proc.stderr.read())
                try:
                    with socket.create_connection(("127.0.0.1", port), timeout=1):
                        break
                except OSError:
                    time.sleep(0.1)
            else:
                raise RuntimeError("Cot did not start")
            yield
        finally:
            if proc.poll() is None:
                proc.terminate()
                proc.wait(timeout=10)


def connect(cwd):
    db = sqlite3.connect(Path(cwd) / "classdesk.sqlite3")
    # Enforcement is SQLite connection-specific. Cot uses SQLx's enabled default.
    db.execute("PRAGMA foreign_keys = ON")
    assert db.execute("PRAGMA foreign_keys").fetchone() == (1,)
    return contextlib.closing(db)


def assert_constraints(db):
    for a, q, code in (
        (1, 1, sqlite3.SQLITE_CONSTRAINT_UNIQUE),
        (99, 1, sqlite3.SQLITE_CONSTRAINT_FOREIGNKEY),
        (1, 99, sqlite3.SQLITE_CONSTRAINT_FOREIGNKEY),
    ):
        try:
            with db:
                db.execute("INSERT INTO quiz_answer(attempt_id, question_id) VALUES (?, ?)", (a, q))
        except sqlite3.IntegrityError as error:
            assert error.sqlite_errorcode == code, error
        else:
            raise AssertionError(f"Cot schema accepted invalid pair ({a}, {q})")
    assert db.execute(
        "SELECT attempt_id, question_id FROM quiz_answer ORDER BY id"
    ).fetchall() == valid
    assert db.execute("PRAGMA foreign_key_check").fetchall() == []


def exercise(cwd, upgrade=False):
    if upgrade:
        with started(legacy_binary, cwd), connect(cwd) as db, db:
            db.execute("INSERT INTO classdesk__school_class(name) VALUES ('Legacy class')")
            assert not db.execute(
                "SELECT name FROM sqlite_master WHERE name = 'quiz_answer'"
            ).fetchone()

    with started(binary, cwd), connect(cwd) as db:
        if upgrade:
            assert db.execute("SELECT name FROM classdesk__school_class").fetchall() == [
                ("Legacy class",)
            ]
        with db:
            for table in ("quiz_attempt", "quiz_question"):
                db.executemany(f"INSERT INTO {table}(id) VALUES (?)", [(1,), (2,)])
            db.executemany(
                "INSERT INTO quiz_answer(attempt_id, question_id) VALUES (?, ?)", valid
            )
        assert_constraints(db)

    with started(binary, cwd), connect(cwd) as db:
        assert_constraints(db)
        with db:
            db.execute("DELETE FROM quiz_attempt WHERE id = 1")
        assert db.execute(
            "SELECT attempt_id, question_id FROM quiz_answer ORDER BY id"
        ).fetchall() == [(2, 1)]


with tempfile.TemporaryDirectory() as cwd:
    exercise(cwd)
print("PASS: Cot fresh startup and restart; 3 distinct pairs kept, duplicate and 2 orphans rejected, cascade holds")
if legacy_binary:
    with tempfile.TemporaryDirectory() as cwd:
        exercise(cwd, upgrade=True)
    print("PASS: original ClassDesk database upgraded without losing existing class")
