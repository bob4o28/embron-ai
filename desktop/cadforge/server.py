"""CadForge worker - the desktop's job API for Embron (and Open WebUI).

    python server.py            (port and token from cadforge.json)

Answers only localhost, Tailscale (100.64.0.0/10) and private home networks, and always needs the token
(Authorization: Bearer <token>). Without a token in cadforge.json it does not start.

  GET  /health                    LM Studio up?, busy?, idle time, free VRAM
  POST /jobs     {"request": "...", "vision": true}  -> {"id": "..."}
                 "spec": {...} = sizes confirmed from a drawing (drawing.py), built without the model
  GET  /jobs                      recent jobs
  GET  /jobs/<id>                 status, log, report
  GET  /jobs/<id>/files/<name>    a result file (STEP, STL, PNG, PY, MD)
  POST /tasks    {"type": "drawing"|"image"|"edit"|"photos"|"book", ...}  -> {"id": "..."}  (see tasks.py)
  POST /jobs/<id>/cancel          stop a job at its next step
  POST /uploads/<batch>/<name>    raw file body; pass "upload": "<batch>" in a task to use the files
  POST /voice/hear                raw sound -> {"text"};  /voice/say {"text","lang","voice","speed"} -> WAV;  /voice/ready
  GET  /voice/sound/<id>/<from>   the rest of a WAV that was longer than one part
  POST /backups/<name>            keep a copy of Embron's notes and settings (X-Sha256: its checksum);  GET /backups, /backups/<name>
  POST /mode     {"hold": true}    CAD mode: keep every model off the graphics card until {"hold": false}; jobs wait in line
  POST /sleep                     put the desktop to sleep in 10 s (if allow_sleep)
"""
import ctypes, datetime, hmac, ipaddress, json, os, queue, re, secrets, shutil, socket, subprocess, sys, threading, time
import urllib.parse, urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import backup
import cadforge
import drawing
import llm
import tasks
import voice

CONF = cadforge.load_conf()
NETS = [ipaddress.ip_network(n) for n in ("127.0.0.0/8", "::1/128", "100.64.0.0/10", "fd7a:115c:a1e0::/48",
                                          "192.168.0.0/16", "10.0.0.0/8", "172.16.0.0/12")]
JOBS = {}            # id -> dict(status, request, created, lines, report, dir)
Q = queue.Queue()
LOCK = threading.Lock()
os.makedirs(CONF["jobs_dir"], exist_ok=True)
BACKUPS = CONF.get("backup_dir") or os.path.join(os.path.dirname(os.path.abspath(CONF["jobs_dir"])), "backups")
UPLOADS = os.path.join(CONF["jobs_dir"], "_uploads")
MAX_UPLOAD, MAX_JSON = 400 << 20, 4 << 20
SOUNDS, PART = {}, 192 << 10         # the last sentences, id -> WAV. Sent in parts: a virus scanner on the PC can stall a longer answer
VOICE = voice.VoiceBox()             # runs on the processor, so the graphics card stays free for the models


class Cancelled(BaseException):
    """Raised inside a job's log call after POST /jobs/<id>/cancel (BaseException, so a job's own
    `except Exception` can't swallow it)."""


def running():
    return any(j["status"] == "running" for j in list(JOBS.values()))


def working():
    """Is there work now? In CAD mode the jobs in line don't count: they start when it ends."""
    return running() or not llm.held() and any(j["status"] == "queued" for j in list(JOBS.values()))


def stop_if_cancelled(j):
    if j.get("cancel"):
        raise Cancelled()


def idle_seconds():
    """Seconds since the last keyboard/mouse input on this PC (Windows only)."""
    if os.name != "nt":
        return None
    class LII(ctypes.Structure):
        _fields_ = [("cbSize", ctypes.c_uint), ("dwTime", ctypes.c_uint)]
    lii = LII(); lii.cbSize = ctypes.sizeof(LII)
    if not ctypes.windll.user32.GetLastInputInfo(ctypes.byref(lii)):
        return None
    return (ctypes.windll.kernel32.GetTickCount() - lii.dwTime) / 1000.0


