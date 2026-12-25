"""CAD mode from one end to the other: the laptop app and the PC worker talk to each other, LM Studio is a stand-in.

    python3 tests/test_mode.py     Python 3 only
"""
import http.server, json, os, shutil, subprocess, sys, tempfile, threading, time, unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_security import ROOT, TOKEN, call, free_port, wait


class Studio(http.server.BaseHTTPRequestHandler):
    """LM Studio with one model. It writes down every question it gets."""
    asked = []

    def log_message(self, *a):
        pass

    def answer(self, body, kind="application/json"):
        self.send_response(200)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        row = {"id": "m", "key": "m", "type": "llm", "size_bytes": 0, "loaded_instances": [1]}
        self.answer(json.dumps({"data": [row], "models": [row]}).encode())

    def do_POST(self):
        self.asked.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
        self.answer(b'data: {"choices": [{"delta": {"content": "Hello."}}]}\n\ndata: [DONE]\n\n', "text/event-stream")


class Mode(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        d = cls.tmp.name
        cls.studio = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Studio)
        threading.Thread(target=cls.studio.serve_forever, daemon=True).start()
        cls.pc, cls.port, app = free_port(), free_port(), os.path.join(d, "app")
        shutil.copytree(os.path.join(ROOT, "desktop", "cadforge"), app)
        for n in ("voice.py", "backup.py"):
            shutil.copy(os.path.join(ROOT, "laptop", n), app)
        os.rename(os.path.join(app, "runners", "_example.py"), os.path.join(app, "runners", "example.py"))
        with open(os.path.join(app, "cadforge.json"), "w") as f:
            json.dump({"token": TOKEN, "port": cls.pc, "bind": "127.0.0.1", "jobs_dir": os.path.join(d, "jobs"), "allow_sleep": False, "inbox_dir": "", "model": "m",
                       "comfy_url": "http://127.0.0.1:9", "lms": os.path.join(d, "none"), "lmstudio_url": f"http://127.0.0.1:{cls.studio.server_port}/v1"}, f)
        os.makedirs(os.path.join(d, "data", "segments", "slow"))
        with open(os.path.join(d, "data", "segments", "slow", "segment.json"), "w") as f:      # a job for the graphics card
            json.dump({"id": "slow", "name": "Slow", "worker_task": "slow-hello", "commands": ["slow"]}, f)
        conf = os.path.join(d, "embron.conf")
        with open(conf, "w") as f:
            f.write(f'EMBRON_PORT={cls.port}\nDATA_DIR="{d}/data"\nCADFORGE_URL="http://127.0.0.1:{cls.pc}"\nCADFORGE_TOKEN={TOKEN}\nCHAT_MODEL=m\n')
        env = {**os.environ, "EMBRON_VOICE": os.path.join(d, "none")}
        quiet = {"stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL, "env": env}
        cls.procs = [subprocess.Popen([sys.executable, "-B", "server.py"], cwd=app, **quiet)]
        wait(cls.pc)
        cls.procs.append(subprocess.Popen([sys.executable, "-B", os.path.join(ROOT, "laptop", "embron.py"), "--conf", conf], **quiet))
        wait(cls.port)

    @classmethod
    def tearDownClass(cls):
        for p in cls.procs:
            p.terminate()
            p.wait()
        cls.studio.shutdown()
        cls.studio.server_close()
        cls.tmp.cleanup()

    def api(self, method, path, body=None):
        st, out, _ = call(self.port, method, "/api/" + path, body)
        self.assertEqual(st, 200, out)
        return json.loads(out)

    def worker(self, method, path, body=None):
        return call(self.pc, method, path, body, headers={"Authorization": f"Bearer {TOKEN}"})

    def ends(self, jid):
        for _ in range(200):
            j = self.api("GET", f"jobs/{jid}")
            if j["status"] not in ("queued", "waking", "running"):
                return j
            time.sleep(0.1)
        self.fail(f"job did not end: {j}")

    def mode(self, on):
        j = self.ends(self.api("POST", "power", {"do": "mode-on" if on else "mode-off"})["job"])
        self.assertEqual((j["status"], self.api("GET", "status")["desktop"]["hold"]), ("done", on))
        return j["result"]

    def test_a_whole_round(self):
        self.assertEqual(self.ends(self.api("POST", "jobs", {"kind": "ask", "text": "Hello you"})["id"])["result"], "Hello.")
        n = len(Studio.asked)

        self.assertIn("CAD mode is on", self.mode(True))
        no = self.ends(self.api("POST", "jobs", {"kind": "ask", "text": "Why is the sky blue?"})["id"])
        self.assertEqual(no["status"], "failed")
        self.assertIn("CAD mode is on", no["result"])
        self.assertIn("CAD режимът", self.ends(self.api("POST", "jobs", {"kind": "auto", "text": "Защо небето е синьо?"})["id"])["result"])
        self.assertEqual(self.worker("POST", "/llm/chat", {"messages": []})[0], 409)          # also when somebody asks the worker itself
        self.assertIn("waits in line", self.api("POST", "command", {"text": "slow one"})["reply"])
        two = [self.api("GET", "jobs")[0]["id"], json.loads(self.worker("POST", "/tasks", {"type": "slow-hello"})[1])["id"]]
        flat = self.ends(self.api("POST", "jobs", {"kind": "calc", "text": "flat length 2 mm steel, legs 50 and 40"})["id"])
        self.assertEqual(flat["status"], "done")                                              # the laptop's own tools go on
        time.sleep(1.5)
        j = self.api("GET", f"jobs/{two[0]}")
        self.assertEqual(j["status"], "queued")
        self.assertIn("CAD mode is on", j["result"])
        self.assertEqual(json.loads(self.worker("GET", f"/jobs/{two[1]}")[1])["status"], "queued")
        h = json.loads(self.worker("GET", "/health")[1])
        self.assertEqual((h["hold"], h["busy"]), (True, False))
        self.assertIn("CAD mode is on", self.api("GET", "briefing")["text"])
        self.assertEqual(len(Studio.asked), n)                                                # nothing reached the model

        self.assertIn("Embron is back", self.mode(False))
        self.assertEqual(self.ends(two[0])["status"], "done")                                 # what waited is made now
        self.assertEqual(self.ends(self.api("POST", "jobs", {"kind": "ask", "text": "Hello again"})["id"])["result"], "Hello.")

    def test_only_true_or_false(self):
        for b in ({}, {"hold": 1}, {"hold": "true"}):
            self.assertEqual(self.worker("POST", "/mode", b)[0], 400)


if __name__ == "__main__":
    unittest.main()
