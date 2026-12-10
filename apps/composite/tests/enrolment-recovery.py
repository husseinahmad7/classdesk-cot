"""Same-host encrypted recovery of the entire synthetic three-app SQLite database."""
import csv
import hashlib
import importlib
import io
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import tempfile

enrol = importlib.import_module("enrolment-upgrade")
cot = enrol.composite
WRAPPER = Path(__file__).resolve().parents[2] / "helpdesk/scripts/encrypted_backup.py"
AFTER = "بعد النسخة / Not in backup"
RESTORED = "طلب جديد بعد الاستعادة / After recovery"
SECOND_STUDENT = "ريم / Reem"


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def transport(binary, *args, cwd, allow_failure=False):
    result = subprocess.run(
        [sys.executable, WRAPPER, binary, *args], cwd=cwd, text=True,
        capture_output=True, timeout=60,
        env=os.environ | {"COT_COMBINED_SYNTHETIC_RECOVERY": "1"},
    )
    if allow_failure:
        assert result.returncode != 0
    else:
        assert result.returncode == 0, (result.stdout, result.stderr)
    return result.stdout.strip()


def db_state(directory):
    return (
        cot.schema_fingerprint(directory),
        cot.versioned_state(directory, True),
        enrol.state(directory, True),
    )


def verify_apps(base, old_ticket, reader_ticket, expected_note, expected_reviewer):
    operator, viewer, requester, unrelated, _ = cot.access_checks(base)
    assert cot.counts(viewer)["students"] == 1
    _, students = cot.create_school_routes(operator, existing_class=1)
    assert cot.OLD_STUDENT in operator.request(students)[0]
    assert SECOND_STUDENT not in operator.request(students)[0]
    assert cot.OLD_BODY in requester.request(old_ticket)[0]
    unrelated.request(old_ticket, expected=404)
    requester.request(reader_ticket, expected=404)
    requester.request(enrol.BASE + "export/", {"csrf": ""}, expected=401)
    learner = enrol.login(base, enrol.APP)
    learner.request(enrol.BASE + "export/", {"csrf": ""}, expected=403)
    reviewer = enrol.login(base, enrol.REVIEWER)
    text, _ = reviewer.form(enrol.BASE, enrol.BASE + "export/", {})
    rows = list(csv.DictReader(io.StringIO(text.removeprefix("\ufeff"))))
    assert [(r["note"], r["status"], r["approved_by"]) for r in rows] == [
        (expected_note, "Approved", expected_reviewer),
    ]
    assert "Online / عن بُعد" in learner.request(enrol.BASE)[0]
    assert reviewer.request(cot.DESK)[1] == cot.DESK + "login/"
    return learner, requester


