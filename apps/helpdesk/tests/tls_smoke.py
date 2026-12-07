"""Exercise configured-mode login behind an ephemeral, loopback-only TLS proxy."""
import http.client
from importlib.metadata import version
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import os
from pathlib import Path
import secrets
import socket
import ssl
import subprocess
import sys
import tempfile
import threading
import time

from playwright.sync_api import expect, sync_playwright

binary = str(Path(sys.argv[1]).resolve(strict=True))
chrome = os.getenv("CHROMIUM")
assert version("playwright") == "1.62.0", "Install the pinned requirements-browser.txt"
subject = "استفسار تجريبي / configured-mode check"

with tempfile.TemporaryDirectory() as scratch:
    scratch = Path(scratch)
    database = scratch / "helpdesk.sqlite3"
    database.touch(mode=0o600)
    env = os.environ.copy()
    for suffix in ("REQUESTER_A_PASSWORD", "REQUESTER_B_PASSWORD", "AGENT_PASSWORD"):
        env.pop("HELPDESK_" + suffix, None)
    env.update(HELPDESK_MODE="configured", HELPDESK_DB_FILE=str(database))
    accounts = {"member-one": ("requester", secrets.token_urlsafe(24)),
                "team-agent": ("agent", secrets.token_urlsafe(24))}
    for name, (role, password) in accounts.items():
        subprocess.run([binary, "create-account", name, role],
                       input=password + "\n", text=True, cwd=scratch, env=env, check=True)
    subprocess.run(
        ["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1",
         "-subj", "/CN=localhost", "-keyout", "key.pem", "-out", "cert.pem"],
        cwd=scratch, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True,
    )
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    upstream = subprocess.Popen([binary, "--listen", f"127.0.0.1:{port}"],
                                cwd=scratch, env=env, stdout=subprocess.DEVNULL)

    class LocalProxy(BaseHTTPRequestHandler):
        def forward(self):
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            try:
                size = int(self.headers.get("Content-Length", "0"))
                body = self.rfile.read(size) if size else None
                headers = {name: value for name, value in self.headers.items()
                           if name.lower() not in {"connection", "transfer-encoding", "accept-encoding"}}
                conn.request(self.command, self.path, body=body, headers=headers)
                response = conn.getresponse()
                content = response.read()
                self.send_response(response.status)
                for name, value in response.getheaders():
                    if name.lower() not in {"connection", "transfer-encoding", "content-length"}:
                        self.send_header(name, value)
                self.send_header("Content-Length", str(len(content)))
                self.end_headers()
                self.wfile.write(content)
            finally:
                conn.close()
        do_GET = do_POST = forward

        def log_message(self, *_):
            pass

    try:
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            if upstream.poll() is not None:
                raise RuntimeError("configured server failed to start")
            with closing(http.client.HTTPConnection("127.0.0.1", port, timeout=2)) as conn:
                try:
                    conn.request("GET", "/login/")
                    with conn.getresponse() as response:
                        assert response.status == 200, response.status
                    break
                except OSError:
                    time.sleep(.1)
        else:
            raise RuntimeError("server start timed out")
        with ThreadingHTTPServer(("127.0.0.1", 0), LocalProxy) as server:
            tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            tls.load_cert_chain(scratch / "cert.pem", scratch / "key.pem")
            server.socket = tls.wrap_socket(server.socket, server_side=True)
            waiter = threading.Thread(target=server.serve_forever, daemon=True)
            waiter.start()
            base = f"https://127.0.0.1:{server.server_address[1]}"
            try:
                with sync_playwright() as w:
                    browser = w.chromium.launch(executable_path=chrome)
                    assert browser.version == "151.0.7922.34", browser.version
                    print(f"Chromium {browser.version}; Playwright {version('playwright')}")
                    def sign_in(name):
                        # Trust is bypassed for this one locally generated test cert, not for deployment.
                        context = browser.new_context(ignore_https_errors=True)
                        page = context.new_page()
                        page.goto(base)
                        page.locator('input[name=username]').fill(name)
                        page.locator('input[name=password]').fill(accounts[name][1])
                        page.get_by_role("button", name="Sign in").click()
                        expect(page.get_by_text(f"Signed in as {name}", exact=False)).to_be_visible()
                        cookie = next(c for c in context.cookies() if c["name"] == "__Host-helpdesk")
                        assert cookie["secure"] and cookie["httpOnly"] and cookie["sameSite"] == "Strict"
                        return page
                    member = sign_in("member-one")
                    member.get_by_label("Subject").fill(subject)
                    member.get_by_label("Details").fill("Fictional text")
                    member.get_by_role("button", name="Submit ticket").click()
                    expect(member.get_by_role("link", name=subject)).to_be_visible()
                    agent = sign_in("team-agent")
                    expect(agent.get_by_role("link", name=subject)).to_be_visible()
                    browser.close()
                    print("PASS configured HTTPS Chromium sign-in, secure cookie and requester/agent flow through loopback proxy")
            finally:
                server.shutdown()
                waiter.join()
    finally:
        upstream.terminate()
        upstream.wait(timeout=10)
