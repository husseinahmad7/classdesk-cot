"""Run the public CLI, then apply its output to disposable SQLite databases."""
import copy
import json
import sqlite3
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BIN = Path(sys.argv[1]).resolve()


def invoke(command, path):
    return subprocess.run(
        [BIN, command, path], check=False, capture_output=True, text=True
    )


def database(fixture, expected_report):
    fixture = ROOT / "schema" / f"{fixture}-django.json"
    result = invoke("check", fixture)
    assert result.returncode == 0, result.stderr
    assert expected_report in result.stdout, result.stdout
    result = invoke("emit-sql", fixture)
    assert result.returncode == 0, result.stderr
    database = sqlite3.connect(":memory:")
    database.executescript(result.stdout)
    assert database.execute("PRAGMA foreign_keys").fetchone() == (1,)
    return database


def rejects(db, code, statement, args=()):
    try:
        db.execute(statement, args)
    except sqlite3.IntegrityError as error:
        assert error.sqlite_errorcode == code, error
    else:
        raise AssertionError(f"accepted an invalid insert: {statement}")


db = database("quiz", "3 table(s), 5 column(s), 2 foreign key(s), 1 compound unique")
for table in ("quiz_attempt", "quiz_question"):
    db.executemany(f"INSERT INTO {table}(id) VALUES (?)", [(1,), (2,)])
pairs = [(1, 1), (1, 2), (2, 1)]
insert = "INSERT INTO quiz_answer(attempt_id, question_id) VALUES (?, ?)"
db.executemany(insert, pairs)
rejects(db, sqlite3.SQLITE_CONSTRAINT_UNIQUE, insert, (1, 1))
rejects(db, sqlite3.SQLITE_CONSTRAINT_FOREIGNKEY, insert, (90, 1))
rejects(db, sqlite3.SQLITE_CONSTRAINT_FOREIGNKEY, insert, (1, 90))
assert db.execute("SELECT attempt_id, question_id FROM quiz_answer ORDER BY id").fetchall() == pairs
db.close()

db = database("workshop", "2 table(s), 7 column(s), 1 foreign key(s), 1 compound unique")
db.execute("INSERT INTO workshop_session(id,title,capacity) VALUES (1,'ورشة A',3)")
db.execute("INSERT INTO workshop_session(id,title,capacity) VALUES (2,'Workshop B',4)")
rejects(db, sqlite3.SQLITE_CONSTRAINT_UNIQUE,
        "INSERT INTO workshop_session(title,capacity) VALUES ('ورشة A',4)")
rejects(db, sqlite3.SQLITE_CONSTRAINT_NOTNULL,
        "INSERT INTO workshop_session(title,capacity) VALUES ('Missing capacity',NULL)")
insert = "INSERT INTO workshop_seat_hold(workshop_id,label,confirmed) VALUES (?,?,?)"
for row in ((1, "front", 1), (2, "front", 0), (1, "back", None)):
    db.execute(insert, row)
rejects(db, sqlite3.SQLITE_CONSTRAINT_UNIQUE, insert, (1, "front", 0))
rejects(db, sqlite3.SQLITE_CONSTRAINT_CHECK, insert, (1, "side", 2))
rejects(db, sqlite3.SQLITE_CONSTRAINT_FOREIGNKEY, insert, (90, "side", 1))
db.execute("DELETE FROM workshop_session WHERE id = 1")
assert db.execute("SELECT workshop_id,label,confirmed FROM workshop_seat_hold ORDER BY id").fetchall() == [
    (None, "front", 1), (2, "front", 0), (None, "back", None)
]
db.close()

original = json.loads((ROOT / "schema/quiz-django.json").read_text())
cases = [
    ("version", 2, ("version",)),
    ("duplicate table", "quiz_attempt", ("tables", 1, "table")),
    ("noncanonical identifier", "bad-table", ("tables", 1, "table")),
    ("unsupported field type", "DecimalField", ("tables", 2, "fields", 1, "type")),
    ("unsupported default key", 0, ("tables", 2, "fields", 1, "default")),
    ("missing target", "unavailable", ("tables", 2, "fields", 1, "references", "table")),
    ("non-unique target", "other", ("tables", 2, "fields", 1, "references", "column")),
    ("disabled foreign key", False, ("tables", 2, "fields", 1, "references", "db_constraint")),
    ("non-null SET_NULL", "SET_NULL", ("tables", 2, "fields", 1, "references", "on_delete")),
    ("unsupported deletion", "PROTECT", ("tables", 2, "fields", 1, "references", "on_delete")),
    ("unknown unique column", [["typo", "question_id"]], ("tables", 2, "unique_together")),
    ("duplicate unique member", [["attempt_id", "attempt_id"]], ("tables", 2, "unique_together")),
    ("repeated group", [["question_id", "attempt_id"], ["attempt_id", "question_id"]], ("tables", 2, "unique_together")),
]
with tempfile.TemporaryDirectory() as temp:
    path = Path(temp) / "input.json"
    for label, value, keys in cases:
        invalid = copy.deepcopy(original)
        obj = invalid
        for key in keys[:-1]:
            obj = obj[key]
        obj[keys[-1]] = value
        path.write_text(json.dumps(invalid))
        for command in ("check", "emit-sql"):
            result = invoke(command, path)
            assert result.returncode != 0 and result.stderr and not result.stdout, label
    for bogus in ('{"version":1,"version":1,"tables":[]}', 'x' * (1_048_576 + 1)):
        path.write_text(bogus)
        result = invoke("emit-sql", path)
        assert result.returncode != 0 and result.stderr and not result.stdout

print(f"PASS: two emitted schemas exercised in SQLite; {len(cases) + 2} malformed/unsupported inputs refused")
