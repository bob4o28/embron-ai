"""Backups and the self-check: is everything in the copy, does it come back, and does nothing start by itself afterwards?

    python3 tests/test_backup.py     Python 3 only. Starts the laptop app and the PC worker on spare ports
"""
import datetime as dt, http.server, importlib.util, io, json, os, shutil, socket, sqlite3, subprocess, sys, tarfile, tempfile, threading, time, unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LAPTOP = os.path.join(ROOT, "laptop")
sys.path[:0] = [LAPTOP, os.path.dirname(os.path.abspath(__file__))]
sys.dont_write_bytecode = True
import backup, embron
from test_security import TOKEN, call, free_port, wait

DAY = 86400


def tar(path, files):
    with tarfile.open(path, "w:gz") as t:
        for n, b in files:
            m = tarfile.TarInfo(n)
            m.size = len(b)
            t.addfile(m, io.BytesIO(b))


class Copies(unittest.TestCase):
    """The file part, without the app."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.d = self.tmp.name
        self.conf = os.path.join(self.d, "embron.conf")
        with open(self.conf, "w") as f:
            f.write('CADFORGE_TOKEN="tok-abcdef"\nNTFY_TOKEN=tk_secret   # mine\nOWNER_NAME="Ana"\nHOME_CHECKS="A|http://ana:hunter2@box:1/"\nMY_API_KEY=k123\nKEEP_DAYS=30\n')
        embron.C.clear()
        embron.C.update(embron.load_conf(self.conf), DATA_DIR=self.d)
        embron.db_init()
        self.db = os.path.join(self.d, "embron.db")

    def tearDown(self):
        for c in embron.DB_OPEN.values():
            c.close()
        embron.DB_OPEN.clear()
        self.tmp.cleanup()

    def test_no_secrets_in_it(self):
        embron.note_add("Бележка one")
        os.makedirs(os.path.join(self.d, "segments", "laser"))
        with open(os.path.join(self.d, "segments", "laser", "segment.json"), "w") as f:
            f.write("{}")
        os.symlink("/etc/passwd", os.path.join(self.d, "segments", "laser", "link"))
        name = backup.make(self.d, self.conf, "9")
        p = os.path.join(self.d, "backups", name)
        self.assertEqual(os.stat(p).st_mode & 0o777, 0o600)
        self.assertEqual(os.stat(os.path.dirname(p)).st_mode & 0o777, 0o700)
        with tarfile.open(p) as t:
            self.assertEqual(t.getnames(), ["info.json", "embron.conf", "embron.db", "segments/laser/segment.json"])
            conf = t.extractfile("embron.conf").read().decode()
        for s in ("tok-abcdef", "tk_secret", "hunter2", "k123"):
            self.assertNotIn(s, conf)
        self.assertIn('OWNER_NAME="Ana"', conf)
        i = backup.info(p)
        self.assertEqual((i["counts"]["notes"], i["own_segments"], i["left_out"]), (1, ["laser"], ["CADFORGE_TOKEN", "NTFY_TOKEN", "MY_API_KEY"]))
        self.assertEqual(os.listdir(os.path.dirname(p)), [name])                      # nothing half-made is left

    def test_a_copy_while_it_is_written_to(self):
        stop = threading.Event()

        def write():
            while not stop.is_set():
                embron.note_add("x" * 500)
        t = threading.Thread(target=write)
        t.start()
        try:
            for w in ("a", "b", "c"):
                backup.make(self.d, None, "9", w)
        finally:
            stop.set()
            t.join()
        self.assertEqual(len(backup.listing(os.path.join(self.d, "backups"))), 3)

    def test_damage_is_noticed(self):
        for _ in range(300):
            embron.note_add("text " * 50)
        name = backup.make(self.d, None, "9")
        folder, to = os.path.join(self.d, "backups"), os.path.join(self.d, "out.db")
        good = os.path.join(folder, name)
        with open(good, "rb") as f:
            raw = f.read()
        for bad in (raw[:len(raw) // 2], raw[:2000] + bytes(40) + raw[2040:], b"", b"junk"):
            with open(good, "wb") as f:
                f.write(bad)
            with self.assertRaises(ValueError):
                backup.unpack(good, to)
        with open(self.db, "rb") as f:
            whole = f.read()
        info = json.dumps({"sha256": "0" * 64}).encode()
        tar(good, [("info.json", info), ("embron.db", whole)])
        with self.assertRaises(ValueError):
            backup.unpack(good, to)

    def test_a_damaged_database_is_not_backed_up(self):
        for _ in range(300):
            embron.note_add("text " * 50)
        embron.db().execute("PRAGMA wal_checkpoint(TRUNCATE)")
        with open(self.db, "r+b") as f:
            f.seek(4096 * 6)
            f.write(b"\xff" * 4096 * 8)
        with self.assertRaises(ValueError):
            backup.make(self.d, None, "9")
        self.assertEqual(os.listdir(os.path.join(self.d, "backups")), [])

    def test_only_the_database_leaves_the_file(self):
        """A copy from elsewhere can't put files anywhere."""
        embron.note_add("one")
        src = os.path.join(self.d, "backups", backup.make(self.d, None, "9"))
        with tarfile.open(src) as t:
            files = [(m.name, t.extractfile(m).read()) for m in t]
        evil = "embron-2026-01-01-000000.tar.gz"
        tar(os.path.join(self.d, "backups", evil), files + [("../../evil", b"x"), ("segments/../../evil", b"x"), ("segments/a/../../../evil", b"x"),
                                                           ("/tmp/embron-evil", b"x"), ("segments/ok/segment.py", b"1")])
        for c in embron.DB_OPEN.values():
            c.close()
        embron.DB_OPEN.clear()
        with open(os.devnull, "w") as null:
            sys.stdout, out = null, sys.stdout
            try:
                put = backup.put_back(self.d, evil, None, "9")[2]
            finally:
                sys.stdout = out
        self.assertEqual(put, ["ok"])
        self.assertFalse([p for p, _, fs in os.walk(os.path.dirname(self.d)) if "evil" in fs and p.startswith(self.d)] or os.path.exists("/tmp/embron-evil")
                         or os.path.exists(os.path.join(os.path.dirname(self.d), "evil")))
        embron.db_init()

    def test_nothing_starts_by_itself(self):
        now = dt.datetime(2026, 12, 25, 12, 0).timestamp()                          # a Friday
        sql = embron.sql
        sql("CREATE TABLE schedules (id INTEGER PRIMARY KEY AUTOINCREMENT, every TEXT, hh INTEGER, mm INTEGER, next_ts REAL, kind TEXT, text TEXT, created REAL)")
        at = lambda *a: dt.datetime(*a).timestamp()
        for every, ts in (("once", now - DAY), ("once", now + DAY), ("day", at(2026, 12, 20, 7, 30)), ("day", at(2026, 12, 20, 18, 0)), ("weekday", at(2026, 12, 18, 9, 0)), ("monday", at(2026, 12, 14, 8, 0))):
            sql("INSERT INTO schedules (every,hh,mm,next_ts,kind,text) VALUES (?,0,0,?,'remind','x')", (every, ts))
        jobs = [sql("INSERT INTO jobs (kind,text,status) VALUES ('cad','x',?)", (s,)) for s in ("queued", "running", "waking", "done")]
        embron.kv_set("ntfy_since", "old")
        embron.kv_set("home:x", "stays")
        old = os.path.join(self.d, "old.db")
        with sqlite3.connect(old) as c:
            embron.db().backup(c)
        c.close()
        embron.kv_set("ntfy_since", "new")
        for _ in range(5):
            sql("INSERT INTO jobs (kind,text,status) VALUES ('cad','newer','done')")
        self.assertEqual(backup.settle(old, self.db, now), 1)
        c = sqlite3.connect(old)
        self.assertEqual([r[0] for r in c.execute("SELECT status FROM jobs ORDER BY id")], ["cancelled"] * 3 + ["done"])
        self.assertEqual(dict(c.execute("SELECT k,v FROM kv")), {"ntfy_since": "new", "home:x": "stays"})
        self.assertEqual([r[0] for r in c.execute("SELECT next_ts FROM schedules ORDER BY id")],
                         [now + DAY, at(2026, 12, 26, 7, 30), at(2026, 12, 25, 18, 0), at(2026, 12, 28, 9, 0), at(2026, 12, 28, 8, 0)])
        c.execute("INSERT INTO jobs (kind) VALUES ('cad')")
        self.assertEqual(c.execute("SELECT MAX(id) FROM jobs").fetchone()[0], jobs[-1] + 6)            # not the number of a newer job
        c.close()

    def test_what_is_kept(self):
        f = os.path.join(self.d, "many")
        os.makedirs(f)
        now = dt.datetime(2026, 12, 25, 12, 0)
        for i in range(120):
            open(os.path.join(f, f"embron-{now - dt.timedelta(days=i):%Y-%m-%d-%H%M%S}.tar.gz"), "w").close()
        open(os.path.join(f, "notes.txt"), "w").close()
        backup.prune(f, 14, 8, now.timestamp())
        ages = sorted((now.timestamp() - backup.made_at(n)) / DAY for n in os.listdir(f) if backup.good_name(n))
        self.assertEqual([round(a) for a in ages[:15]], list(range(15)))
        self.assertTrue(all(6 < b - a < 8 for a, b in zip(ages[16:], ages[17:])), ages)
        self.assertTrue(8 <= len(ages) - 15 <= 9 and ages[-1] < 71)
        self.assertTrue(os.path.exists(os.path.join(f, "notes.txt")))
        backup.prune(f, 1, 0, now.timestamp() + 900 * DAY)
        self.assertEqual(len(backup.listing(f)), 3)                                  # the newest three stay, however old

    def test_settings_come_back(self):
        now = 'CADFORGE_TOKEN="new"\nDESKTOP_IP="10.0.0.9"   # address\nKEEP_DAYS=0    # days\nOWNER_NAME=""\nDESKTOP_MAC=""\n'
        old = 'CADFORGE_TOKEN=""\nDESKTOP_IP="10.0.0.1"\nKEEP_DAYS=30\nOWNER_NAME="Ana"\nDESKTOP_MAC="AA"\nLINKS="a|http://b"\nDATA_DIR="/x"\n'
        text, changed = backup.merge_conf(now, old)
        self.assertEqual(changed, ["KEEP_DAYS", "OWNER_NAME", "DESKTOP_MAC", "LINKS"])
        self.assertEqual(text, 'CADFORGE_TOKEN="new"\nDESKTOP_IP="10.0.0.9"   # address\nKEEP_DAYS=30    # days\nOWNER_NAME="Ana"\nDESKTOP_MAC="AA"\nLINKS="a|http://b"\n')

    def test_names(self):
        for n in ("embron-2026-12-25-030000.tar.gz", "embron-2026-12-25-030000-before-restore.tar.gz"):
            self.assertTrue(backup.good_name(n))
        for n in ("../embron-2026-12-25-030000.tar.gz", "embron-2026-12-25-030000.tar.gz/..", "x.tar.gz", "", None, "embron-2026-12-25-030000-.tar.gz", "embron-2026-12-25-030000.tar.gz\n"):
            self.assertFalse(backup.good_name(n), n)


