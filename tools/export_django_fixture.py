"""Export schema metadata from the trusted, fictional Django models below.

This script intentionally does not load another Django project's settings or DB.
"""
import argparse
import json

from django.conf import settings

settings.configure(
    SECRET_KEY="fictional-schema-only",
    INSTALLED_APPS=[],
    DATABASES={"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": ":memory:"}},
)
import django

django.setup()
from django.db import models


class Attempt(models.Model):
    id = models.BigAutoField(primary_key=True)

    class Meta:
        app_label = "quiz"
        db_table = "quiz_attempt"


class Question(models.Model):
    id = models.BigAutoField(primary_key=True)

    class Meta:
        app_label = "quiz"
        db_table = "quiz_question"


class Answer(models.Model):
    id = models.BigAutoField(primary_key=True)
    attempt = models.ForeignKey(Attempt, on_delete=models.CASCADE)
    question = models.ForeignKey(Question, on_delete=models.CASCADE)

    class Meta:
        app_label = "quiz"
        db_table = "quiz_answer"
        unique_together = (("attempt", "question"),)


class Workshop(models.Model):
    id = models.AutoField(primary_key=True)
    title = models.TextField(unique=True)
    capacity = models.IntegerField()

    class Meta:
        app_label = "workshop"
        db_table = "workshop_session"


class SeatHold(models.Model):
    id = models.BigAutoField(primary_key=True)
    workshop = models.ForeignKey(Workshop, null=True, on_delete=models.SET_NULL)
    label = models.TextField()
    confirmed = models.BooleanField(null=True)

    class Meta:
        app_label = "workshop"
        db_table = "workshop_seat_hold"
        unique_together = (("workshop", "label"),)


FIXTURES = {"quiz": (Attempt, Question, Answer), "workshop": (Workshop, SeatHold)}


def gather(fixture="quiz"):
    tables = []
    for model in FIXTURES[fixture]:
        opts = model._meta
        fields = []
        for field in opts.local_fields:
            record = {
                "name": field.name,
                "column": field.column,
                "type": field.get_internal_type(),
                "nullable": field.null,
                "primary_key": field.primary_key,
                "unique": field.unique,
            }
            if isinstance(field, models.ForeignKey):
                record["references"] = {
                    "table": field.related_model._meta.db_table,
                    "column": field.target_field.column,
                    "on_delete": field.remote_field.on_delete.__name__,
                    "db_constraint": field.db_constraint,
                }
            fields.append(record)
        tables.append({
            "table": opts.db_table,
            "fields": fields,
            "unique_together": [
                [opts.get_field(name).column for name in group]
                for group in opts.unique_together
            ],
        })
    return {"version": 1, "tables": tables}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixture", choices=FIXTURES, default="quiz")
    print(json.dumps(gather(parser.parse_args().fixture), indent=2))
