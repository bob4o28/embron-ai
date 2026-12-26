"""Editing pictures from one end to the other: the laptop app and the PC worker talk to each other, ComfyUI is a stand-in.

    python3 tests/test_edit.py     needs Pillow
"""
import http.server, importlib.util, io, json, os, re, shutil, subprocess, sys, tempfile, threading, unittest, urllib.parse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from PIL import Image
from test_mode import Mode, Studio
from test_security import ROOT, TOKEN, call, free_port, wait


def picture(w, h, color="red", kind="JPEG", **k):
    b = io.BytesIO()
    Image.new("RGB", (w, h), color).save(b, kind, **k)
    return b.getvalue()


class Comfy(http.server.BaseHTTPRequestHandler):
    """ComfyUI that remembers what it was given and answers every graph with a small picture."""
    graphs, lent, fail = [], {}, False

    def log_message(self, *a):
        pass

    def answer(self, body, kind="application/json"):
        body = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(200)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        m = re.match(r"/history/(\d+)", self.path)
        if m and Comfy.fail:
            return self.answer({m[1]: {"status": {"status_str": "error", "messages": [["execution_error", {"exception_message": "out of memory"}]]}, "outputs": {}}})
        if m:
            return self.answer({m[1]: {"status": {"status_str": "success"}, "outputs": {"13": {"images": [{"filename": f"{m[1]}.png", "type": "output"}]}}}})
        if self.path.startswith("/view"):
            return self.answer(picture(8, 8, "blue", "PNG"), "image/png")
        self.answer({})

    def do_POST(self):
        body = self.rfile.read(int(self.headers["Content-Length"]))
        if self.path == "/upload/image":
            name = re.search(rb'filename="([^"]+)"', body)[1].decode()
            assert b'name="type"\r\n\r\ntemp\r\n' in body
            self.lent[name] = body[body.index(b"\xff\xd8"):body.rindex(b"\xff\xd9") + 2]
            return self.answer({"name": name, "subfolder": "", "type": "temp"})
        if self.path == "/prompt":
            self.graphs.append(json.loads(body)["prompt"])
            return self.answer({"prompt_id": str(len(self.graphs))})
        self.answer({})


class Sorter(Studio):
    """LM Studio again, but when it is asked where a message belongs, it says: a change to the last picture."""
    def do_POST(self):
        ask = self.rfile.read(int(self.headers["Content-Length"]))
        said = json.dumps({"segment": "image", "follow_up": True}) if b"follow_up" in ask else "Hello."
        self.answer(b"data: " + json.dumps({"choices": [{"delta": {"content": said}}]}).encode() + b"\n\ndata: [DONE]\n\n", "text/event-stream")