def lmstudio_models():
    try:
        with urllib.request.urlopen(CONF["lmstudio_url"].rstrip("/") + "/models", timeout=3) as r:
            return [m["id"] for m in json.load(r).get("data", [])]
    except Exception:
        return None


def load_old_jobs():
    for d in sorted(os.listdir(CONF["jobs_dir"]))[-50:]:
        p = os.path.join(CONF["jobs_dir"], d)
        rp = os.path.join(p, "report.json")
        if os.path.exists(rp):
            try:
                r = json.load(open(rp, encoding="utf-8"))
                JOBS[d] = {"id": d, "status": r.get("status"), "dir": p,
                           "request": r.get("request") or json.dumps(r.get("params") or {}),
                           "created": d, "lines": [], "report": r}
            except Exception:
                pass


def worker():
    while True:
        jid = Q.get()
        j = JOBS[jid]
        while llm.held() and not j.get("cancel"):
            time.sleep(0.5)
        if j.get("cancel"):
            j["status"] = "cancelled"
            continue
        j["status"] = "running"
        try:
            conf = dict(CONF)
            def log(line, j=j):
                j["lines"].append(line)
                stop_if_cancelled(j)
            if j.get("task"):
                def tlog(msg, j=j):
                    line = f"{datetime.datetime.now():%H:%M:%S} {msg}"
                    j["lines"].append(line)
                    with open(os.path.join(j["dir"], "log.txt"), "a", encoding="utf-8") as f:
                        f.write(line + "\n")
                    stop_if_cancelled(j)
                os.makedirs(j["dir"], exist_ok=True)
                batch = re.sub(r"[^\w-]", "", str(j["params"].get("upload") or ""))
                if batch:                          # only ever a folder inside UPLOADS: it is deleted after the job
                    j["params"]["upload_dir"] = os.path.join(UPLOADS, batch)
                j["report"] = tasks.run(j["task"], j["params"], j["dir"], tlog, conf)
            else:
                if j.get("vision") is False:
                    conf["vision"] = False
                spec = j.get("spec")
                if not spec or str(spec.get("extra") or "").strip():
                    tasks.free_comfy(conf, log)        # ComfyUI may still hold the GPU from an image job
                    try:
                        llm.make_room(conf, log=log)       # and so may a big model picked in the chat
                        llm.fetch(conf)
                    except (OSError, ValueError, subprocess.SubprocessError):
                        pass
                job = cadforge.Job(j["request"], j["dir"], conf, log=log, spec=spec)
                j["report"] = job.run()
            j["status"] = j["report"]["status"]
        except Cancelled:
            j["status"] = "cancelled"
            j["lines"].append("Stopped.")
        except Exception as e:
            j["status"] = "failed"
            j["lines"].append(f"crashed: {e}")
        if j.get("task") and j["params"].get("upload_dir"):
            shutil.rmtree(j["params"]["upload_dir"], ignore_errors=True)
        if llm.held():                             # CAD mode was turned on during this job: now the card can be emptied
            llm.HOLD["free"] = True
        Q.task_done()


