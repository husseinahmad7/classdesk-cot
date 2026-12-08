"""Synthetic loopback HTTPS and native SQLite online snapshot/restore proof."""
import contextlib
import hashlib
import http.client
from http.cookiejar import CookieJar
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import os
import shutil
from pathlib import Path
import re
import secrets
import socket
import sqlite3
import ssl
import stat
import subprocess
import sys
import tempfile
import threading
import time
from urllib.parse import urlencode
from urllib.error import HTTPError
from urllib.request import HTTPSHandler, HTTPCookieProcessor, ProxyHandler, Request, build_opener

if len(sys.argv) not in (2, 3) or (len(sys.argv) == 3 and sys.argv[2] != "--encrypted"):
    raise SystemExit("usage: backup_restore.py BINARY [--encrypted]")
binary = str(Path(sys.argv[1]).resolve(strict=True))
encrypted = len(sys.argv) == 3
wrapper = Path(__file__).resolve().parent.parent / "scripts" / "encrypted_backup.py"
source_a = "استفسار من المصدر / Before snapshot"
source_b = "تذكرة بعد النسخ / After snapshot"
restored_c = "تذكرة الاستعادة / Restored write"
subject_d = "صفحة موجودة في سجل WAL / Held WAL frame"
credentials = {
    "first-user": ("requester", secrets.token_urlsafe(24)),
    "second-user": ("requester", secrets.token_urlsafe(24)),
    "team-agent": ("agent", secrets.token_urlsafe(24)),
}
env_base = {k: v for k, v in os.environ.items() if not k.startswith("HELPDESK_")}


def config(path):
    return env_base | {"HELPDESK_MODE": "configured", "HELPDESK_DB_FILE": str(path)}


def command(path, *args, password=None, success=True):
    out = subprocess.run(
        [binary, *map(str, args)], env=config(path), cwd=path.parent,
        input=None if password is None else password + "\n", text=True,
        capture_output=True, timeout=30,
    )
    assert (out.returncode == 0) == success, (args, out.stdout, out.stderr)
    return out.stdout if success else out.stderr


@contextlib.contextmanager
def server(path):
    with socket.socket() as fd:
        fd.bind(("127.0.0.1", 0))
        port = fd.getsockname()[1]
    with subprocess.Popen(
        [binary, "--listen", f"127.0.0.1:{port}"], env=config(path), cwd=path.parent,
        stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True,
    ) as process:
        try:
            deadline = time.monotonic() + 40
            while time.monotonic() < deadline:
                if process.poll() is not None:
                    raise RuntimeError(process.stderr.read())
                try:
                    with socket.create_connection(("127.0.0.1", port), timeout=.5):
                        break
                except OSError:
                    time.sleep(.1)
            else:
                raise RuntimeError("loopback server did not become ready")
            yield port
        finally:
            if process.poll() is None:
                process.terminate()
                process.wait(timeout=10)