class Whole(unittest.TestCase):
    """The app and the worker as they run at home, with a pretend ntfy."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.d, cls.sent = cls.tmp.name, []
        cls.wport, cls.nport = free_port(), free_port()

        class Ntfy(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                cls.sent.append((self.headers["Title"], self.rfile.read(int(self.headers["Content-Length"])).decode()))
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b'{"id": "x"}')

            def log_message(self, *a):
                pass
        cls.ntfy = http.server.ThreadingHTTPServer(("127.0.0.1", cls.nport), Ntfy)
        threading.Thread(target=cls.ntfy.serve_forever, daemon=True).start()
        app = os.path.join(cls.d, "pc", "app")
        shutil.copytree(os.path.join(ROOT, "desktop", "cadforge"), app)
        for n in ("voice.py", "backup.py"):
            shutil.copy(os.path.join(LAPTOP, n), app)
        with open(os.path.join(app, "cadforge.json"), "w") as f:
            json.dump({"token": TOKEN, "port": cls.wport, "bind": "127.0.0.1", "jobs_dir": os.path.join(cls.d, "pc", "jobs"), "inbox_dir": "", "lmstudio_url": "http://127.0.0.1:9/v1"}, f)
        cls.pc_backups = os.path.join(cls.d, "pc", "backups")
        cls.worker = subprocess.Popen([sys.executable, "-B", "server.py"], cwd=app, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env={**os.environ, "EMBRON_VOICE": "/none"})
        wait(cls.wport)
        cls.start("one")

    @classmethod
    def start(cls, name, **env):
        """A laptop: its own data folder and port."""
        cls.port, cls.data = free_port(), os.path.join(cls.d, name)
        cls.conf = os.path.join(cls.d, name + ".conf")
        with open(cls.conf, "w") as f:
            f.write(f'EMBRON_PORT={cls.port}\nEMBRON_BIND=127.0.0.1\nDATA_DIR="{cls.data}"\nCADFORGE_URL="http://127.0.0.1:{cls.wport}"\nCADFORGE_TOKEN={TOKEN}\n'
                    f'NTFY_URL="http://127.0.0.1:{cls.nport}"\nHOME_WATCH=0\n')
        cls.app = subprocess.Popen([sys.executable, "-B", os.path.join(LAPTOP, "embron.py"), "--conf", cls.conf], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                   env={**os.environ, "EMBRON_VOICE": "/none", **env})
        wait(cls.port)

    @classmethod
    def tearDownClass(cls):
        for p in (cls.app, cls.worker):
            p.terminate()
            p.wait()
        cls.ntfy.shutdown()
        cls.ntfy.server_close()
        cls.tmp.cleanup()

    def ask(self, method, path, body=None, ok=200):
        st, out, _ = call(self.port, method, path, body)
        self.assertEqual(st, ok, out)
        return json.loads(out)

    def say(self, text):
        return self.ask("POST", "/api/command", {"text": text})["reply"]

    def back(self, old_start=None):
        """Wait until the app has started again after a restore."""
        time.sleep(1.5)
        for _ in range(60):
            try:
                if call(self.port, "GET", "/api/health")[0] == 200:
                    return
            except OSError:
                pass
            time.sleep(0.1)
        self.fail("it did not come back")

    def test_there_and_back(self):
        pid = self.app.pid
        self.say("remember the lathe takes 600 mm")
        self.say("remember запази ме")
        self.ask("POST", "/api/settings", {"KEEP_DAYS": "77"})
        self.assertEqual(self.say("Back up now."), "Done. I saved 2 notes and 0 chats.")
        d = self.ask("GET", "/api/s/backup/x/now")
        name = d["copies"][0]["name"]
        for _ in range(50):
            if os.path.isdir(self.pc_backups) and name in os.listdir(self.pc_backups):
                break
            time.sleep(0.1)
        d = self.ask("GET", "/api/s/backup/x/now")
        self.assertTrue(d["copies"][0]["laptop"] and d["copies"][0]["pc"] and d["awake"])
        # change things, then go back
        self.say("forget 1")
        self.say("remember a newer one")
        self.ask("POST", "/api/settings", {"KEEP_DAYS": "5"})
        self.ask("POST", "/api/s/backup/x/restore", {"name": "../../etc/passwd"}, 400)
        self.ask("POST", "/api/s/backup/x/restore", {"name": "embron-2020-01-01-000000.tar.gz"}, 400)
        self.assertTrue(self.ask("POST", "/api/s/backup/x/restore", {"name": name})["ok"])
        self.back()
        self.assertEqual(self.app.poll(), None)
        self.assertEqual(self.app.pid, pid)
        notes = lambda: [n["text"] for n in self.ask("GET", "/api/notes")]
        keep = lambda: next(f["value"] for g in self.ask("GET", "/api/settings") for f in g["fields"] if f["key"] == "KEEP_DAYS")
        self.assertEqual((notes(), keep()), (["запази ме", "the lathe takes 600 mm"], "77"))
        # and undo that
        copies = self.ask("GET", "/api/s/backup/x/now")["copies"]
        undo = next(c for c in copies if c["why"] == "before-restore")
        self.ask("POST", "/api/s/backup/x/restore", {"name": undo["name"]})
        self.back()
        self.assertEqual((notes(), keep()), (["a newer one", "запази ме"], "5"))
        # the laptop is lost: a new one, empty, gets it from the PC
        type(self).app.terminate()
        self.app.wait()
        shutil.rmtree(self.data)
        self.start("two")
        self.assertEqual(notes(), [])
        d = self.ask("GET", "/api/s/backup/x/now")
        self.assertEqual([(c["laptop"], c["pc"]) for c in d["copies"] if c["name"] == name], [(False, True)])
        self.ask("POST", "/api/s/backup/x/restore", {"name": name})
        self.back()
        self.assertEqual((notes(), keep()), (["запази ме", "the lathe takes 600 mm"], "77"))

    def test_the_worker_keeps_only_whole_backups(self):
        h, good = {"Authorization": f"Bearer {TOKEN}"}, "embron-2026-01-02-030405.tar.gz"
        for t in ({}, {"Authorization": "Bearer no"}):
            for m, p in (("GET", "/backups"), ("GET", "/backups/" + good), ("POST", "/backups/" + good)):
                self.assertEqual(call(self.wport, m, p, raw=b"x" if m == "POST" else None, headers=t)[0], 403)
        for n, sha in ((good, "0" * 64), (good, None), ("../app/server.py", backup.hashlib.sha256(b"x").hexdigest()), ("a.txt", backup.hashlib.sha256(b"x").hexdigest())):
            self.assertEqual(call(self.wport, "POST", "/backups/" + n, raw=b"x", headers={**h, **({"X-Sha256": sha} if sha else {})})[0], 400, n)
        self.assertEqual([n for n in (os.listdir(self.pc_backups) if os.path.isdir(self.pc_backups) else []) if "2026-01-02" in n], [])
        for n in ("..%2fapp%2fcadforge.json", "../app/cadforge.json", good):
            self.assertEqual(call(self.wport, "GET", "/backups/" + n, headers=h)[0], 404, n)
        self.assertGreater(json.loads(call(self.wport, "GET", "/health", headers=h)[1])["disks"][0]["total_gb"], 0)

    def test_other_pages_cannot_restore(self):
        for h in ({"Origin": "https://evil.example"}, {"Tailscale-Funnel-Request": "?1"}):
            self.assertEqual(call(self.port, "POST", "/api/s/backup/x/restore", {"name": "x"}, headers=h)[0], 403)
        self.assertEqual(call(self.port, "GET", "/api/s/backup/x/restore")[0], 404)


class Checks(unittest.TestCase):
    """When a message goes out, and when not."""

    @classmethod
    def setUpClass(cls):
        spec = importlib.util.spec_from_file_location("seg_backup", os.path.join(LAPTOP, "segments", "backup", "segment.py"))
        cls.s = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.s)

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.sent, self.kv, self.works = [], {}, True
        me = self

        class Ctx:
            conf = {"DATA_DIR": me.tmp.name, "CHECK_WATCH": "1", "BACKUP_HOUR": "3"}
            get = staticmethod(lambda k, d=None: json.loads(me.kv[k]) if k in me.kv else d)
            set = staticmethod(lambda k, v: me.kv.__setitem__(k, json.dumps(v)))
            base_url = staticmethod(lambda: "")
            notify = staticmethod(lambda text, title, **k: me.works and (me.sent.append((title, text)) or True))
        self.ctx = Ctx

    def tearDown(self):
        self.tmp.cleanup()

    def row(self, ok, id="queue", tell=True):
        return {"id": id, "name": id.title(), "ok": ok, "text": "text", "bg": "", "tell": tell and ok is False}

    def go(self, *rows, night=False):
        self.s.tell(self.ctx, list(rows), night)
        out, self.sent[:] = [t for t, _ in self.sent], []
        return out

    def test_told_once_and_once_when_over(self):
        bad, good = self.row(False), self.row(True)
        self.assertEqual([self.go(r) for r in (bad, bad, bad, bad, good, good)], [[], ["Embron: please check"], [], [], ["Embron: fixed"], []])

    def test_a_short_problem_is_not_told(self):
        self.assertEqual([self.go(self.row(x)) for x in (False, True, False, True)], [[]] * 4)

    def test_night_and_no_connection_wait(self):
        bad = self.row(False)
        self.assertEqual([self.go(bad, night=True) for _ in range(3)], [[]] * 3)
        self.works = False
        self.assertEqual(self.go(bad), [])
        self.works = True
        self.assertEqual(self.go(bad), ["Embron: please check"])

    def test_a_sleeping_pc_is_not_fixed(self):
        disk = self.row(False, "disk-c:")
        self.go(disk), self.go(disk)
        self.assertEqual(self.go(self.row(None, "worker")), [])                       # the PC sleeps: its disk is not in the list
        self.assertEqual(self.go(disk), [])
        self.assertEqual(self.go(self.row(True, "disk-c:")), ["Embron: fixed"])

    def test_only_shown(self):
        self.assertEqual([self.go(self.row(False, "lmstudio", tell=False)) for _ in range(3)], [[]] * 3)

    def test_switched_off(self):
        self.ctx.conf["CHECK_WATCH"] = "0"
        self.assertEqual([self.go(self.row(False)) for _ in range(3)], [[]] * 3)

    def test_why_it_stopped(self):
        p = os.path.join(self.tmp.name, "last-stop")
        for why, says in (("success", None), ("watchdog", "stopped answering"), ("exit-code", "crashed"), ("oom-kill", "out of memory")):
            self.kv.clear()
            with open(p, "w") as f:
                f.write(why + "\n")
            self.s.last_stop(self.ctx)
            self.s.tell_stop(self.ctx, False)
            self.s.tell_stop(self.ctx, False)
            self.assertFalse(os.path.exists(p))
            self.assertEqual(len(self.sent), 1 if says else 0, why)
            if says:
                self.assertIn(says, self.sent.pop()[1])

    def test_when_a_backup_is_due(self):
        for now, due in (((2026, 12, 25, 2, 59), (2026, 12, 24, 3, 0)), ((2026, 12, 25, 3, 0), (2026, 12, 25, 3, 0)), ((2027, 1, 1, 1, 0), (2026, 12, 31, 3, 0))):
            self.assertEqual(self.s.due(self.ctx, dt.datetime(*now).timestamp()), dt.datetime(*due).timestamp())


class Alive(unittest.TestCase):
    def test_systemd_hears_from_it(self):
        """The message that keeps the watchdog in embron.service quiet."""
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "notify")
            s = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
            s.bind(path)
            s.settimeout(10)
            conf, port = os.path.join(d, "c"), free_port()
            with open(conf, "w") as f:
                f.write(f'EMBRON_PORT={port}\nDATA_DIR="{d}/data"\n')
            p = subprocess.Popen([sys.executable, "-B", os.path.join(LAPTOP, "embron.py"), "--conf", conf], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                 env={**os.environ, "NOTIFY_SOCKET": path, "EMBRON_VOICE": "/none"})
            try:
                self.assertEqual(s.recv(100), b"WATCHDOG=1")
            finally:
                p.terminate()
                p.wait()
                s.close()


if __name__ == "__main__":
    unittest.main()
