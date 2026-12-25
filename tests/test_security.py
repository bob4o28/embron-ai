"""Who gets in, and what they can reach: the laptop app and the PC worker, each started on a spare port.

    python3 tests/test_security.py     Python 3 only, no other packages, no LM Studio
"""
import http.client, json, os, socket, subprocess, sys, tempfile, time, unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOKEN = "test-only-0123456789abcdef"


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def call(port, method, path, body=None, headers=None, raw=None):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    data = raw if raw is not None else json.dumps(body).encode() if body is not None else None
    c.request(method, path, data, {"Content-Type": "application/json", **(headers or {})})
    r = c.getresponse()
    out = r.read()
    c.close()
    return r.status, out, r.headers


def wait(port):
    for _ in range(80):
        try:
            socket.create_connection(("127.0.0.1", port), 1).close()
            return
        except OSError:
            time.sleep(0.1)
    raise RuntimeError("did not start")


class App(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.port, d = free_port(), cls.tmp.name
        conf = os.path.join(d, "embron.conf")
        with open(conf, "w") as f:
            f.write(f'EMBRON_PORT={cls.port}\nDATA_DIR="{d}/data"\nPUBLIC_URL="https://box.example-net.ts.net:8443"\nNTFY_URL=""\n')
        cls.p = subprocess.Popen([sys.executable, "-B", os.path.join(ROOT, "laptop", "embron.py"), "--conf", conf],
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env={**os.environ, "EMBRON_VOICE": os.path.join(d, "none")})
        wait(cls.port)
        os.makedirs(os.path.join(d, "data", "jobs", "7"))
        for n in ("x.svg", "x.html"):
            with open(os.path.join(d, "data", "jobs", "7", n), "w") as f:
                f.write("<svg/>")
        with open(os.path.join(d, "data", "secret.txt"), "w") as f:
            f.write("secret")

    @classmethod
    def tearDownClass(cls):
        cls.p.terminate()
        cls.p.wait()
        cls.tmp.cleanup()

    def code(self, *a, **k):
        return call(self.port, *a, **k)[0]

    def test_normal_use(self):
        self.assertEqual(self.code("GET", "/"), 200)
        self.assertEqual(self.code("GET", "/api/status"), 200)
        self.assertEqual(self.code("GET", "/api/status", headers={"Host": "box.example-net.ts.net:8443", "X-Forwarded-For": "100.99.1.2"}), 200)
        self.assertEqual(self.code("POST", "/api/command", {"text": "remember a test"}), 200)
        same = {"Host": "box.example-net.ts.net:8443", "Origin": "https://box.example-net.ts.net:8443", "Sec-Fetch-Site": "same-origin"}
        self.assertEqual(self.code("POST", "/api/command", {"text": "notes"}, headers=same), 200)

    def test_internet_is_kept_out(self):
        self.assertEqual(self.code("GET", "/api/status", headers={"Tailscale-Funnel-Request": "?1"}), 403)
        self.assertEqual(self.code("GET", "/", headers={"X-Forwarded-For": "8.8.8.8"}), 403)
        self.assertEqual(self.code("GET", "/", headers={"X-Forwarded-For": "100.99.1.2, 8.8.8.8"}), 403)
        self.assertEqual(self.code("GET", "/", headers={"X-Forwarded-For": "junk"}), 403)

    def test_other_web_pages_are_kept_out(self):
        self.assertEqual(self.code("GET", "/api/status", headers={"Host": "evil.example"}), 403)
        self.assertEqual(self.code("GET", "/api/status", headers={"Host": "evil.other.ts.net"}), 403)
        self.assertEqual(self.code("POST", "/api/command", {"text": "wake"}, headers={"Origin": "https://evil.example"}), 403)
        self.assertEqual(self.code("POST", "/api/command", {"text": "wake"}, headers={"Origin": "null"}), 403)
        self.assertEqual(self.code("GET", "/api/status", headers={"Sec-Fetch-Site": "cross-site", "Sec-Fetch-Mode": "no-cors"}), 403)
        self.assertEqual(self.code("POST", "/api/command", raw=b'{"text":"wake"}', headers={"Content-Type": "text/plain"}), 415)
        self.assertEqual(self.code("POST", "/api/uploads?name=a", raw=b"x"), 403)

    def test_files_stay_in_their_folder(self):
        for p in ("/files/7/..%2f..%2fsecret.txt", "/files/7/..%5c..%5csecret.txt", "/files/..%2fsecret.txt", "/../secret.txt",
                  "/%2e%2e/embron.py", "/seg/ask/segment.py", "/seg/ask/web/../segment.py", "/fonts/../../embron.py"):
            self.assertEqual(self.code("GET", p), 404, p)

    def test_results_cannot_run_as_the_app(self):
        for n in ("x.svg", "x.html"):
            st, _, h = call(self.port, "GET", f"/files/7/{n}")
            self.assertEqual(st, 200)
            self.assertIn("sandbox", h["Content-Security-Policy"])

    def test_settings_and_links(self):
        for k in ("WAKE_CMD", "CADFORGE_TOKEN", "CADFORGE_URL", "DATA_DIR"):
            self.assertEqual(self.code("POST", "/api/settings", {k: "x"}), 400, k)
        self.assertEqual(self.code("POST", "/api/links", {"name": "x", "url": "javascript:alert(1)"}), 400)
        self.assertNotIn(b"CADFORGE_TOKEN", call(self.port, "GET", "/api/settings")[1])


    def test_voice(self):
        raw = {"Content-Type": "application/octet-stream"}
        self.assertEqual(self.code("POST", "/api/voice/hear", raw=b"xx", headers=raw), 403)                       # another web page can't send this header
        self.assertEqual(self.code("POST", "/api/voice/hear", raw=b"", headers={**raw, "X-Embron": "1"}), 413)
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        c.putrequest("POST", "/api/voice/hear")
        for k, v in (("X-Embron", "1"), ("Content-Length", str(1 << 40))):
            c.putheader(k, v)
        c.endheaders()
        self.assertEqual(c.getresponse().status, 413)
        for path in ("/api/voice/say", "/api/voice/hear", "/api/voice/ready", "/api/briefing"):
            self.assertEqual(self.code("POST", path, {"text": "x"}, headers={"X-Embron": "1", "Origin": "https://evil.example"}), 403)
            self.assertEqual(self.code("POST", path, {"text": "x"}, headers={"X-Embron": "1", "Tailscale-Funnel-Request": "?1"}), 403)
        self.assertEqual(self.code("POST", "/api/voice/say", {"text": "x"}), 400)                                # not installed here
        self.assertEqual(self.code("GET", "/voice.py"), 404)
        self.assertEqual(self.code("POST", "/api/settings", {"VOICE": "../../x"}), 400)
        self.assertEqual(self.code("GET", "/api/briefing?lang=bg"), 200)
        self.assertIn("microphone=(self)", call(self.port, "GET", "/")[2]["Permissions-Policy"])


class Worker(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.port, d = free_port(), cls.tmp.name
        cls.jobs, cls.keep, cls.photos = os.path.join(d, "jobs"), os.path.join(d, "keep"), os.path.join(d, "photos")
        os.makedirs(os.path.join(cls.photos, "june"))
        os.makedirs(cls.keep)
        import shutil
        app = os.path.join(d, "app")
        shutil.copytree(os.path.join(ROOT, "desktop", "cadforge"), app)
        for n in ("voice.py", "backup.py"):
            shutil.copy(os.path.join(ROOT, "laptop", n), app)                   # install-cadforge.ps1 does the same
        os.rename(os.path.join(app, "runners", "_example.py"), os.path.join(app, "runners", "example.py"))
        cls.conf = {"token": TOKEN, "port": cls.port, "bind": "127.0.0.1", "jobs_dir": cls.jobs, "allow_sleep": False, "inbox_dir": "",
                    "photo_roots": [cls.photos], "lightcraft_dir": os.path.join(d, "lc"), "lmstudio_url": "http://127.0.0.1:9/v1"}
        cls.app = app
        cls.write(cls.conf)
        cls.p = subprocess.Popen([sys.executable, "-B", "server.py"], cwd=app, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                 env={**os.environ, "EMBRON_VOICE": os.path.join(d, "none")})
        wait(cls.port)

    @classmethod
    def write(cls, conf):
        with open(os.path.join(cls.app, "cadforge.json"), "w") as f:
            json.dump(conf, f)

    @classmethod
    def tearDownClass(cls):
        cls.p.terminate()
        cls.p.wait()
        cls.tmp.cleanup()

    def ask(self, method, path, body=None, token=TOKEN, **k):
        return call(self.port, method, path, body, headers={"Authorization": f"Bearer {token}"} if token else {}, **k)

    def finish(self, body):
        jid = json.loads(self.ask("POST", "/tasks", body)[1])["id"]
        for _ in range(100):
            j = json.loads(self.ask("GET", f"/jobs/{jid}")[1])
            if j["status"] not in ("queued", "running"):
                return j
            time.sleep(0.1)
        self.fail("job did not end")

    def test_voice(self):
        self.assertEqual(json.loads(self.ask("GET", "/health")[1])["voice"], {"speak": False, "hear": False})
        for p in ("/voice/hear", "/voice/say", "/voice/ready"):
            self.assertEqual(self.ask("POST", p, {"text": "x"}, token=None)[0], 403)
            self.assertEqual(self.ask("POST", p, {"text": "x"})[0], 404)                       # not installed here
        self.assertEqual(self.ask("POST", "/voice/say", {"text": "x" * 30000})[0], 413)
        self.assertEqual(self.ask("GET", "/voice/say")[0], 404)

    def test_token(self):
        self.assertEqual(self.ask("GET", "/health")[0], 200)
        for t in (None, "", "wrong", TOKEN + "x", TOKEN[:-1]):
            for m, p, b in (("GET", "/health", None), ("GET", "/jobs", None), ("POST", "/jobs", {"request": "x"}), ("POST", "/sleep", {}),
                            ("POST", "/llm/chat", {}), ("POST", "/mode", {"hold": True}), ("POST", "/tasks", {"type": "photos"})):
                self.assertEqual(self.ask(m, p, b, token=t)[0], 403, (t, p))

    def test_does_not_start_without_a_token(self):
        try:
            for t in ("", "short"):
                self.write({**self.conf, "token": t, "port": free_port()})
                p = subprocess.run([sys.executable, "-B", "server.py"], cwd=self.app, capture_output=True, timeout=10)
                self.assertNotEqual(p.returncode, 0)
        finally:
            self.write(self.conf)

    def test_a_task_cannot_name_a_folder_to_delete(self):
        self.finish({"type": "slow-hello", "upload_dir": self.keep})
        self.assertTrue(os.path.isdir(self.keep))
        self.assertEqual(self.ask("POST", "/uploads/b1/a.txt", raw=b"x")[0], 200)
        self.finish({"type": "slow-hello", "upload": "../../keep"})
        self.finish({"type": "slow-hello", "upload": "///"})
        self.assertTrue(os.path.exists(os.path.join(self.jobs, "_uploads", "b1", "a.txt")))
        self.assertTrue(os.path.isdir(self.keep))

    def test_photo_folders(self):
        for f in (self.keep, os.path.join(self.photos, "..", "keep"), self.photos + "-other", r"\\evil\share", "//evil/share", "relative"):
            j = self.finish({"type": "photos", "folder": f})
            self.assertEqual(j["status"], "failed", f)
            self.assertRegex(j["log"][-1], "crashed: (Give a full|Network|.*photo_roots)")
        self.assertIn("No photos in", self.finish({"type": "photos", "folder": os.path.join(self.photos, "june")})["report"]["summary"])

    def test_files_and_sizes(self):
        jid = self.finish({"type": "slow-hello"})["id"]
        self.assertEqual(self.ask("GET", f"/jobs/{jid}/files/hello.txt")[0], 200)
        for n in ("..%2f..%2fapp%2fcadforge.json", "../../app/cadforge.json", ".."):
            self.assertEqual(self.ask("GET", f"/jobs/{jid}/files/{n}")[0], 404, n)
        self.assertEqual(self.ask("POST", "/uploads/b2/..%2f..%2f..%2fevil.txt", raw=b"x")[0], 200)
        self.assertEqual(os.listdir(os.path.join(self.jobs, "_uploads", "b2")), ["_.._.._evil.txt"])
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        c.putrequest("POST", "/jobs")
        c.putheader("Authorization", f"Bearer {TOKEN}")
        c.putheader("Content-Length", str(1 << 40))
        c.endheaders()
        self.assertEqual(c.getresponse().status, 413)


if __name__ == "__main__":
    unittest.main()
