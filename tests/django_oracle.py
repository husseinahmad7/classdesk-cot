"""Optional check of actual Django schema, using in-memory SQLite only."""
import json
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from export_django_fixture import Answer, Attempt, Question, SeatHold, Workshop, gather
from django.db import IntegrityError, connection

expected = Path(__file__).resolve().parents[1] / "schema/quiz-django.json"
assert gather() == json.loads(expected.read_text())
assert gather("workshop") == json.loads(expected.with_name("workshop-django.json").read_text())
with connection.schema_editor() as schema:
    for model in (Attempt, Question, Answer):
        schema.create_model(model)
for model in (Attempt, Question):
    model.objects.bulk_create([model(id=1), model(id=2)])
for attempt, question in ((1, 1), (1, 2), (2, 1)):
    Answer.objects.create(attempt_id=attempt, question_id=question)
for attempt, question, code in (
    (1, 1, sqlite3.SQLITE_CONSTRAINT_UNIQUE),
    (99, 1, sqlite3.SQLITE_CONSTRAINT_FOREIGNKEY),
    (1, 99, sqlite3.SQLITE_CONSTRAINT_FOREIGNKEY),
):
    try:
        Answer.objects.create(attempt_id=attempt, question_id=question)
    except IntegrityError as error:
        assert error.__cause__.sqlite_errorcode == code, error
    else:
        raise AssertionError(f"Django accepted invalid pair ({attempt}, {question})")
assert list(Answer.objects.order_by("id").values_list("attempt_id", "question_id")) == [
    (1, 1), (1, 2), (2, 1)
]
print("PASS: Django fixture metadata, composite unique and both foreign-key constraints")

with connection.schema_editor() as schema:
    for model in (Workshop, SeatHold):
        schema.create_model(model)
workshop = Workshop.objects.create(title="ورشة A", capacity=3)
hold = SeatHold.objects.create(workshop=workshop, label="front", confirmed=None)
try:
    SeatHold.objects.create(workshop=workshop, label="front", confirmed=True)
except IntegrityError as error:
    assert error.__cause__.sqlite_errorcode == sqlite3.SQLITE_CONSTRAINT_UNIQUE
else:
    raise AssertionError("Django accepted duplicate workshop && seat label")
assert SeatHold.objects.get(id=hold.id).confirmed is None
print("PASS: Django workshop metadata and source uniqueness/nullable value")
