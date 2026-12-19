"""Starts the real panel (python server.py) with a temporary data folder and config on a free port, and checks it
serves the page, takes the PIN, answers an order, keeps a shutdown waiting for a yes and refuses a foreign Host.

It runs the whole program, so it is slower than the rest (a few seconds) and only runs on Windows. Without the voice
models or LM Studio it still starts: those parts report themselves as missing, which is what the check expects."""
import http.client
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.parse

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from sereno import config  # noqa: E402


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@unittest.skipUnless(sys.platform == "win32", "the panel drives Windows")
class StartupTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.mkdtemp(prefix="sereno-arranque-")
        cls.port = free_port()
        cfg = {"port": cls.port, "pin": "246810", "tokens": [], "actions": config.DEFAULT_ACTIONS,
               "version": config.CONFIG_VERSION, "allowed_ips": [], "claude": False, "voice": False}
        with open(os.path.join(cls.dir, "panel-config.json"), "w", encoding="utf-8") as f:
            json.dump(cfg, f)
        env = dict(os.environ, SERENO_DATA=os.path.join(cls.dir, "data"),
                   SERENO_CONFIG=os.path.join(cls.dir, "panel-config.json"), PYTHONIOENCODING="utf-8")
        cls.proc = subprocess.Popen([sys.executable, os.path.join(ROOT, "server.py")], cwd=ROOT, env=env,
                                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        deadline = time.time() + 30
        while time.time() < deadline:
            try:
                if cls.request("GET", "/")[0] == 200:
                    return
            except OSError:
                time.sleep(0.2)
        cls.tearDownClass()
        raise AssertionError("el panel no arrancó en 30 s")

    @classmethod
    def tearDownClass(cls):
        cls.proc.kill()
        cls.proc.wait(timeout=10)
        cls.proc.stdout.close()
        shutil.rmtree(cls.dir, ignore_errors=True)

    @classmethod
    def request(cls, method, path, form=None, headers=None):
        conn = http.client.HTTPConnection("127.0.0.1", cls.port, timeout=15)
        body = urllib.parse.urlencode(form).encode() if form is not None else None
        hdrs = dict(headers or {})
        if body is not None:
            hdrs.update({"X-Panel": "1", "Content-Type": "application/x-www-form-urlencoded"})
        conn.request(method, path, body=body, headers=hdrs)
        resp = conn.getresponse()
        data = resp.read()
        conn.close()
        return resp.status, data, resp.getheader("Set-Cookie")

    def login(self):
        status, _, cookie = self.request("POST", "/api/login", {"pin": "246810"})
        self.assertEqual(status, 200)
        return {"Cookie": cookie.split(";")[0]}

    def test_page_and_api(self):
        self.assertEqual(self.request("GET", "/api/state")[0], 401)
        self.assertEqual(self.request("POST", "/api/login", {"pin": "000000"})[0], 401)
        cookie = self.login()
        status, data, _ = self.request("GET", "/api/state", headers=cookie)
        self.assertEqual(status, 200)
        self.assertIn("cpu", json.loads(data))

    def test_an_order_and_a_shutdown_that_waits(self):
        cookie = self.login()
        reply = json.loads(self.request("POST", "/api/ask", {"text": "qué hora es"}, cookie)[1])
        self.assertTrue(reply["reply"].startswith("Son las"))
        reply = json.loads(self.request("POST", "/api/ask", {"text": "apaga el pc en una hora"}, cookie)[1])
        self.assertIn("confirm", reply)  # never confirmed here: it would really shut the PC down

    def test_foreign_host_and_link_pages(self):
        self.assertEqual(self.request("GET", "/", headers={"Host": "evil.example"})[0], 421)
        self.assertEqual(self.request("GET", "/google")[0], 200)
        self.assertEqual(self.request("GET", "/spotify")[0], 200)


if __name__ == "__main__":
    unittest.main()