class Edit(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.comfy = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Comfy)
        threading.Thread(target=cls.comfy.serve_forever, daemon=True).start()
        cls.studio = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Sorter)
        threading.Thread(target=cls.studio.serve_forever, daemon=True).start()
        cls.tmp = tempfile.TemporaryDirectory()
        d = cls.data = cls.tmp.name
        pc, cls.port, app = free_port(), free_port(), os.path.join(d, "app")
        shutil.copytree(os.path.join(ROOT, "desktop", "cadforge"), app)
        for n in ("voice.py", "backup.py"):
            shutil.copy(os.path.join(ROOT, "laptop", n), app)
        with open(os.path.join(app, "cadforge.json"), "w") as f:
            json.dump({"token": TOKEN, "port": pc, "bind": "127.0.0.1", "jobs_dir": os.path.join(d, "jobs"), "allow_sleep": False, "inbox_dir": "", "model": "m",
                       "comfy_url": f"http://127.0.0.1:{cls.comfy.server_port}", "lms": os.path.join(d, "none"),
                       "lmstudio_url": f"http://127.0.0.1:{cls.studio.server_port}/v1"}, f)
        conf = os.path.join(d, "embron.conf")
        with open(conf, "w") as f:
            f.write(f'EMBRON_PORT={cls.port}\nDATA_DIR="{d}/data"\nCADFORGE_URL="http://127.0.0.1:{pc}"\nCADFORGE_TOKEN={TOKEN}\nCHAT_MODEL=m\n')
        quiet = {"stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL, "env": {**os.environ, "EMBRON_VOICE": os.path.join(d, "none")}}
        cls.procs = [subprocess.Popen([sys.executable, "-B", "server.py"], cwd=app, **quiet)]
        wait(pc)
        cls.procs.append(subprocess.Popen([sys.executable, "-B", os.path.join(ROOT, "laptop", "embron.py"), "--conf", conf], **quiet))
        wait(cls.port)

    @classmethod
    def tearDownClass(cls):
        for p in cls.procs:
            p.terminate()
            p.wait()
        cls.comfy.shutdown()
        cls.studio.shutdown()
        cls.tmp.cleanup()

    def setUp(self):
        Comfy.graphs.clear(); Comfy.lent.clear(); Comfy.fail = False

    def api(self, method, path, body=None):
        r = call(self.port, method, path, body, headers={"X-Embron": "1"})
        return r[0], json.loads(r[1])

    def send(self, files, action="edit", **params):
        batch = ""
        for name, raw in files:
            r = call(self.port, "POST", f"/api/uploads?name={name}&batch={batch}", raw=raw, headers={"X-Embron": "1", "Content-Type": "application/octet-stream"})
            batch = json.loads(r[1])["batch"]
        return self.finish(self.api("POST", "/api/s/image/run", {"action": action, "params": {"files": batch, **params}})[1]["job"])

    def do(self, jid, action, **params):
        code, r = self.api("POST", f"/api/jobs/{jid}/do", {"action": action, "params": params})
        return self.finish(r["job"]) if code == 200 else (code, r)

    def finish(self, jid):
        import time
        for _ in range(200):
            j = self.api("GET", f"/api/jobs/{jid}")[1]
            if j["status"] not in ("queued", "waking", "running"):
                return j
            time.sleep(0.2)
        self.fail("job did not end")

    def test_edit_then_edit_the_result_then_again(self):
        turned = Image.Exif()
        turned[0x0112] = 6                                             # the phone was held upright
        j = self.send([("a.jpg", picture(4000, 3000, exif=turned))], text="Make it blue", count="2")
        self.assertEqual((j["status"], j["files"][:3]), ("done", ["image-1.png", "image-2.png", "before-1.jpg"]), j["result"])
        self.assertEqual(len(Comfy.graphs), 2)
        g = Comfy.graphs[0]
        self.assertEqual(g["4"]["inputs"]["text"], "Make it blue")
        self.assertRegex(g["14"]["inputs"]["image"], r"^embron-.*before-1\.jpg \[temp\]$")
        self.assertEqual((g["6"]["inputs"]["positive"], g["6"]["inputs"]["negative"]), (["16", 0], ["17", 0]))
        w, h = g["10"]["inputs"]["width"], g["10"]["inputs"]["height"]
        self.assertEqual((w, h), (880, 1184))                          # upright, 1 megapixel, steps of 16
        self.assertEqual(Image.open(io.BytesIO(next(iter(Comfy.lent.values())))).size, (w, h))
        self.assertNotEqual(g["9"]["inputs"]["noise_seed"], Comfy.graphs[1]["9"]["inputs"]["noise_seed"])

        Comfy.lent.clear()
        k = self.do(j["id"], "change", text="Now darker", which=2)
        self.assertEqual((k["status"], k["text"]), ("done", "Now darker"))
        r, g, b = Image.open(io.BytesIO(next(iter(Comfy.lent.values())))).getpixel((50, 50))
        self.assertGreater(b, 200)                                     # it started from the blue result, not from the red photo
        self.assertEqual(self.do(j["id"], "change", text="x", which=3)[0], 400)

        for keep_upload in (True, False):
            if not keep_upload:
                shutil.rmtree(os.path.join(self.data, "data", "uploads"))
            Comfy.lent.clear()
            k = self.do(j["id"], "again")
            self.assertEqual((k["status"], k["text"], len(k["files"])), ("done", "Make it blue", len(j["files"])))
            im = Image.open(io.BytesIO(next(iter(Comfy.lent.values()))))
            self.assertEqual(im.size, (w, h))
            self.assertGreater(im.getpixel((50, 50))[0], 200)          # the red photo again

    def test_several_and_large(self):
        j = self.send([("a.png", picture(300, 200, kind="PNG")), ("b.webp", picture(200, 300, kind="WEBP"))], text="Grey background", size="large")
        self.assertEqual([f for f in j["files"] if f != "log.txt"], ["image-1.png", "image-2.png", "before-1.jpg", "before-2.jpg"], j["result"])
        self.assertAlmostEqual(Comfy.graphs[0]["10"]["inputs"]["width"] * Comfy.graphs[0]["10"]["inputs"]["height"], 2 << 20, delta=60000)
        self.assertGreater(Comfy.graphs[1]["10"]["inputs"]["height"], Comfy.graphs[1]["10"]["inputs"]["width"])

    def test_refusals(self):
        for files, why in (([("a.jpg", b"not a picture")], "can't be opened"), ([("a.svg", b"<svg/>")], "can't be opened"),
                           ([(f"{i}.jpg", picture(300, 300)) for i in range(5)], "up to 4"), ([("a.jpg", picture(3000, 300))], "too long")):
            j = self.send(files, text="x")
            self.assertEqual(j["status"], "failed")
            self.assertIn(why, j["result"])
        self.assertEqual(Comfy.graphs, [])
        Comfy.fail = True
        self.assertIn("out of memory", self.send([("a.jpg", picture(300, 300))], text="x")["result"])
        self.assertEqual(self.api("POST", "/api/s/image/run", {"action": "edit", "params": {"text": "x"}})[0], 400)

    def test_in_a_chat(self):
        chat = self.api("POST", "/api/chat", {"text": "image a red bowl"})[1]
        self.assertEqual(self.finish(chat["messages"][-1]["job"]["id"])["status"], "done")
        chat = self.api("POST", "/api/chat", {"chat": chat["id"], "text": "make the background darker"})[1]
        j = self.finish(chat["messages"][-1]["job"]["id"])
        self.assertEqual((j["kind"], j["status"], j["text"]), ("image", "done", "make the background darker"), j["result"])
        self.assertIn("14", Comfy.graphs[-1])
        self.assertIn("before-1.jpg", j["files"])

    def test_making_pictures_still_works(self):
        j = self.finish(self.api("POST", "/api/s/image/run", {"action": "make", "params": {"text": "a bowl", "size": "wide", "count": "2"}})[1]["job"])
        self.assertEqual((j["status"], j["files"][:2], j["result"]), ("done", ["image-1.png", "image-2.png"], "2 pictures, wide"))
        self.assertNotIn("14", Comfy.graphs[0])
        self.assertEqual(Comfy.graphs[0]["10"]["inputs"]["width"], 1344)
        k = self.do(j["id"], "change", text="Copper")
        self.assertEqual(k["status"], "done")
        self.assertIn("14", Comfy.graphs[-1])


class FollowUp(unittest.TestCase):
    def test_words(self):
        spec = importlib.util.spec_from_file_location("seg_image", os.path.join(ROOT, "laptop", "segments", "image", "segment.py"))
        seg = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(seg)
        with tempfile.TemporaryDirectory() as d:
            for i in (1, 2, 3):
                with open(os.path.join(d, f"image-{i}.png"), "w") as f:
                    f.write(str(i))

            class Ctx:
                conf = {"DATA_DIR": d}
                job_dir = staticmethod(lambda i: d)
                params = staticmethod(lambda j: json.loads(j["params"]))
            prev = {"id": 1, "status": "done", "text": "a bowl", "params": '{"size": "wide", "count": 3, "form": true}'}
            for text, n in (("make the background darker", 1), ("In the second one, remove the cup", 2), ("Направи третата по-светла", 3), ("the fourth picture, warmer", 3)):
                said, p = seg.follow_up(prev, text, Ctx)
                self.assertEqual((said, p["edit"]), (text, True))
                f = os.path.join(d, "uploads", p["files"], f"image-{n}.png")
                self.assertTrue(os.path.exists(f), text)
            for text in ("again", "Another one please", "още една", "Пак!"):
                self.assertEqual(seg.follow_up(prev, text, Ctx), ("a bowl", json.loads(prev["params"])), text)
            os.makedirs(os.path.join(d, "private"))
            with open(os.path.join(d, "private", "key.txt"), "w") as f:
                f.write("secret")
            for bad in ("../private", os.path.join(d, "private"), "..", "", None):          # "again" copies files: never from another folder
                with self.assertRaises(ValueError, msg=bad):
                    seg.once_more({**prev, "params": json.dumps({"edit": True, "files": bad})}, Ctx)
            self.assertIsNone(seg.follow_up({**prev, "status": "failed"}, "darker", Ctx))


del Mode                                                               # only its stand-in is used here
if __name__ == "__main__":
    unittest.main()
