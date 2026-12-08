#!/usr/bin/env python3
"""On-demand age transport for the Cot help-desk preview. Keep identities local."""
import argparse
import hashlib
import os
from pathlib import Path
import re
import stat
import subprocess
import tempfile


def sha256(stream, capture=None):
    digest = hashlib.sha256()
    for chunk in iter(lambda: stream.read(1024 * 1024), b""):
        digest.update(chunk)
        if capture is not None:
            capture.write(chunk)
    return digest.hexdigest()


def destination(raw):
    path = Path(raw)
    if not path.is_absolute() or ".." in path.parts or not path.name:
        raise ValueError("destination must be a normalized absolute file path")
    if path.parent.resolve(strict=True) != path.parent:
        raise ValueError("destination directory must not use a symlink")
    info = path.parent.stat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.geteuid() or info.st_mode & 0o077:
        raise ValueError("destination requires an owner-only directory")
    if os.path.lexists(path):
        raise FileExistsError("destination already exists")
    return path


def native(binary, database, task, output):
    env = {k: v for k, v in os.environ.items() if not k.startswith("HELPDESK_")}
    env.update(HELPDESK_MODE="configured", HELPDESK_DB_FILE=str(database))
    subprocess.run([binary, task, output], env=env, check=True, stdout=subprocess.DEVNULL)


def sync_directory(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def seal(binary, source, recipient, output):
    final = destination(output)
    with tempfile.TemporaryDirectory(prefix="cot-seal-", dir=final.parent) as tmp:
        snapshot = Path(tmp) / "snapshot.sqlite3"
        cipher = Path(tmp) / "snapshot.age"
        native(binary, source, "backup-db", snapshot)
        # A fresh private file is used; age's -o is not a no-overwrite operation.
        with cipher.open("xb") as fp:
            os.fchmod(fp.fileno(), 0o600)
            subprocess.run(["age", "-r", recipient, snapshot], check=True, stdout=fp)
            fp.flush()
            os.fsync(fp.fileno())
        with cipher.open("rb") as fp:
            fingerprint = sha256(fp)
        os.link(cipher, final)
        try:
            sync_directory(final.parent)
        except OSError as error:
            raise ValueError("encrypted output exists but directory sync failed; inspect before retrying") from error
    return fingerprint


def recover(binary, encrypted, identity, fingerprint, output):
    final = destination(output)
    if not re.fullmatch(r"[0-9a-f]{64}", fingerprint):
        raise ValueError("expected a lowercase SHA-256 from the trusted receipt")
    with tempfile.TemporaryDirectory(prefix="cot-unseal-", dir=final.parent) as tmp:
        snapshot = Path(tmp) / "snapshot.sqlite3"
        captured = Path(tmp) / "ciphertext.age"
        fd = os.open(encrypted, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as incoming:
            if not stat.S_ISREG(os.fstat(incoming.fileno()).st_mode):
                raise ValueError("ciphertext must be a regular file")
            with captured.open("xb+") as sealed:
                os.fchmod(sealed.fileno(), 0o600)
                if sha256(incoming, capture=sealed) != fingerprint:
                    raise ValueError("ciphertext digest does not match the trusted receipt")
                sealed.seek(0)
                with snapshot.open("xb") as clear:
                    os.fchmod(clear.fileno(), 0o600)
                    # Authenticate precisely the captured bytes before native restore.
                    subprocess.run(["age", "-d", "-i", identity], check=True, stdin=sealed, stdout=clear)
        native(binary, snapshot, "restore-db", final)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=lambda path: Path(path).resolve(strict=True))
    sub = parser.add_subparsers(dest="operation", required=True)
    enc = sub.add_parser("seal")
    enc.add_argument("source", type=Path)
    enc.add_argument("recipient")
    enc.add_argument("output")
    dec = sub.add_parser("recover")
    dec.add_argument("ciphertext")
    dec.add_argument("identity")
    dec.add_argument("sha256")
    dec.add_argument("output")
    args = parser.parse_args()
    try:
        if args.operation == "seal":
            print(seal(args.binary, args.source, args.recipient, args.output))
        else:
            recover(args.binary, args.ciphertext, args.identity, args.sha256, args.output)
    except subprocess.CalledProcessError as error:
        parser.exit(1, f"recovery subprocess failed (exit {error.returncode}); inspect any final path before retrying\n")
    except (OSError, ValueError) as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    main()