class LocalProxy(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def forward(self):
        upstream = http.client.HTTPConnection("127.0.0.1", self.server.upstream_port, timeout=8)
        try:
            length = int(self.headers.get("Content-Length", "0"))
            headers = {key: value for key, value in self.headers.items()
                       if key.lower() not in {"connection", "transfer-encoding", "accept-encoding"}}
            upstream.request(self.command, self.path, body=self.rfile.read(length) if length else None, headers=headers)
            response = upstream.getresponse()
            payload = response.read()
            self.send_response(response.status)
            for key, value in response.getheaders():
                if key.lower() not in {"connection", "transfer-encoding", "content-length"}:
                    self.send_header(key, value)
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
        finally:
            upstream.close()

    do_GET = do_POST = forward


@contextlib.contextmanager
def tls_proxy(root):
    pem, key = root / "cert.pem", root / "key.pem"
    subprocess.run(
        ["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1",
         "-subj", "/CN=127.0.0.1", "-addext", "subjectAltName=IP:127.0.0.1",
         "-keyout", str(key), "-out", str(pem)], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(pem, key)
    client_context = ssl.create_default_context(cafile=pem)
    with ThreadingHTTPServer(("127.0.0.1", 0), LocalProxy) as proxy:
        proxy.socket = context.wrap_socket(proxy.socket, server_side=True)
        thread = threading.Thread(target=proxy.serve_forever, daemon=True)
        thread.start()
        try:
            yield proxy, f"https://127.0.0.1:{proxy.server_port}", client_context
        finally:
            proxy.shutdown()
            thread.join()


class Client:
    def __init__(self, base, tls):
        self.base = base
        self.cookies = CookieJar()
        self.opener = build_opener(ProxyHandler({}), HTTPSHandler(context=tls), HTTPCookieProcessor(self.cookies))

    def request(self, path, data=None, status=200):
        req = Request(self.base + path, data=urlencode(data).encode() if data is not None else None)
        try:
            response = self.opener.open(req, timeout=8)
        except HTTPError as error:
            response = error
        with response:
            page = response.read().decode()
            assert response.status == status, (status, response.status, page[:300])
            return page, response.url

    def csrf(self, path="/"):
        return re.search(r'name="csrf" value="([0-9a-f]{64})"', self.request(path)[0])[1]

    def login(self, who):
        self.request("/login/", {"csrf": self.csrf("/login/"), "username": who, "password": credentials[who][1]})
        assert f"Signed in as {who}" in self.request("/")[0]
        return self

    def create(self, subject, category="الدعم / Support"):
        page, _ = self.request("/tickets/new/", {
            "subject": subject, "body": "نص تجريبي / Synthetic detail", "category": category, "csrf": self.csrf()
        })
        return int(re.search(r'href="/tickets/(\d+)/" dir="auto">' + re.escape(subject) + "</a>", page)[1])

    def transition(self, identifier, state, status=200):
        self.request(f"/tickets/{identifier}/transition/", {"csrf": self.csrf(), "status": state}, status)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def snapshot(path):
    with contextlib.closing(sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True)) as db:
        assert db.execute("PRAGMA integrity_check").fetchall() == [("ok",)]
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []
        return {
            "tickets": db.execute("SELECT id,owner,subject,body,status,category FROM helpdesk_tickets ORDER BY id").fetchall(),
            "roles": db.execute("SELECT id,username,is_agent FROM helpdesk_roles ORDER BY id").fetchall(),
            "migrations": db.execute("SELECT app,name FROM cot__migrations ORDER BY id").fetchall(),
            "columns": db.execute("PRAGMA table_info(helpdesk_tickets)").fetchall(),
        }


with tempfile.TemporaryDirectory(prefix="cot-snapshot-") as output:
    root = Path(output)
    source = root / "source.sqlite3"
    backup = root / "backup.sqlite3"
    restored = root / "restored.sqlite3"
    if encrypted:
        sender, receiver = root / "sender", root / "receiver"
        sender.mkdir(mode=0o700)
        receiver.mkdir(mode=0o700)
        identity = receiver / "identity.txt"
        subprocess.run(["age-keygen", "-o", identity], check=True, capture_output=True)
        assert stat.S_IMODE(identity.stat().st_mode) == 0o600
        recipient = subprocess.check_output(["age-keygen", "-y", identity], text=True).strip()
        sealed = sender / "sealed.age"
        transferred = receiver / "transferred.age"
        restored = receiver / "restored.sqlite3"
        proof_env = {k: v for k, v in env_base.items() if k not in {"AGE_IDENTITIES", "AGE_RECIPIENTS"}}

        def transport(directory, *args, success=True):
            out = subprocess.run(
                [sys.executable, wrapper, binary, *args], env=proof_env, cwd=directory,
                capture_output=True, text=True, timeout=40,
            )
            assert (out.returncode == 0) == success, (args[0], out.stdout, out.stderr)
            return out.stdout.strip() if success else out.stderr

    source.touch(mode=0o600)
    for username, (role, password) in credentials.items():
        command(source, "create-account", username, role, password=password)
    baseline_engine = command(source, "database-report").strip()
    assert "journal_mode=delete" in baseline_engine and "foreign_keys=1" in baseline_engine, baseline_engine

    with tls_proxy(root) as (proxy, base, tls):
        with server(source) as port:
            proxy.upstream_port = port
            a = Client(base, tls).login("first-user")
            b = Client(base, tls).login("second-user")
            agent = Client(base, tls).login("team-agent")
            a_id = a.create(source_a)
            agent.transition(a_id, "in_progress")
            first = snapshot(source)
            assert [(r[0], r[2], r[4]) for r in first["tickets"]] == [(a_id, source_a, "in_progress")]
            assert ("helpdesk", "m_0002_category") in first["migrations"]
            command(source, "backup-db", backup)
            assert snapshot(source) == first and snapshot(backup) == first
            assert stat.S_IMODE(backup.stat().st_mode) == 0o600
            backup_hash = digest(backup)
            if encrypted:
                sealed_digest = transport(sender, "seal", source, recipient, sealed)
                assert re.fullmatch(r"[0-9a-f]{64}", sealed_digest)
                assert sorted(p.name for p in sender.iterdir()) == ["sealed.age"]
                assert stat.S_IMODE(sealed.stat().st_mode) == 0o600
                assert sealed.read_bytes().startswith(b"age-encryption.org/v1\n")
                transport(sender, "seal", source, recipient, sealed, success=False)
                assert digest(sealed) == sealed_digest
            command(source, "backup-db", source, success=False)
            command(source, "backup-db", backup, success=False)
            b_id = b.create(source_b)
            both = snapshot(source)
            assert [r[2] for r in both["tickets"]] == [source_a, source_b]
            old_cookie = next(c.value for c in a.cookies if c.name == "__Host-helpdesk")

            external = root / "not-private"
            external.mkdir(mode=0o755)
            command(source, "backup-db", external / "blocked.sqlite3", success=False)
            command(source, "backup-db", root / "does-not-exist" / "blocked.sqlite3", success=False)
            assert not list(external.iterdir())
            symlink_target = root / "dangling.sqlite3"
            symlink_target.symlink_to(root / "must-not-be-created.sqlite3")
            command(source, "backup-db", symlink_target, success=False)
            assert symlink_target.is_symlink() and not symlink_target.exists()

        if encrypted:
            # This is a same-host simulation; the source server is stopped and
            # the recovery subprocess is given only the receiver copy + receipt.
            shutil.copyfile(sealed, transferred)
            transferred.chmod(0o600)
            assert digest(transferred) == sealed_digest
            altered = receiver / "altered.age"
            content = bytearray(transferred.read_bytes())
            content[-1] ^= 1
            altered.write_bytes(content)
            recovery_args = ("recover", altered, identity)
            assert "digest does not match" in transport(
                receiver, *recovery_args, sealed_digest, restored, success=False)
            assert not restored.exists()
            # Even when the digest matches the modified file, age authentication
            # fails and the native restore does not publish a destination.
            assert "recovery subprocess failed" in transport(
                receiver, *recovery_args, digest(altered), restored, success=False)
            assert not restored.exists()
            occupied = receiver / "occupied.sqlite3"
            occupied.write_bytes(b"existing operator file")
            transport(receiver, "recover", transferred, identity, sealed_digest, occupied, success=False)
            assert occupied.read_bytes() == b"existing operator file"
            recovery_start = time.monotonic()
            transport(receiver, "recover", transferred, identity, sealed_digest, restored)
            assert not list(receiver.glob("cot-unseal-*"))
            assert digest(transferred) == sealed_digest
        else:
            command(backup, "restore-db", restored)
        assert snapshot(restored) == first and digest(backup) == backup_hash
        command(backup, "restore-db", restored, success=False)
        with server(restored) as port:
            proxy.upstream_port = port
            # Reuse the same HTTPS origin and cookie jar from the running source.
            assert any(c.value == old_cookie for c in a.cookies)
            assert a.request("/")[1].endswith("/login/"), "source session accepted by restored app"
            a.login("first-user")
            b.login("second-user")
            agent.login("team-agent")
            assert source_a in a.request("/")[0] and source_b not in agent.request("/")[0]
            assert "in_progress" in a.request(f"/tickets/{a_id}/")[0]
            b.request(f"/tickets/{a_id}/", status=404)
            a.transition(a_id, "resolved", status=403)
            agent.transition(a_id, "resolved")
            c_id = b.create(restored_c)
            if encrypted:
                healthy_elapsed = time.monotonic() - recovery_start
            assert c_id != a_id
            a.request(f"/tickets/{c_id}/", status=404)
            after = snapshot(restored)

        with server(restored) as port:
            proxy.upstream_port = port
            b.login("second-user")
            assert restored_c in b.request("/")[0]
            assert snapshot(restored) == after
        assert snapshot(source) == both and snapshot(backup) == first
        assert digest(backup) == backup_hash

        # Use a copy of the valid sealed backup to exercise foreign-key failure.
        invalid = root / "invalid.sqlite3"
        invalid.write_bytes(backup.read_bytes())
        with contextlib.closing(sqlite3.connect(invalid)) as db:
            db.execute("PRAGMA foreign_keys=OFF")
            db.execute("UPDATE helpdesk_tickets SET owner=999999")
            db.commit()
        invalid_hash = digest(invalid)
        rejected = root / "must-not-be-restored.sqlite3"
        assert "foreign-key check failed" in command(invalid, "restore-db", rejected, success=False)
        command(invalid, "backup-db", rejected, success=False)
        assert not rejected.exists() and digest(invalid) == invalid_hash
        junk = root / "junk.sqlite3"
        junk.write_bytes(b"not SQLite")
        command(junk, "restore-db", rejected, success=False)
        assert not rejected.exists()
        assert not list(root.glob(".helpdesk-snapshot-*")), "failed command left a staging directory"

        # Persist WAL mode, then hold an old read transaction so the next
        # committed ticket cannot be checkpointed out of the WAL before snapshot.
        with contextlib.closing(sqlite3.connect(source)) as db:
            assert db.execute("PRAGMA journal_mode=WAL").fetchone() == ("wal",)
        with server(source) as port, contextlib.closing(sqlite3.connect(source)) as reader:
            proxy.upstream_port = port
            reader.execute("BEGIN")
            assert reader.execute("SELECT COUNT(*) FROM helpdesk_tickets").fetchone() == (2,)
            b.login("second-user")
            d_id = b.create(subject_d)
            wal = source.with_name(source.name + "-wal")
            assert wal.stat().st_size > 32
            assert reader.execute("SELECT COUNT(*) FROM helpdesk_tickets").fetchone() == (2,)
            wal_backup = root / "online-wal-backup.sqlite3"
            wal_engine = command(source, "database-report").strip()
            assert "journal_mode=wal" in wal_engine, wal_engine
            command(source, "backup-db", wal_backup)
            assert snapshot(wal_backup)["tickets"][-1][0:3:2] == (d_id, subject_d)
            reader.rollback()
    assert digest(backup) == backup_hash
    print(f"Engine (app connection): {baseline_engine}")
    print(f"Engine (WAL): {wal_engine}")
    print("PASS: live snapshot before B; restored A and not B; requester and agent checks; old session requires re-login; created C and restarted; source and backup retained")
    if encrypted:
        version = subprocess.check_output(["age", "--version"], text=True).strip()
        print(f"PASS: age {version} sealed transport; digest and AEAD tamper rejected; existing destinations preserved")
        print(f"Measured recovery through first ticket write on the same host: {healthy_elapsed:.3f}s")
    print("PASS: private staging, same path/collision/dangling symlink refused, invalid restore withheld, verified WAL ticket captured under held reader")