def prove(binary, backup_binary):
    for command in ("age", "age-keygen"):
        if not shutil.which(command):
            raise SystemExit(f"{command} is required for the encrypted recovery proof")
    print(subprocess.check_output(["age", "--version"], text=True).strip())
    with tempfile.TemporaryDirectory(prefix="cot-combined-recovery-") as folder:
        root = Path(folder).resolve()
        source, receiver = (root / "source"), (root / "receiver")
        source.mkdir(mode=0o700)
        receiver.mkdir(mode=0o700)
        identity = receiver / "recovery.agekey"
        subprocess.run(["age-keygen", "-o", identity], check=True, capture_output=True, timeout=10)
        identity.chmod(0o600)
        recipient = subprocess.check_output(["age-keygen", "-y", identity], text=True).strip()
        original, restored = source / cot.WORKING_DB, receiver / cot.WORKING_DB
        encrypted, transfer = source / "backup.age", receiver / "backup.age"

        with cot.serve(binary, source, bootstrap=True) as base:
            op, _, requester, unrelated, agent = cot.access_checks(base)
            _, students = cot.create_school_routes(op)
            with cot.read_db(source) as db:
                class_id, = db.execute("SELECT id FROM classdesk__school_class").fetchone()
            assert class_id == 1
            cot.create_student(op, students, class_id, cot.OLD_STUDENT)
            old_ticket = requester.ticket(cot.OLD_TICKET, cot.OLD_BODY, cot.CATEGORY)
            reader_ticket = unrelated.ticket(cot.OTHER_TICKET, "Independent")
            agent.form(old_ticket, old_ticket + "transition/", {"status": "in_progress"})
            source_learner = enrol.login(base, enrol.APP)
            reviewer = enrol.login(base, enrol.REVIEWER)
            enrol.application(source_learner, enrol.NOTE, "online")
            reviewer.form(enrol.BASE, enrol.BASE + "approve/", {})
            before = db_state(source)
            assert before[2][0][1:] == (enrol.APP, enrol.NOTE, enrol.REVIEWER, "online")

            # Snapshot while the runtime is live. The sender gets only a public recipient.
            receipt = transport(backup_binary, "seal", original, recipient, encrypted, cwd=source)
            assert digest(encrypted) == receipt and stat.S_IMODE(encrypted.stat().st_mode) == 0o600
            assert db_state(source) == before, "Sealing changed the live database"
            shutil.copyfile(encrypted, transfer)
            transfer.chmod(0o600)
            assert transfer.read_bytes().startswith(b"age-encryption.org/v1\n")

            # Source diverges after backup so a copied live DB cannot pass recovery.
            enrol.application(source_learner, AFTER, "in_person")
            requester.ticket(cot.NEW_TICKET, AFTER, cot.CATEGORY)
            cot.create_student(op, students, class_id, SECOND_STUDENT)
            after = db_state(source)
            assert after != before
        original_hash = digest(original)

        # Receiver has no database before native restore and never reads the source DB.
        assert not restored.exists()
        transport(backup_binary, "recover", transfer, identity, receipt, restored, cwd=receiver)
        assert stat.S_IMODE(restored.stat().st_mode) == 0o600
        assert db_state(receiver) == before
        transport(backup_binary, "recover", transfer, identity, receipt, restored, cwd=receiver,
                  allow_failure=True)
        assert db_state(receiver) == before, "A second restore altered the destination"

        with cot.serve(binary, receiver, bootstrap=False) as base:
            source_learner.base = base
            assert source_learner.request(enrol.BASE)[1] == enrol.BASE + "login/"
            learner, requester = verify_apps(base, old_ticket, reader_ticket, enrol.NOTE, enrol.REVIEWER)
            assert AFTER not in learner.request(enrol.BASE)[0]
            assert cot.NEW_TICKET not in requester.request(cot.DESK)[0]
            enrol.application(learner, RESTORED, "in_person")
            restored_ticket = requester.ticket("After restore", RESTORED, cot.CATEGORY)

        with cot.serve(binary, receiver, bootstrap=False) as base:
            op, viewer, requester, unrelated, _ = cot.access_checks(base)
            assert cot.counts(viewer)["students"] == 1
            _, students = cot.create_school_routes(op, existing_class=class_id)
            assert cot.OLD_STUDENT in op.request(students)[0]
            assert SECOND_STUDENT not in op.request(students)[0]
            assert RESTORED in requester.request(restored_ticket)[0]
            unrelated.request(restored_ticket, expected=404)
            assert RESTORED in enrol.login(base, enrol.APP).request(enrol.BASE)[0]
        recovered_rows = enrol.state(receiver, True)
        assert recovered_rows[0] == before[2][0]
        assert recovered_rows[1][1:] == (enrol.APP, RESTORED, None, "in_person")
        assert db_state(source) == after
        assert digest(original) == original_hash
        assert digest(transfer) == receipt == digest(encrypted)
    print("PASS live encrypted snapshot restored into a separate absent destination on the same host")
    print("PASS exact decision, role, and sibling state restored; later source writes excluded")
    print("PASS restart without bootstrap secrets, permission checks, new writes and immutable source")


if __name__ == "__main__":
    prove(*(Path(arg).resolve(strict=True) for arg in sys.argv[1:]))