class H(BaseHTTPRequestHandler):
    server_version, sys_version = "CadForge", ""
    timeout = 120                         # a caller that stops talking does not keep a thread

    def log_message(self, fmt, *a):
        pass

    def allowed(self):
        try:
            ip = ipaddress.ip_address(self.client_address[0].split("%")[0])
            if getattr(ip, "ipv4_mapped", None):
                ip = ip.ipv4_mapped
        except ValueError:
            return False
        if not any(ip in n for n in NETS):
            return False
        given = self.headers.get("Authorization") or ""
        return bool(CONF.get("token")) and hmac.compare_digest(given.encode(), f"Bearer {CONF['token']}".encode())

    def send(self, code, obj=None, body=None, ctype="application/json", extra=None):
        data = body if body is not None else json.dumps(obj).encode()
        if code == 200 and self.path.startswith("/voice/"):      # the caller hangs up, not we: a virus scanner on the PC can
            self.protocol_version = "HTTP/1.1"                   # lose the end of the sound when the line is closed right after it
            self.close_connection = False
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("X-Content-Type-Options", "nosniff")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        for i in range(0, len(data), 65536):      # in pieces: some virus scanners stall on one very big write
            self.wfile.write(data[i:i + 65536])

    def do_GET(self):
        if not self.allowed():
            return self.send(403, {"error": "forbidden"})
        p = self.path.split("?")[0].rstrip("/")
        if p == "/health":
            models, gpu = lmstudio_models(), cadforge.gpu_info()
            return self.send(200, {"ok": True, "lmstudio": models is not None, "models": models or [],
                                   "busy": working(), "hold": llm.held(), "model_in": llm.USED["model"], "voice": voice.installed(),
                                   "queue": Q.qsize(), "idle_s": idle_seconds(), "vram_free_mb": gpu and gpu["free_mb"], "gpu": gpu,
                                   "inbox": CONF.get("inbox_dir"), "disks": backup.disks([os.environ.get("SystemDrive", "") + os.sep, CONF["jobs_dir"]]),
                                   "tasks": ["cad"] + sorted(tasks.RUNNERS),
                                   "uses": {"cad": CONF["model"], "vision": CONF.get("vision_model") or CONF["model"],
                                            "image": re.sub(r"\.(safetensors|gguf)$", "", os.path.basename(tasks.cfg(CONF, "image_model")))}, "host": os.environ.get("COMPUTERNAME")})
        if p == "/llm/models":
            try:
                return self.send(200, {"models": llm.models(CONF)})
            except (OSError, ValueError):
                return self.send(503, {"error": "LM Studio is not answering"})
        if p == "/jobs":
            rows = sorted(JOBS.values(), key=lambda j: j["id"], reverse=True)[:30]
            return self.send(200, [{"id": j["id"], "status": j["status"], "request": j["request"]} for j in rows])
        if p == "/backups":
            return self.send(200, [{**b, "sha256": backup.digest(os.path.join(BACKUPS, b["name"]))} for b in backup.listing(BACKUPS)])
        if p.startswith("/backups/") and backup.good_name(p[9:]) and os.path.isfile(os.path.join(BACKUPS, p[9:])):
            with open(os.path.join(BACKUPS, p[9:]), "rb") as f:
                return self.send(200, body=f.read(), ctype="application/gzip")
        m = re.fullmatch(r"/voice/sound/([0-9a-f]{16})/(\d{1,9})", p)
        if m and m.group(1) in SOUNDS:
            at = int(m.group(2))
            return self.send(200, body=SOUNDS[m.group(1)][at:at + PART], ctype="application/octet-stream")
        m = re.fullmatch(r"/jobs/([\w-]+)", p)
        if m and m.group(1) in JOBS:
            j = JOBS[m.group(1)]
            return self.send(200, {"id": j["id"], "status": j["status"], "request": j["request"],
                                   "log": j["lines"][-40:], "report": j.get("report")})
        m = re.fullmatch(r"/jobs/([\w-]+)/files/([\w.-]+)", p)
        if m and m.group(1) in JOBS:
            f = os.path.join(JOBS[m.group(1)]["dir"], m.group(2))
            if os.path.isfile(f):
                ext = os.path.splitext(f)[1].lower()
                ctype = {".png": "image/png", ".json": "application/json", ".md": "text/markdown",
                         ".jpg": "image/jpeg", ".py": "text/plain", ".txt": "text/plain"}.get(ext, "application/octet-stream")
                return self.send(200, body=open(f, "rb").read(), ctype=ctype)
        return self.send(404, {"error": "not found"})

    def chat(self, body):
        """Pass a chat on to LM Studio and stream the answer back."""
        started = []

        def write(data):
            if not started:
                started.append(1)
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.end_headers()
            self.wfile.write(data)
            self.wfile.flush()

        try:
            bad = llm.chat(CONF, body, write, working)
        except OSError:                   # cancelled in the app
            return
        if bad:
            self.send(bad[0], {"error": bad[1]})

    def speech(self, p, n):
        """The voice for the laptop. The sound is not kept."""
        if n > (32000 * 61 if p == "/voice/hear" else 20000):
            return self.send(413, {"error": "too big"})
        raw, has = self.rfile.read(n), voice.installed()
        try:
            if p == "/voice/hear" and has["hear"]:
                return self.send(200, {"text": VOICE.hear(raw)})
            if p == "/voice/ready" and any(has.values()):
                VOICE.ready()
                return self.send(200, {"ok": True})
            if p == "/voice/say" and has["speak"]:
                q = json.loads(raw)
                sound, sid = VOICE.say(str(q["text"])[:1000], "bg" if q.get("lang") == "bg" else "en", min(9, max(0, int(q.get("voice") or 0))),
                                                     min(2.0, max(0.5, float(q.get("speed") or 1)))), secrets.token_hex(8)
                if len(sound) > PART:
                    SOUNDS[sid] = sound
                    for old in list(SOUNDS)[:-6]:
                        SOUNDS.pop(old, None)
                return self.send(200, body=sound[:PART], ctype="application/octet-stream", extra={"X-Sound": f"{sid} {len(sound)}"})
        except (ValueError, KeyError, TypeError):
            return self.send(400, {"error": "bad request"})
        except (RuntimeError, OSError) as e:
            return self.send(500, {"error": str(e)})
        return self.send(404, {"error": "the voice is not installed on this PC"})

    def do_POST(self):
        if not self.allowed():
            return self.send(403, {"error": "forbidden"})
        n = self.headers.get("Content-Length") or "0"
        n = int(n) if n.isdecimal() else -1
        if not 0 <= n <= (MAX_UPLOAD if self.path.startswith(("/uploads/", "/backups/")) else MAX_JSON):
            return self.send(413, {"error": "too big"})
        m = re.fullmatch(r"/uploads/([\w-]+)/([^/]+)", self.path)
        if m:
            name = re.sub(r"[^\w. ()-]+", "_", urllib.parse.unquote(m.group(2))).lstrip(".") or "file"
            d = os.path.join(UPLOADS, m.group(1))
            os.makedirs(d, exist_ok=True)
            with open(os.path.join(d, name), "wb") as f:
                while n > 0:
                    chunk = self.rfile.read(min(n, 1 << 20))
                    if not chunk:
                        break
                    f.write(chunk)
                    n -= len(chunk)
            return self.send(200, {"ok": n == 0, "name": name})
        if self.path.startswith("/backups/"):
            try:
                backup.receive(BACKUPS, self.path[9:], self.rfile.read, n, self.headers.get("X-Sha256"))
                backup.prune(BACKUPS)
            except (ValueError, OSError) as e:
                return self.send(400, {"error": str(e)})
            return self.send(200, {"ok": True})
        if self.path in ("/voice/hear", "/voice/say", "/voice/ready"):
            return self.speech(self.path, n)
        try:
            body = json.loads(self.rfile.read(n) or b"{}")
        except ValueError:
            body = None
        if not isinstance(body, dict):
            return self.send(400, {"error": "bad json"})
        p = self.path.rstrip("/")
        if p == "/llm/chat":
            return self.chat(body)
        if p == "/llm/free":
            if working():
                return self.send(409, {"error": "The PC is working on a job. Its models leave the graphics card when it is done."})
            return self.send(200, {"free_mb": llm.free_now(CONF)})
        if p == "/mode":
            if not isinstance(body.get("hold"), bool):
                return self.send(400, {"error": "hold must be true or false"})
            mb = llm.hold(CONF, body["hold"], running)
            if body["hold"]:
                VOICE.used = 0.0                   # the voice program stops too, its memory is free within a minute; the laptop speaks
            return self.send(200, {"hold": llm.held(), "free_mb": mb, "busy": running() or bool(llm.ASKING[0])})
        if p == "/jobs":
            text = str(body.get("request") or "").strip()
            if not text or len(text) > 4000:
                return self.send(400, {"error": "request missing or too long"})
            spec = body.get("spec")
            if spec is not None and not drawing.is_spec(spec):
                return self.send(400, {"error": "bad spec"})
            with LOCK:
                jid = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
                while jid in JOBS:
                    jid += "x"
                JOBS[jid] = {"id": jid, "status": "queued", "request": text, "created": jid, "lines": [],
                             "dir": os.path.join(CONF["jobs_dir"], jid), "vision": body.get("vision", True), "spec": spec}
            Q.put(jid)
            return self.send(200, {"id": jid, "status": "queued"})
        if p == "/tasks":
            kind = str(body.get("type") or "")
            body.pop("upload_dir", None)           # the worker sets this itself, from "upload"
            if kind not in tasks.RUNNERS:
                return self.send(400, {"error": f"type must be one of {', '.join(tasks.RUNNERS)}"})
            with LOCK:
                jid = datetime.datetime.now().strftime("%Y%m%d-%H%M%S") + "-" + kind
                while jid in JOBS:
                    jid += "x"
                JOBS[jid] = {"id": jid, "status": "queued", "request": json.dumps(body, ensure_ascii=False)[:300],
                             "created": jid, "lines": [], "dir": os.path.join(CONF["jobs_dir"], jid),
                             "task": kind, "params": body}
            Q.put(jid)
            return self.send(200, {"id": jid, "status": "queued"})
        m = re.fullmatch(r"/jobs/([\w-]+)/cancel", p)
        if m and m.group(1) in JOBS:
            JOBS[m.group(1)]["cancel"] = True
            return self.send(200, {"ok": True})
        if p == "/sleep":
            if not CONF.get("allow_sleep"):
                return self.send(403, {"error": "allow_sleep is off in cadforge.json"})
            if working():
                return self.send(409, {"error": "busy"})
            ps = "Start-Sleep 10; Add-Type -AssemblyName System.Windows.Forms; [System.Windows.Forms.Application]::SetSuspendState('Suspend', $false, $false)"
            subprocess.Popen(["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-Command", ps],
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            return self.send(200, {"ok": True, "sleeping_in_s": 10})
        return self.send(404, {"error": "not found"})


class Server(ThreadingHTTPServer):
    daemon_threads = True

    def shutdown_request(self, request):
        """Close gently: Windows drops the end of a big file if the socket is closed while it is still being sent."""
        try:
            request.shutdown(socket.SHUT_WR)
            request.settimeout(10)
            for _ in range(2000):
                if not request.recv(65536):
                    break
        except OSError:
            pass
        self.close_request(request)


def main():
    if len(str(CONF.get("token") or "")) < 16:
        raise SystemExit("There is no token of 16 characters or more in cadforge.json. Run install-cadforge.ps1: it makes one.")
    load_old_jobs()
    threading.Thread(target=worker, daemon=True).start()
    threading.Thread(target=VOICE.rest, daemon=True).start()
    threading.Thread(target=llm.give_back, args=(CONF, working, running), daemon=True).start()
    srv = Server((CONF.get("bind", "0.0.0.0"), int(CONF["port"])), H)
    print(f"CadForge worker on :{CONF['port']}  jobs in {CONF['jobs_dir']}  model {CONF['model']}", flush=True)
    srv.serve_forever()


if __name__ == "__main__":
    main()
