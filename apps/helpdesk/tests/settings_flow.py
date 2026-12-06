"""Fail-closed startup and local, out-of-band provisioning tests."""
import contextlib
import http.client
import os
import secrets
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
from pathlib import Path

binary = Path(sys.argv[1]).resolve()
base_env = {key: value for key, value in os.environ.items() if not key.startswith("HELPDESK_")}
password = secrets.token_urlsafe(24)


def command(cwd, env, args, expected=None):
    result = subprocess.run(
        [binary, *args], env=base_env | env, cwd=cwd, input=password + "\n",
        capture_output=True, text=True, timeout=20
    )
    if expected is None:
        assert result.returncode == 0, result.stderr
    else:
        assert result.returncode != 0 and expected in result.stderr, (result.stdout, result.stderr)
    assert password not in result.stdout + result.stderr


def assert_cookie(cwd, env, secure):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    with subprocess.Popen(
        [binary, "--listen", f"127.0.0.1:{port}"], cwd=cwd, env=base_env | env,
        stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True,
    ) as proc:
        try:
            deadline = time.monotonic() + 30
            while time.monotonic() < deadline:
                if proc.poll() is not None:
                    raise AssertionError(proc.stderr.read())
                connection = http.client.HTTPConnection("127.0.0.1", port, timeout=3)
                try:
                    connection.request("GET", "/login/")
                    response = connection.getresponse()
                    cookie = response.getheader("Set-Cookie")
                    assert response.status == 200, response.read()
                    assert cookie
                    assert ("; Secure" in cookie) == secure, cookie
                    assert ("__Host-helpdesk=" if secure else "helpdesk_demo=") in cookie, cookie
                    assert "HttpOnly" in cookie and "SameSite=Strict" in cookie, cookie
                    return
                except OSError:
                    time.sleep(0.1)
                finally:
                    connection.close()
            raise AssertionError("local server did not start")
        finally:
            if proc.poll() is None:
                proc.terminate()
                proc.wait(timeout=10)


with tempfile.TemporaryDirectory() as cwd:
    demo = {"HELPDESK_MODE": "demo"}
    checked = {"HELPDESK_MODE": "configured"}
    db = Path(cwd) / "explicit.sqlite3"
    command(cwd, {}, ["check"], "Set HELPDESK_MODE explicitly")
    command(cwd, {"HELPDESK_MODE": "prod"}, ["check"], "Set HELPDESK_MODE explicitly")
    command(cwd, checked, ["check"], "requires HELPDESK_DB_FILE")
    command(cwd, checked | {"HELPDESK_DB_FILE": "db.sqlite"}, ["check"], "absolute, normalized")
    command(cwd, checked | {"HELPDESK_DB_FILE": str(db) + "?mode=rwc"}, ["check"], "absolute, normalized")
    checked["HELPDESK_DB_FILE"] = str(db)
    command(cwd, checked, ["check"], "file must already exist")
    assert not db.exists() and not (Path(cwd) / "helpdesk.sqlite3").exists()

    db.touch(mode=0o600)
    command(cwd, checked | {"HELPDESK_AGENT_PASSWORD": ""}, ["check"], "Demo password variables are forbidden")
    command(cwd, checked, ["check"])
    assert_cookie(cwd, checked, secure=True)
    with contextlib.closing(sqlite3.connect(db)) as conn:
        assert conn.execute("SELECT * FROM helpdesk_roles").fetchall() == []
    command(cwd, checked, ["create-account", "agent", "agent"], "non-demo username")
    command(cwd, checked, ["create-account", "operator-1", "agent"])
    command(cwd, checked, ["create-account", "requester-1", "requester"])
    command(cwd, checked, ["create-account", "requester-1", "agent"], "unique constraint")
    with contextlib.closing(sqlite3.connect(db)) as conn:
        assert conn.execute("SELECT username,is_agent FROM helpdesk_roles ORDER BY id").fetchall() == [
            ("operator-1", 1), ("requester-1", 0)
        ]
    assert_cookie(cwd, checked, secure=True)
    assert not (Path(cwd) / "helpdesk.sqlite3").exists()
    command(cwd, demo | {"HELPDESK_DB_FILE": str(db)}, ["--listen", "127.0.0.1:0"], "Demo mode refuses a database")

    offline_db = Path(cwd) / "offline-provision.sqlite3"
    offline_db.touch(mode=0o600)
    command(cwd, checked | {"HELPDESK_DB_FILE": str(offline_db)}, [
        "create-account", "provisioned-offline", "requester"
    ])
    with contextlib.closing(sqlite3.connect(offline_db)) as conn:
        assert conn.execute("SELECT username,is_agent FROM helpdesk_roles").fetchall() == [
            ("provisioned-offline", 0)
        ]

    demo_db = Path(cwd) / "helpdesk.sqlite3"
    assert_cookie(cwd, demo | {"HELPDESK_AGENT_PASSWORD": password}, secure=False)
    command(cwd, checked | {"HELPDESK_DB_FILE": str(demo_db)}, ["--listen", "127.0.0.1:0"], "Configured mode refuses a database")
    command(cwd, demo, ["create-account", "operator-2", "agent"], "requires configured mode")
    assert_cookie(cwd, demo, secure=False)
print("PASS: configuration validation, absolute DB selection, distinct cookie policies, offline account provisioning, no cross-mode DB reuse with existing accounts")
