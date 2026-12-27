#!/usr/bin/env python3
"""embron - the always-on home platform on the laptop.

Embron is a CORE plus SEGMENTS. A segment (CAD parts, Pictures, Photos, Notes ...) is one folder
in segments/ with a segment.json, usually a segment.py, and if it wants its own screen a ui.js.
The core gives every segment the same things, so a new one only brings what is special to it:

  jobs       a queue that survives restarts, with live steps, progress, cancel and results
  machines   waking the AI desktop, running work on it, letting it sleep again
  files      uploads from the phone, result files, pictures and a 3D viewer
  the app    a screen, forms made from segment.json, a place in the menu and in the chat
  memory     the notes, chats, settings and a key-value store
  phone      ntfy messages both ways (topic "embron")
  voice      reading aloud and listening, on this laptop or on the PC while it is awake (voice.py; optional)

Python 3 standard library only. Answers only Tailscale and localhost (ALLOW_LAN=1 adds the LAN).

    python3 embron.py --conf /etc/embron.conf      run it
    python3 embron.py --new weather "Weather"       start a new segment from the template
    python3 embron.py --check                       check that every segment loads

How to write a segment: segments/README.md
"""
import argparse, base64, http.client, importlib.util, ipaddress, json, os, queue, re, secrets, shutil, socket, sqlite3, subprocess
import struct, sys, threading, time, traceback, urllib.error, urllib.parse, urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import voice

HERE = os.path.dirname(os.path.abspath(__file__))
TAILNET = [ipaddress.ip_network(n) for n in ("100.64.0.0/10", "fd7a:115c:a1e0::/48", "127.0.0.0/8", "::1/128")]
LAN = [ipaddress.ip_network(n) for n in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")]
C = {}
SEGMENTS = {}                     # id -> Segment, in menu order
SEGMENT_ERRORS = {}               # folder -> why it did not load (shown in the app)
LISTENERS = set()                 # one queue per open app (live updates)
VERSION = "4.6"
STARTED = time.time()
DB_LOCK = threading.Lock()
DB_OPEN = {}                                          # path: connection
WAKE = {"desktop": threading.Event(), "laptop": threading.Event()}   # poke a lane when a job is added
STATE = {"woke_desktop_at": 0.0, "last_job_end": time.time(), "desktop": None, "desktop_seen": 0.0, "sent_ids": set(),
         "cancel": set(), "partial": {}, "pc_voice_off": 0.0, "ready": None, "crashes": {}, "phone_error": None}

# CAD mode: the person has the PC's whole graphics card for CAD or a game, until they bring Embron back
WAITS = "CAD mode is on. This starts when you bring Embron back."
KEPT = {"en": "CAD mode is on, so the chat model stays off the graphics card. Say \"Embron back\" to turn it off, then ask again.",
        "bg": "CAD режимът е включен и чат моделът не използва видеокартата. Кажи \"върни Емброн\", за да го изключиш, и попитай пак."}

SYSTEM_ROUTE = ("You route a message to one segment of a home assistant. Segments:\n{segments}\n"
                "Pick the one that should handle the LAST message. If none fits well, pick ask.\n"
                "follow_up is true only if the last message asks to change the result of the previous job "
                "(for example 'make the holes 8 mm' after a part was made).")

# name in the app -> number in the model. The first one is used until you pick another
VOICES = {**{f"Male {i}": v for i, v in enumerate((6, 7, 9, 8, 5), 1)}, **{f"Female {i + 1}": i for i in range(5)}}
SPEEDS = {"Slow": 0.86, "Normal": 1.0, "Fast": 1.2}

# Settings people can change in the app. Everything else stays in /etc/embron.conf.
CORE_SETTINGS = [
    {"key": "AUTO_SLEEP_MIN", "label": "Put the desktop to sleep after", "unit": "idle minutes", "type": "number",
     "help": "Only if Embron woke it. 0 turns it off."},
    {"key": "CHAT_MODEL", "label": "Model for new chats", "type": "model", "help": "You can pick another one inside each chat."},
    {"key": "CHAT_THINK", "label": "Think before answering in new chats", "type": "switch", "help": "Better with numbers, but slower."},
    {"key": "MODEL_ROLES", "label": "What each model is for", "type": "long",
     "help": "Embron says this when you ask about its models. One line for each: model = what for, e.g. qwen/qwen3.5-9b = everyday questions"},
    {"key": "GPU_IDLE_MIN", "label": "Free the graphics card after", "unit": "idle minutes", "type": "number",
     "help": "The chat model then leaves it. It needs about 10 seconds to come back. A game or another program that needs the memory gets it at once."},
    {"key": "TALK_WAKES", "label": "Opening Talk wakes the PC", "type": "switch", "help": "The PC and the chat model get ready while you start to speak."},
    {"key": "VOICE_PC", "label": "Use the PC for the voice while it is awake", "type": "switch", "help": "Faster. The laptop takes over when the PC sleeps."},
    {"key": "BRIEF_LANG", "label": "Language of the briefing", "type": "choice", "style": "buttons", "options": ["English", "Български"]},
    {"key": "VOICE", "label": "Voice", "type": "choice", "options": list(VOICES), "help": "Each voice speaks English and Bulgarian."},
    {"key": "VOICE_SPEED", "label": "How fast it speaks", "type": "choice", "style": "buttons", "options": list(SPEEDS)},
    {"key": "KEEP_DAYS", "label": "Delete result files after", "unit": "days", "type": "number", "help": "0 keeps everything."},
    {"key": "NTFY_ATTACH", "label": "Show pictures in phone notifications", "type": "switch"},
]


# ------------------------------------------------------------------ config / db
def load_conf(path):
    conf = {"EMBRON_PORT": "8095", "ALLOW_LAN": "0", "DATA_DIR": "/srv/embron",
            "DESKTOP_IP": "", "DESKTOP_MAC": "", "WOL_BROADCAST": "255.255.255.255",
            "WAKE_CMD": "", "CADFORGE_URL": "", "CADFORGE_TOKEN": "",
            "LMSTUDIO_URL": "", "CHAT_MODEL": "qwen/qwen3.5-9b",
            "NTFY_URL": "", "NTFY_TOKEN": "", "NTFY_TOPIC": "embron",
            "NTFY_ATTACH": "1", "KEEP_DAYS": "0", "PUBLIC_URL": "", "AUTO_SLEEP_MIN": "20",
            "BOOT_WAIT_S": "240", "SEGMENTS_OFF": "", "LINKS": "", "CHAT_THINK": "1", "OWNER_NAME": "",
            "VOICE": next(iter(VOICES)), "VOICE_SPEED": "Normal", "BRIEF_LANG": "English",
            "MODEL_ROLES": "", "GPU_IDLE_MIN": "3", "TALK_WAKES": "1", "VOICE_PC": "1"}
    try:
        for line in open(path, encoding="utf-8-sig"):
            m = re.match(r'\s*([A-Z_][A-Z0-9_]*)=(?:"([^"]*)"|\'([^\']*)\'|([^\s#]*))', line)
            if m:
                conf[m.group(1)] = next(g for g in m.groups()[1:] if g is not None)
    except OSError:
        pass
    if not conf["CADFORGE_URL"] and conf["DESKTOP_IP"]:
        conf["CADFORGE_URL"] = f"http://{conf['DESKTOP_IP']}:6710"
    conf["WOL_BROADCAST"] = conf["WOL_BROADCAST"] or "255.255.255.255"
    if conf["DESKTOP_IP"] and conf["LMSTUDIO_URL"].startswith(f"http://{conf['DESKTOP_IP']}:"):
        conf["LMSTUDIO_URL"] = ""         # LM Studio on the desktop is always reached through the worker, which has a token
    return conf


def db():
    """The one open database; use it only inside DB_LOCK. It stays open: closing it makes the disk write everything at once."""
    path = os.path.join(C["DATA_DIR"], "embron.db")
    if path not in DB_OPEN:
        con = sqlite3.connect(path, timeout=10, check_same_thread=False)
        con.row_factory = sqlite3.Row
        con.execute("PRAGMA synchronous=NORMAL")      # safe with WAL (below), and a step of a job need not wait for the disk
        DB_OPEN[path] = con
    return DB_OPEN[path]


def db_init():
    os.makedirs(os.path.join(C["DATA_DIR"], "jobs"), exist_ok=True)
    with DB_LOCK, db() as con:
        con.execute("PRAGMA journal_mode=WAL")
        con.execute("""CREATE TABLE IF NOT EXISTS jobs (id INTEGER PRIMARY KEY AUTOINCREMENT,
            kind TEXT, text TEXT, status TEXT, source TEXT, created REAL, updated REAL,
            remote_id TEXT, result TEXT, files TEXT)""")
        con.execute("CREATE TABLE IF NOT EXISTS kv (k TEXT PRIMARY KEY, v TEXT)")
        con.execute("""CREATE TABLE IF NOT EXISTS notes (id INTEGER PRIMARY KEY AUTOINCREMENT,
            text TEXT, created REAL, source TEXT)""")
        con.execute("CREATE TABLE IF NOT EXISTS settings (k TEXT PRIMARY KEY, v TEXT)")
        con.execute("""CREATE TABLE IF NOT EXISTS links (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT, url TEXT)""")
        con.execute("""CREATE TABLE IF NOT EXISTS chats (id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT, created REAL, updated REAL)""")
        con.execute("""CREATE TABLE IF NOT EXISTS messages (id INTEGER PRIMARY KEY AUTOINCREMENT,
            chat INTEGER, role TEXT, text TEXT, job INTEGER, created REAL)""")
        have = {r["name"] for r in con.execute("PRAGMA table_info(jobs)")}
        for col, typ in (("params", "TEXT"), ("log", "TEXT"), ("progress", "REAL"), ("facts", "TEXT"), ("chat", "INTEGER")):
            if col not in have:                       # databases made by an older version
                con.execute(f"ALTER TABLE jobs ADD COLUMN {col} {typ}")
        have = {r["name"] for r in con.execute("PRAGMA table_info(chats)")}
        for col, typ in (("model", "TEXT"), ("think", "INTEGER")):
            if col not in have:
                con.execute(f"ALTER TABLE chats ADD COLUMN {col} {typ}")
        # jobs that were mid-way when Embron stopped go back in the queue; a segment that keeps
        # remote_id picks its desktop job up again, others start over
        con.execute("UPDATE jobs SET status='queued' WHERE status IN ('waking','running')")


def sql(query, args=(), one=False):
    with DB_LOCK, db() as con:
        cur = con.execute(query, args)
        if not query.lstrip().upper().startswith("SELECT"):
            return cur.lastrowid
        rows = [dict(r) for r in cur.fetchall()]
    return (rows[0] if rows else None) if one else rows


def replace_db(path):
    """Put the contents of another database in place of the one in use, all of it or nothing. Restart afterwards."""
    src = sqlite3.connect(path)
    try:
        with DB_LOCK:
            src.backup(db())
    finally:
        src.close()


def kv_get(k, default=None):
    r = sql("SELECT v FROM kv WHERE k=?", (k,), one=True)
    return r["v"] if r else default


def kv_set(k, v):
    sql("INSERT OR REPLACE INTO kv VALUES (?,?)", (k, str(v)))


def emit(kind, data):
    """Tell every open app that something changed (GET /api/events)."""
    for q in list(LISTENERS):
        try:
            q.put_nowait((kind, data))
        except queue.Full:
            LISTENERS.discard(q)


def public_job(j):
    """A job as the app and the API see it."""
    j = dict(j)
    j["files"] = json.loads(j["files"] or "[]")
    j["file_urls"] = [f"/files/{j['id']}/{urllib.parse.quote(n)}" for n in j["files"]]
    for k, empty in (("params", {}), ("log", []), ("facts", [])):
        j[k] = json.loads(j.get(k) or "null") or empty
    if j["id"] in STATE["partial"]:
        j["result"] = STATE["partial"][j["id"]]
    j.pop("remote_id", None)
    return j


def lane_of(kind):
    """GPU work takes turns; work that only needs the laptop doesn't wait behind it."""
    seg = SEGMENTS.get(kind)
    return "laptop" if seg and "desktop" not in seg.needs else "desktop"


def add_job(kind, text, source, params=None, chat=None):
    jid = sql("INSERT INTO jobs (kind,text,status,source,created,updated,params,chat) VALUES (?,?,?,?,?,?,?,?)",
              (kind, text, "queued", source, time.time(), time.time(), json.dumps(params or {}), chat))
    WAKE[lane_of(kind)].set()
    emit("job", public_job(get_job(jid)))
    return jid


def update_job(jid, **kw):
    for k in ("files", "facts", "log", "params"):
        if k in kw and not isinstance(kw[k], (str, type(None))):
            kw[k] = json.dumps(kw[k], ensure_ascii=False)
    kw["updated"] = time.time()
    cols = ",".join(f"{k}=?" for k in kw)
    sql(f"UPDATE jobs SET {cols} WHERE id=?", (*kw.values(), jid))
    row = get_job(jid)
    if row:
        emit("job", public_job(row))


def job_log(jid, lines):
    """Show the newest steps of a job in the app. A line with "2/5" in it also moves the progress bar."""
    lines = [str(x)[:300] for x in lines][-60:]
    prog = None
    for ln in lines:
        m = re.search(r"(?<![\d/])(\d+)/(\d+)(?![\d/])", ln)
        if m and 0 < int(m.group(2)) <= 10000 and int(m.group(1)) <= int(m.group(2)):
            n = int(m.group(1)) - (1 if re.search(r"queued|starting", ln, re.I) else 0)      # "3/4 queued" = two are done
            prog = max(n, 0) / int(m.group(2))
    update_job(jid, log=lines, progress=prog, result=lines[-1] if lines else None)


class Cancelled(Exception):
    pass


def check_cancel(jid):
    if jid in STATE["cancel"]:
        raise Cancelled()


def cancel_job(jid):
    j = get_job(jid)
    if not j or j["status"] not in ("queued", "waking", "running"):
        return False
    if j["status"] == "queued":
        update_job(jid, status="cancelled", result="Cancelled before it started.")
        return True
    STATE["cancel"].add(jid)
    if j["remote_id"]:
        try:
            cf(f"/jobs/{j['remote_id']}/cancel", {}, timeout=5)
        except Exception:
            pass
    return True


def delete_job(jid):
    sql("DELETE FROM jobs WHERE id=?", (jid,))
    shutil.rmtree(os.path.join(C["DATA_DIR"], "jobs", str(jid)), ignore_errors=True)
    emit("job-deleted", {"id": jid})


def get_jobs(limit=30, kind=None, before=None):
    q, a = "SELECT * FROM jobs WHERE 1=1", []
    if kind:
        q, a = q + " AND kind=?", a + [kind]
    if before:
        q, a = q + " AND id<?", a + [before]
    return sql(q + " ORDER BY id DESC LIMIT ?", (*a, limit))


def get_job(jid):
    return sql("SELECT * FROM jobs WHERE id=?", (jid,), one=True)


def pending_count():
    return sql("SELECT COUNT(*) AS n FROM jobs WHERE status IN ('queued','waking','running')", one=True)["n"]


# ------------------------------------------------------------------ http / llm / phone
def http_json(url, data=None, headers=None, timeout=10, method=None):
    h = {"Content-Type": "application/json", **(headers or {})}
    body = json.dumps(data).encode() if data is not None else None
    req = urllib.request.Request(url, data=body, headers=h, method=method)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)


def cf(path, data=None, timeout=10, raw=False):
    """Call the desktop worker (CadForge server: CAD and the other desktop tasks)."""
    h = {"Authorization": f"Bearer {C['CADFORGE_TOKEN']}"} if C["CADFORGE_TOKEN"] else {}
    if not C["CADFORGE_URL"]:
        raise RuntimeError("the desktop's address is not set: DESKTOP_IP in /etc/embron.conf")
    url = C["CADFORGE_URL"].rstrip("/") + path
    if raw:
        with urllib.request.urlopen(urllib.request.Request(url, headers=h), timeout=timeout) as r:
            return r.read()
    return http_json(url, data, h, timeout)


def llm(messages, max_tokens=1200, schema=None, temperature=0.4, model=None, on_stage=None):
    """One answer from a model on the desktop, as text (or as an object, when a JSON schema is given)."""
    text = llm_stream(messages, None, max_tokens, temperature, model=model, schema=schema, on_stage=on_stage)
    return json.loads(text) if schema else text


def llm_stream(messages, on_text, max_tokens=1600, temperature=0.4, think=False, model=None, schema=None, on_stage=None, gentle=False):
    """Like llm(), but calls on_text(all text so far) while the model writes, and about every 2 s while it is still
    loading or thinking (so a segment can check for Cancel there). on_stage gets "loading" and then "thinking".
    gentle: don't load the model when the PC's graphics card is in use for something else (raises RuntimeError then)."""
    body = {"model": model or C["CHAT_MODEL"], "messages": messages, "max_tokens": max_tokens + (4000 if think else 0),
            "temperature": temperature, "reasoning_effort": "medium" if think else "none"}
    keep = int(min(720, max(1, float(C["GPU_IDLE_MIN"] or 3))) * 60)
    if schema:
        body["response_format"] = {"type": "json_schema", "json_schema": {"name": "reply", "strict": True, "schema": schema}}
    h = {"Content-Type": "application/json"}
    if C["LMSTUDIO_URL"]:                 # another OpenAI-style server, set by hand in /etc/embron.conf
        url, body = C["LMSTUDIO_URL"].rstrip("/") + "/chat/completions", {**body, "stream": True, "ttl": keep}
    else:
        body.update(keep_s=keep, gentle=gentle)
        url, h["Authorization"] = C["CADFORGE_URL"].rstrip("/") + "/llm/chat", f"Bearer {C['CADFORGE_TOKEN']}"
    text, stage = "", None
    clean = lambda t: re.sub(r"<think>.*?(</think>|$)", "", t, flags=re.S).strip()
    try:
        with urllib.request.urlopen(urllib.request.Request(url, data=json.dumps(body).encode(), headers=h), timeout=1200) as r:
            for raw in r:
                line = raw.decode("utf-8", "replace").strip()
                if line.startswith("data:") and line != "data: [DONE]":
                    ev = json.loads(line[5:])
                    if ev.get("error"):
                        err = ev["error"]
                        raise RuntimeError(f"LM Studio: {err.get('message') if isinstance(err, dict) else err}")
                    now = ev.get("stage") or "thinking"
                    if now != stage:
                        stage = now
                        if on_stage:
                            on_stage(stage)
                    for ch in ev.get("choices") or []:
                        text += (ch.get("delta") or {}).get("content") or ""
                if on_text and line:
                    on_text(clean(text))
    except urllib.error.HTTPError as e:
        try:
            why = json.loads(e.read()).get("error")
        except ValueError:
            why = None
        if e.code == 404 and why == "not found":
            why = "The worker on the PC is an older version. Run install-cadforge.ps1 from the newest kit there."
        raise RuntimeError(str(why or f"the desktop answered {e.code}")) from None
    except urllib.error.URLError as e:
        raise RuntimeError(f"The PC did not take the question ({e.reason}). Check that it is on, then try again.") from None
    except ConnectionError:
        raise RuntimeError("The connection to the PC broke while it was answering. Try again.") from None
    return clean(text)


def chat_models():
    """The models a chat can use. Remembers the last list, so you can pick one while the desktop sleeps."""
    try:
        rows, live = cf("/llm/models", timeout=8)["models"], True
        kv_set("models", json.dumps(rows))
    except Exception:
        rows, live = json.loads(kv_get("models") or "[]"), False
    return {"models": rows, "live": live, "default": C["CHAT_MODEL"], "think": C["CHAT_THINK"] == "1"}


def model_info(mid):
    return next((m for m in json.loads(kv_get("models") or "[]") if m["id"] == mid), None)


def chat_prefs(chat):
    """(model, think) of a chat; without a chat, or when nothing was picked, the ones from Settings."""
    c = sql("SELECT model,think FROM chats WHERE id=?", (chat,), one=True) if chat else None
    model = (c or {}).get("model") or C["CHAT_MODEL"]
    think = C["CHAT_THINK"] == "1" if not c or c["think"] is None else bool(c["think"])
    m = model_info(model)
    return model, think and (m is None or m["think"])


def set_chat_prefs(chat, body):
    if body.get("model"):
        rows = json.loads(kv_get("models") or "[]")
        if rows and not any(m["id"] == body["model"] for m in rows):
            raise ValueError("That model is not in LM Studio any more.")
        sql("UPDATE chats SET model=? WHERE id=?", (str(body["model"])[:200], chat))
    if body.get("think") is not None:
        sql("UPDATE chats SET think=? WHERE id=?", (1 if body["think"] else 0, chat))


def small_model(mid):
    """Under 3 billion parameters: fine for a quick chat, too weak to sort messages."""
    m = re.fullmatch(r"([\d.]+)([BM])", str((model_info(mid) or {}).get("params") or ""))
    return bool(m) and float(m.group(1)) * (1 if m.group(2) == "B" else 0.001) < 3


def notify(text, title="Embron", click=None, tags="robot", attach=None):
    if not C["NTFY_URL"]:
        return
    if not title.isascii():       # HTTP headers are ASCII; ntfy reads RFC 2047 for UTF-8 titles
        title = "=?UTF-8?B?" + base64.b64encode(title.encode()).decode() + "?="
    h = {"Title": " ".join(title.split()), "Tags": tags}
    if C["NTFY_TOKEN"]:
        h["Authorization"] = f"Bearer {C['NTFY_TOKEN']}"
    if click:
        h["Click"] = click
    if attach:
        h["Attach"] = attach      # the phone fetches the picture from Embron over Tailscale
    try:
        req = urllib.request.Request(f"{C['NTFY_URL'].rstrip('/')}/{C['NTFY_TOPIC']}",
                                     data=text[:3800].encode(), headers=h)
        with urllib.request.urlopen(req, timeout=10) as r:
            mid = json.load(r).get("id")
            if mid:
                STATE["sent_ids"].add(mid)
        STATE["phone_error"] = None
        return True
    except Exception as e:
        STATE["phone_error"] = str(e)
        print("ntfy send failed:", e, flush=True)


def base_url():
    return (C["PUBLIC_URL"] or f"http://{socket.gethostname()}:{C['EMBRON_PORT']}").rstrip("/")


def job_url(jid):
    return f"{base_url()}/#/jobs/{jid}"


# ------------------------------------------------------------------ notes (shared memory)
def note_add(text, source="embron"):
    return sql("INSERT INTO notes (text,created,source) VALUES (?,?,?)", (text.strip(), time.time(), source))


def note_find(query="", limit=8):
    """Notes that share the most words with the query (newest first on ties); all notes if no query."""
    rows = sql("SELECT * FROM notes ORDER BY id DESC")
    if not query:
        return rows[:limit]
    words = set(re.findall(r"\w{3,}", query.lower()))
    scored = [(len(words & set(re.findall(r"\w{3,}", r["text"].lower()))), r) for r in rows]
    return [r for s, r in sorted(scored, key=lambda x: -x[0]) if s > 0][:limit]


# ------------------------------------------------------------------ desktop power
def held():
    """Is CAD mode on? The worker on the PC decides; this is what it said last."""
    return bool((STATE["desktop"] or {}).get("hold"))


def waits(job):
    """In CAD mode work for the graphics card waits in line. A question doesn't: it is refused at once, because
    nobody wants the answer hours later."""
    return job["kind"] not in ("ask", "auto") and lane_of(job["kind"]) == "desktop"


def desktop_health():
    try:
        h = cf("/health", timeout=4)
    except Exception:
        h = None
    changed = any((h or {}).get(k) != (STATE["desktop"] or {}).get(k) for k in ("ok", "busy", "lmstudio", "model_in", "hold"))
    was = held()
    STATE["desktop"], STATE["desktop_seen"] = h, time.time()
    if was and not held():
        WAKE["desktop"].set()                                # what waited in line can start
    if changed:
        emit("status", status())
    return h


def send_wol():
    mac = re.sub(r"[^0-9A-Fa-f]", "", C["DESKTOP_MAC"])
    if len(mac) == 12:
        pkt = b"\xff" * 6 + bytes.fromhex(mac) * 16
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        for _ in range(3):
            s.sendto(pkt, (C["WOL_BROADCAST"], 9))
            time.sleep(0.3)
        s.close()
    if C["WAKE_CMD"]:
        subprocess.run(C["WAKE_CMD"], shell=True, timeout=30, capture_output=True)


def ensure_desktop(jid=None):
    """Make sure the desktop worker and LM Studio answer; raises RuntimeError if they don't."""
    h = STATE["desktop"]
    if h and h.get("lmstudio") and time.time() - STATE["desktop_seen"] < 25:      # asked a moment ago: don't spend time on it again
        return True
    h = desktop_health()
    if h and h.get("lmstudio"):
        return True
    if jid:
        update_job(jid, status="waking", result="Waking the desktop.")
    if not h:
        if not C["DESKTOP_MAC"] and not C["WAKE_CMD"]:
            raise RuntimeError("the desktop is off and DESKTOP_MAC / WAKE_CMD is not set in /etc/embron.conf")
        send_wol()
        STATE["woke_desktop_at"] = time.time()
    deadline = time.time() + int(C["BOOT_WAIT_S"])
    while time.time() < deadline:
        time.sleep(5)
        if jid:
            check_cancel(jid)
        h = desktop_health()
        if h and h.get("lmstudio"):
            if jid:
                update_job(jid, status="running")
            return True
        if not h and int(time.time()) % 60 < 5:
            send_wol()
    raise RuntimeError(f"the desktop did not come up (worker or LM Studio not answering) within {C['BOOT_WAIT_S']} s")


def status():
    h = STATE["desktop"]
    return {"desktop": h, "desktop_seen": STATE["desktop_seen"], "pending": pending_count(),
            "waking": bool(sql("SELECT id FROM jobs WHERE status='waking' LIMIT 1", one=True)),
            "can_wake": bool(C["DESKTOP_MAC"] or C["WAKE_CMD"]), "token_set": bool(C["CADFORGE_TOKEN"])}


def desktop_watcher():
    """Keep the app's desktop status fresh, but only while someone has the app open."""
    while True:
        if LISTENERS:
            desktop_health()
            emit("status", status())
        time.sleep(6 if (STATE["desktop"] or {}).get("busy") else 20 if STATE["desktop"] else 45)


# ------------------------------------------------------------------ live readings
def cpu_times():
    with open("/proc/stat") as f:
        v = [int(x) for x in f.readline().split()[1:9]]
    return sum(v), v[3] + v[4]


def vitals(before=None):
    """This laptop now, and the PC's graphics card as it was a few seconds ago. Parts it can't read are None."""
    out = {"cpu": None, "memory": None, "memory_gb": None, "gpu_memory": None, "gpu_gb": None, "gpu_load": None, "gpu_c": None}
    try:
        now = cpu_times()
        if before and now[0] > before[0]:
            out["cpu"] = round(1 - (now[1] - before[1]) / (now[0] - before[0]), 3)
        with open("/proc/meminfo") as f:
            m = {k: int(v.split()[0]) for k, v in (ln.split(":", 1) for ln in f)}
        used = m["MemTotal"] - m["MemAvailable"]
        out["memory"], out["memory_gb"] = round(used / m["MemTotal"], 3), [round(used / 1048576, 1), round(m["MemTotal"] / 1048576, 1)]
    except (OSError, ValueError, KeyError):
        now = None
    g = (STATE["desktop"] or {}).get("gpu")
    if g:
        out.update(gpu_memory=round(g["used_mb"] / g["total_mb"], 3), gpu_gb=[round(g["used_mb"] / 1024, 1), round(g["total_mb"] / 1024, 1)],
                   gpu_load=g.get("load"), gpu_c=g.get("temp_c"))
    return out, now


def vitals_loop():
    before = None
    while True:
        if LISTENERS:
            out, before = vitals(before)
            STATE["vitals"] = out
            emit("vitals", out)
        time.sleep(2)


# ------------------------------------------------------------------ voice
LAPTOP_VOICE = voice.VoiceBox()


def pc_voice(kind):
    """True while the PC is awake and has the voice installed (kind: speak or hear)."""
    h = STATE["desktop"] or {}
    return C["VOICE_PC"] == "1" and not held() and bool((h.get("voice") or {}).get(kind)) and time.time() > STATE["pc_voice_off"]


def pc_voice_ask(path, body, ctype="application/json", wait=10):
    """Ask the worker on the PC. When it does not answer in time the laptop does it, and the PC is left out for a while."""
    try:
        data, more = pc_call("POST", path, body, ctype, wait)
        if more:                                            # a long sentence comes in parts
            sid, size = more.split()
            while len(data) < int(size):
                part = pc_call("GET", f"/voice/sound/{sid}/{len(data)}", None, ctype, 4)[0]
                if not part:
                    raise RuntimeError("the sound is not complete")
                data += part
        return data
    except (OSError, http.client.HTTPException, RuntimeError, ValueError) as e:
        STATE["pc_voice_off"] = time.time() + 60
        print("voice on the PC:", e, flush=True)
        return None


def pc_call(method, path, body, ctype, wait):
    """One request to the worker that gives up fast when the PC is gone: (answer, what X-Sound says)."""
    u = urllib.parse.urlsplit(C["CADFORGE_URL"])
    con = (http.client.HTTPSConnection if u.scheme == "https" else http.client.HTTPConnection)(u.hostname, u.port, timeout=1.5)
    try:
        con.connect()
        con.sock.settimeout(wait)
        con.request(method, u.path.rstrip("/") + path, body, {"Authorization": f"Bearer {C['CADFORGE_TOKEN']}", "Content-Type": ctype})
        r = con.getresponse()
        data = r.read()
        if r.status != 200:
            raise RuntimeError(f"the PC answered {r.status}: {data[:200]!r}")
        return data, r.headers.get("X-Sound")
    finally:
        con.close()


def voice_has():
    """What works now. The laptop decides: the PC only makes it faster, because it may be asleep."""
    return voice.installed()


def voice_say(text, lang):
    """One sentence as WAV, and where it was made."""
    v, speed = VOICES.get(C["VOICE"], 6), SPEEDS.get(C["VOICE_SPEED"], 1.0)
    if pc_voice("speak"):
        got = pc_voice_ask("/voice/say", json.dumps({"text": text, "lang": lang, "voice": v, "speed": speed}).encode(), wait=5 + len(text) / 25)
        if got:
            return got, "pc"
    return LAPTOP_VOICE.say(text, lang, v, speed), "laptop"


def voice_hear(pcm):
    if pc_voice("hear"):
        got = pc_voice_ask("/voice/hear", pcm, "application/octet-stream")
        if got:
            return voice.heard(json.loads(got)["text"]), "pc"
    return voice.heard(LAPTOP_VOICE.hear(pcm)), "laptop"


def get_ready():
    """Somebody opened Talk: load the voice, wake the PC and load the chat model, so they are there when the first
    question is. Returns at once. What is ready already takes no time."""
    if STATE["ready"] and STATE["ready"].is_alive():
        return

    def quietly(fn, *a):
        try:
            fn(*a)
        except Exception as e:
            print("getting ready:", e, flush=True)

    def pc():
        STATE["last_job_end"] = time.time()                 # counts as use: a PC that just woke must not go back to sleep
        if not desktop_health():
            if C["TALK_WAKES"] != "1" or not (C["DESKTOP_MAC"] or C["WAKE_CMD"]):
                return
            ensure_desktop()
            STATE["last_job_end"] = time.time()
        if held():
            return
        if pc_voice("speak") or pc_voice("hear"):
            pc_voice_ask("/voice/ready", b"{}", wait=60)
        ask = SEGMENTS.get("ask")
        if ask and ask.has("warm"):
            ask.mod.warm(ask.ctx)

    def both():
        if any(voice.installed().values()) and not pc_voice("speak"):
            threading.Thread(target=quietly, args=(LAPTOP_VOICE.ready,), daemon=True).start()
        quietly(pc)

    STATE["ready"] = threading.Thread(target=both, daemon=True)
    STATE["ready"].start()


# ------------------------------------------------------------------ the briefing
def briefing(lang=None):
    """How things are, in a few sentences that can be read aloud. Works while the PC sleeps: no model is needed.
    Every segment can add its own sentences with briefing(ctx, lang)."""
    lang = lang if lang in ("en", "bg") else "bg" if C["BRIEF_LANG"] == "Български" else "en"
    en, h, who = lang == "en", time.localtime().tm_hour, C["OWNER_NAME"]
    hello = ("Good morning", "Good afternoon", "Good evening") if en else ("Добро утро", "Добър ден", "Добър вечер")
    out = [hello[0 if 4 <= h < 12 else 1 if 12 <= h < 18 else 2] + (f", {who}." if who else ".")]
    d = desktop_health()
    if not d:
        out.append("The PC is asleep." if en else "Компютърът спи.")
    elif not d.get("lmstudio"):
        out.append("The PC is awake, but LM Studio is not answering." if en else "Компютърът е буден, но LM Studio не отговаря.")
    else:
        out.append("The PC is awake." if en else "Компютърът е буден.")
    if held():
        out.append("CAD mode is on." if en else "CAD режимът е включен.")
    for s in SEGMENTS.values():
        if s.has("briefing"):
            try:
                out += s.mod.briefing(s.ctx, lang) or []
            except Exception as e:
                print(f"briefing {s.id}: {e}", flush=True)
    rows = sql("SELECT * FROM jobs WHERE kind NOT IN ('ask','auto','power') AND updated>? ORDER BY updated DESC", (time.time() - 86400,))
    by = {k: [j for j in rows if j["status"] in v] for k, v in
          {"now": ("queued", "waking", "running"), "done": ("done",), "check": ("partial",), "failed": ("failed",)}.items()}
    n = {k: len(v) for k, v in by.items()}
    name = lambda j: j["text"].split("\n")[0][:70].rstrip(" .,")
    if n["now"]:
        out.append((f"{n['now']} job{'s are' if n['now'] > 1 else ' is'} in progress." if en else
                    f"В момента {'се изпълняват' if n['now'] > 1 else 'се изпълнява'} {n['now']} {'задачи' if n['now'] > 1 else 'задача'}."))
    if n["done"]:
        out.append((f"{n['done']} job{'s' if n['done'] > 1 else ''} finished in the last day." if en else
                    f"От вчера {'са готови' if n['done'] > 1 else 'е готова'} {n['done']} {'задачи' if n['done'] > 1 else 'задача'}."))
        out.append(("The latest: " if en else "Последната: ") + name(by["done"][0]) + ".")
    if n["check"]:
        out.append(("Please check this one yourself: " if en else "Провери тази: ") + name(by["check"][0]) + ".")
    if n["failed"]:
        out.append(("This one failed: " if en else "Тази не успя: ") + name(by["failed"][0]) + ".")
    return " ".join(out)


def system():
    """What Embron is made of and how it is now, for questions about Embron itself (segments/ask/about.py). Only what the app
    shows anyway: no addresses, names of computers or tokens. Every segment can add its own sentences with about(ctx)."""
    shown = lambda sp: ("on" if C.get(sp["key"]) == "1" else "off") if sp["type"] == "switch" else f"{C.get(sp['key'], '')} {sp.get('unit', '')}".strip()
    live = []
    for s in SEGMENTS.values():
        if s.has("about"):
            try:
                live += s.mod.about(s.ctx) or []
            except Exception as e:
                print(f"about {s.id}: {e}", flush=True)
    secs = time.time() - STARTED
    return {"version": VERSION, "owner": C["OWNER_NAME"] or "the owner", "conf": {k: C[k] for k in ("CHAT_MODEL", "MODEL_ROLES", "VOICE")},
            "segments": [{"id": s.id, "name": s.name, "about": s.man.get("about"), "needs": s.needs} for s in SEGMENTS.values()],
            "errors": dict(SEGMENT_ERRORS), "models": chat_models()["models"] if STATE["desktop"] else json.loads(kv_get("models") or "[]"),
            "settings": [(sp["label"], shown(sp)) for _, _, specs in setting_specs() for sp in specs
                         if sp["type"] not in ("long", "model") and C.get(sp["key"], "") != ""],
            "help": [x for s in SEGMENTS.values() for x in s.man.get("help") or []],
            "desktop": STATE["desktop"], "can_wake": bool(C["DESKTOP_MAC"] or C["WAKE_CMD"]), "phone": bool(C["NTFY_URL"]), "voice": voice_has(),
            "notes": sql("SELECT COUNT(*) AS n FROM notes", one=True)["n"], "others": max(0, pending_count() - 1),      # without the question itself
            "up": f"{secs / 86400:.1f} days" if secs > 86400 else f"{secs / 3600:.1f} hours" if secs > 3600 else f"{secs / 60:.0f} minutes", "live": live}


def power_manager():
    """Put the desktop back to sleep when Embron woke it and nobody is using it."""
    while True:
        time.sleep(60)
        mins = float(C["AUTO_SLEEP_MIN"] or 0)
        if mins <= 0 or not STATE["woke_desktop_at"] or pending_count():
            continue
        h = desktop_health()
        if not h:
            STATE["woke_desktop_at"] = 0.0
            continue
        if h.get("hold"):                                    # a long calculation or a game with a controller looks idle
            continue
        idle = h.get("idle_s")
        quiet = time.time() - STATE["last_job_end"] > mins * 60
        if quiet and not h.get("busy") and idle is not None and idle > mins * 60:
            try:
                cf("/sleep", {}, timeout=5)
                STATE["woke_desktop_at"] = 0.0
                print("desktop sent to sleep", flush=True)
            except Exception as e:
                print("sleep failed:", e, flush=True)


def send_uploads(jid, token):
    """Pass files uploaded from the app on to the desktop; returns the batch name for the task."""
    token = re.sub(r"[^\w-]", "", str(token))
    if not token:
        raise RuntimeError("no uploaded files were given")
    d = os.path.join(C["DATA_DIR"], "uploads", token)
    batch = f"job{jid}-{token[:8]}"
    h = {"Authorization": f"Bearer {C['CADFORGE_TOKEN']}", "Content-Type": "application/octet-stream"}
    names = sorted(os.listdir(d))
    for i, name in enumerate(names, 1):
        check_cancel(jid)
        job_log(jid, [f"Sending file {i}/{len(names)} to the desktop"])
        p = os.path.join(d, name)
        with open(p, "rb") as f:
            req = urllib.request.Request(f"{C['CADFORGE_URL'].rstrip('/')}/uploads/{batch}/{urllib.parse.quote(name)}",
                                         data=f, headers={**h, "Content-Length": str(os.path.getsize(p))})
            urllib.request.urlopen(req, timeout=600).close()
    return batch


def desktop_task(job, payload, title=None, tags="white_check_mark", path="/tasks", tell=True):
    """Run work on the desktop worker, show its steps live, fetch its files, tell the phone.
    Returns the desktop report. path="/jobs" is CadForge's own CAD queue."""
    jid = job["id"]
    params = json.loads(job.get("params") or "{}")

    def submit():
        if params.get("files"):
            payload["upload"] = send_uploads(jid, params["files"])
        rid = cf(path, payload)["id"]
        update_job(jid, status="running", remote_id=rid)
        return rid

    rid = job.get("remote_id") or submit()
    last, warned = [], False
    while True:
        time.sleep(2.5)
        try:
            st = cf(f"/jobs/{rid}", timeout=10)
        except urllib.error.HTTPError as e:
            if e.code != 404:
                raise
            check_cancel(jid)
            rid = submit()                               # the desktop restarted and forgot it: send it again
            continue
        except Exception:
            check_cancel(jid)
            if not desktop_health():
                raise RuntimeError("lost contact with the desktop during the job")
            continue
        if st["log"] and st["log"] != last:
            last = st["log"]
            job_log(jid, last)
            if "Waiting for GPU" in last[-1] and not warned:
                warned = True
                notify(last[-1].split(" ", 1)[-1], title=f"Embron: job #{jid} is waiting", tags="hourglass")
        if st["status"] in ("done", "partial", "failed", "cancelled"):
            break
        if jid in STATE["cancel"]:
            cf(f"/jobs/{rid}/cancel", {}, timeout=5)
    if st["status"] == "cancelled":
        raise Cancelled()
    rep = st.get("report") or {}
    d = os.path.join(C["DATA_DIR"], "jobs", str(jid))
    os.makedirs(d, exist_ok=True)
    files, missed = [], []
    for name in dict.fromkeys([os.path.basename(str(f).replace("\\", "/")) for f in rep.get("files") or []] + (["report.md"] if path == "/jobs" else []) + ["log.txt"]):
        if name in ("", ".", ".."):
            continue
        for tries in range(3):
            try:
                data = cf(f"/jobs/{rid}/files/{urllib.parse.quote(name)}", raw=True, timeout=300)
                with open(os.path.join(d, name), "wb") as f:
                    f.write(data)
                files.append(name)
                break
            except Exception as e:
                print(f"job {jid}: could not fetch {name}: {e}", flush=True)
                if isinstance(e, urllib.error.HTTPError):
                    break
                time.sleep(2)
        else:
            missed.append(name)
    summary = rep.get("summary") or (st["log"][-1] if st["log"] else st["status"])
    if missed:
        raise RuntimeError(f"the work is done, but these files did not reach the laptop: {', '.join(missed)}. They are on the desktop in CadForge\\jobs\\{rid}.")
    update_job(jid, status=st["status"], result=summary, files=files, facts=rep.get("facts") or [], progress=None)
    if tell:
        tell_phone(jid, title, tags)
    return rep


def tell_phone(jid, title=None, tags="white_check_mark", extra=""):
    """Send a finished job to the phone, with its first picture."""
    j = public_job(get_job(jid))
    seg = SEGMENTS.get(j["kind"])
    pics = [f for f in j["files"] if re.search(r"\.(png|jpe?g|webp)$", f, re.I)]
    attach = f"{base_url()}/files/{jid}/{urllib.parse.quote(pics[0])}" if pics and C["NTFY_ATTACH"] == "1" else None
    icon = tags if j["status"] == "done" else ("warning" if j["status"] == "partial" else "x")
    notify(f"{j['text'][:120]}\n\n" + re.sub(r"[#*]", "", j["result"] or "")[:1700] + extra,
           title=f"Embron: {title or (seg.name if seg else j['kind'])} #{jid} {j['status']}",
           click=job_url(jid), tags=icon, attach=attach)


def restart():
    """Start Embron again in a second, as the same process, with everything read afresh."""
    def go():
        time.sleep(1)
        print("starting again", flush=True)
        os.execv(sys.executable, [sys.executable, *sys.argv])
    threading.Thread(target=go, daemon=True).start()


# ------------------------------------------------------------------ segments
class Segment:
    """One folder in segments/: segment.json (what it is), segment.py (what it does), ui.js (its screen)."""

    def __init__(self, folder):
        self.dir = folder
        with open(os.path.join(folder, "segment.json"), encoding="utf-8-sig") as f:
            self.man = json.load(f)
        self.id = self.man["id"]
        if not re.fullmatch(r"[a-z][a-z0-9-]*", self.id):
            raise ValueError('"id" must be lower-case letters, digits and dashes')
        self.name = self.man.get("name") or self.id
        self.needs = self.man.get("needs") or []
        self.commands = [c.lower() for c in self.man.get("commands") or []]
        self.task = self.man.get("worker_task")          # desktop job type: no segment.py needed for simple ones
        if self.task and "desktop" not in self.needs:
            self.needs = self.needs + ["desktop"]
        self.mod = None
        py = os.path.join(folder, "segment.py")
        if os.path.exists(py):
            spec = importlib.util.spec_from_file_location("segment_" + self.id.replace("-", "_"), py)
            self.mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(self.mod)
        for a in self.actions() + (self.man.get("job_actions") or []):
            for fld in a.get("fields") or []:
                if "name" not in fld or fld.get("type", "text") not in FIELD_TYPES:
                    raise ValueError(f"action {a.get('id')}: a field needs a name and a type from {', '.join(FIELD_TYPES)}")
        self.ctx = Ctx(self)

    def actions(self):
        return self.man.get("actions") or []

    def has(self, fn):
        return hasattr(self.mod, fn)

    @property
    def runs(self):
        return self.has("run") or bool(self.task)

    def run(self, job):
        if self.has("run"):
            return self.mod.run(job, self.ctx)
        params = json.loads(job.get("params") or "{}")
        desktop_task(job, {**params, "type": self.task, "text": job["text"]})

    def public(self):
        m = {k: self.man.get(k) for k in ("about", "examples", "result", "tint")}
        h = STATE["desktop"]
        missing = bool(self.task and h and h.get("tasks") is not None and self.task not in h["tasks"])
        return {**m, "id": self.id, "name": self.name, "needs": self.needs, "actions": self.actions(),
                "job_actions": self.man.get("job_actions") or [], "runs": self.runs, "hidden": bool(self.man.get("hidden")),
                "icon": os.path.exists(os.path.join(self.dir, "icon.svg")), "commands": self.commands,
                "ui": os.path.exists(os.path.join(self.dir, "ui.js")), "settings": bool(self.man.get("settings")),
                "missing_runner": self.task if missing else None}


FIELD_TYPES = ("text", "long", "number", "choice", "switch", "files", "hidden")


class Ctx:
    """Everything a segment may use. Each segment gets its own (ctx.get / ctx.set are private to it)."""
    llm = staticmethod(llm)
    llm_stream = staticmethod(llm_stream)
    http_json = staticmethod(http_json)
    notify = staticmethod(notify)
    tell_phone = staticmethod(tell_phone)
    emit = staticmethod(emit)
    get_job = staticmethod(get_job)
    get_jobs = staticmethod(get_jobs)
    update_job = staticmethod(update_job)
    job_log = staticmethod(job_log)
    check_cancel = staticmethod(check_cancel)
    note_add = staticmethod(note_add)
    note_find = staticmethod(note_find)
    sql = staticmethod(sql)
    desktop = staticmethod(cf)
    desktop_health = staticmethod(desktop_health)
    ensure_desktop = staticmethod(ensure_desktop)
    chat_prefs = staticmethod(chat_prefs)
    model_info = staticmethod(model_info)
    system = staticmethod(system)
    briefing = staticmethod(briefing)
    desktop_task = staticmethod(desktop_task)
    job_url = staticmethod(job_url)
    base_url = staticmethod(base_url)
    replace_db = staticmethod(replace_db)
    restart = staticmethod(restart)
    state, errors, version = STATE, SEGMENT_ERRORS, VERSION

    def __init__(self, seg):
        self.seg = seg

    @property
    def conf(self):
        return C

    def get(self, key, default=None):
        v = kv_get(f"{self.seg.id}:{key}")
        return default if v is None else json.loads(v)

    def set(self, key, value):
        kv_set(f"{self.seg.id}:{key}", json.dumps(value))

    def add_job(self, text, source="embron", params=None, kind=None, chat=None):
        return add_job(kind or self.seg.id, text, source, params, chat)

    @staticmethod
    def params(job):
        return json.loads(job.get("params") or "{}")

    @staticmethod
    def ask(jid, action, more=None):
        """Put a form on a finished job: action = {"id", "label", "title", "fields"} like in segment.json, made for this one job.
        What the person sends goes to prepare(action["id"], params, job, ctx). more = other things to keep in the job's params."""
        update_job(jid, params={**json.loads(get_job(jid).get("params") or "{}"), **(more or {}), "ask": action})

    @staticmethod
    def someone_watching():
        """True while the app is open somewhere (then a phone message for a quick answer is just noise)."""
        return bool(LISTENERS)

    @staticmethod
    def history(chat, limit=12):
        return chat_history(chat, limit)

    @staticmethod
    def handle_text(text, source="embron"):
        return handle(text, source)[0]

    @staticmethod
    def job_dir(jid):
        d = os.path.join(C["DATA_DIR"], "jobs", str(jid))
        os.makedirs(d, exist_ok=True)
        return d


def segment_dirs():
    """The kit's own segments, then yours in <DATA_DIR>/segments (updates never touch those)."""
    for root in (os.path.join(HERE, "segments"), os.path.join(C["DATA_DIR"], "segments")):
        for d in sorted(os.listdir(root)) if os.path.isdir(root) else []:
            if not d.startswith(("_", ".")) and os.path.exists(os.path.join(root, d, "segment.json")):
                yield os.path.join(root, d)


def load_segments(start=True):
    off = {s.strip() for s in (C["SEGMENTS_OFF"] + "," + C.get("SKILLS_OFF", "")).split(",") if s.strip()}
    segs = {}
    for d in segment_dirs():
        try:
            seg = Segment(d)
            if seg.id not in off:
                segs[seg.id] = seg                # yours replaces the kit's one with the same id
        except Exception as e:
            SEGMENT_ERRORS[os.path.basename(d)] = f"{type(e).__name__}: {e}"
            print(f"segment {d} not loaded: {e}", flush=True)
    for seg in sorted(segs.values(), key=lambda s: s.man.get("order", 50)):
        for st in seg.man.get("settings") or []:
            C.setdefault(st["key"], str(st.get("default", "")))
        try:
            if seg.has("setup"):
                seg.mod.setup(seg.ctx)
        except Exception as e:
            SEGMENT_ERRORS[seg.id] = f"setup failed: {e}"
            continue
        SEGMENTS[seg.id] = seg
        if start and seg.has("background"):
            threading.Thread(target=_guard(seg), daemon=True).start()
    print("segments:", ", ".join(SEGMENTS), flush=True)


def _guard(seg):
    return keep(seg.name, lambda: seg.mod.background(seg.ctx))


def keep(name, fn, wait=60):
    """A background part of Embron: when it crashes it is started again, and the self-check (segments/backup) hears about it."""
    def run():
        while True:
            try:
                return fn()
            except Exception:
                STATE["crashes"].setdefault(name, []).append(time.time())
                del STATE["crashes"][name][:-20]
                print(f"{name} crashed and starts again:\n{traceback.format_exc()}", flush=True)
                time.sleep(wait)
    return run


def alive():
    """Tell systemd that Embron still answers (WatchdogSec in embron.service). When it hangs, systemd starts it again."""
    if not os.environ.get("NOTIFY_SOCKET"):
        return
    path = os.environ["NOTIFY_SOCKET"]
    host = C.get("EMBRON_BIND", "0.0.0.0")
    url = f"http://{'127.0.0.1' if host == '0.0.0.0' else host}:{C['EMBRON_PORT']}/api/health"
    while True:
        try:
            http_json(url, timeout=25)
            with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as s:
                s.sendto(b"WATCHDOG=1", "\0" + path[1:] if path[0] == "@" else path)
        except (OSError, ValueError) as e:
            print("Embron does not answer itself:", e, flush=True)
        time.sleep(30)


# ------------------------------------------------------------------ settings changed in the app
def setting_specs():
    out = [("", "Embron", CORE_SETTINGS)]
    return out + [(s.id, s.name, s.man["settings"]) for s in SEGMENTS.values() if s.man.get("settings")]


def load_settings():
    allowed = {sp["key"] for _, _, specs in setting_specs() for sp in specs}
    for r in sql("SELECT * FROM settings"):
        if r["k"] in allowed:
            C[r["k"]] = r["v"]


def save_settings(values):
    specs = {sp["key"]: sp for _, _, group in setting_specs() for sp in group}
    for k, v in values.items():
        sp = specs.get(k)
        if not sp:
            raise ValueError(f"{k} can't be changed here")
        v = ("1" if v in (True, "1", 1) else "0") if sp["type"] == "switch" else str(v).strip()
        if sp["type"] == "number" and not re.fullmatch(r"\d+(\.\d+)?", v):
            raise ValueError(f"{sp['label']}: a number is needed")
        if sp["type"] == "choice" and v not in sp["options"]:
            raise ValueError(f"{sp['label']}: pick one from the list")
        sql("INSERT OR REPLACE INTO settings VALUES (?,?)", (k, v))
        C[k] = v


# ------------------------------------------------------------------ the queue
def worker(lane):
    while True:
        WAKE[lane].wait(30)
        WAKE[lane].clear()
        while True:
            line = [j for j in sql("SELECT * FROM jobs WHERE status='queued' ORDER BY id") if lane_of(j["kind"]) == lane]
            if line and lane == "desktop" and held():
                desktop_health()                             # it may have ended by itself
            if lane == "desktop" and held():
                for j in filter(waits, line):
                    if j["result"] != WAITS:
                        update_job(j["id"], result=WAITS)
                line = [j for j in line if not waits(j)]
            job = line[0] if line else None
            if not job:
                break
            run_job(job)
            if lane == "desktop" and LISTENERS:              # the open apps see at once what is on the graphics card now
                threading.Thread(target=desktop_health, daemon=True).start()


def run_job(job):
    jid = job["id"]
    try:
        if job["kind"] == "auto":
            update_job(jid, status="running", result="Working out what to do.")
            kind, text = route(job)
            job.update(kind=kind, text=text)
            update_job(jid, kind=kind, text=text)
        if job["kind"] == "ask" and held() and not C["LMSTUDIO_URL"]:
            why = KEPT[voice.language(job["text"])]
            update_job(jid, status="failed", result=why, progress=None)
            if job["source"] in ("phone", "schedule"):
                notify(why)
            return
        seg = SEGMENTS.get(job["kind"])
        if not seg or not seg.runs:
            raise RuntimeError(f"there is no segment called '{job['kind']}'")
        if "desktop" in seg.needs:
            ensure_desktop(jid)
            if held() and waits(job):                        # turned on a moment ago
                return update_job(jid, status="queued", result=WAITS)
        check_cancel(jid)
        update_job(jid, status="running")
        seg.run(job)
        if get_job(jid)["status"] in ("queued", "running", "waking"):
            update_job(jid, status="done", progress=None)
    except Cancelled:
        update_job(jid, status="cancelled", result="Cancelled.", progress=None)
    except Exception as e:
        print(traceback.format_exc(), flush=True)
        if get_job(jid):
            why = str(e) if isinstance(e, RuntimeError) else f"{type(e).__name__}: {e}"
            update_job(jid, status="failed", result=why[:1].upper() + why[1:], progress=None)
            notify(f"{job['text'][:100]}\n{why}", title=f"Embron: job #{jid} failed", tags="x", click=job_url(jid))
    finally:
        STATE["cancel"].discard(jid)
        STATE["partial"].pop(jid, None)
        STATE["last_job_end"] = time.time()


def plain_question(text, prev=None):
    """True when no other segment can be meant, so the model need not sort the message first (that takes about a second).
    A segment says in segment.json under "hints" which words can mean it; one without hints is always asked about."""
    if prev and SEGMENTS.get(prev["kind"]) and SEGMENTS[prev["kind"]].has("follow_up"):
        return False                                  # it may be a change to the part that was just made
    others = [s for i, s in SEGMENTS.items() if i != "ask" and s.runs and s.man.get("route")]
    return all(s.man.get("hints") and not re.search(s.man["hints"], text, re.I) for s in others)


def route(job):
    """Pick a segment for free text: keywords first (no desktop needed), then the desktop model.
    In a chat it also sees the last job, so "make the holes 8 mm" changes the part just made."""
    text = job["text"]
    for sid, seg in SEGMENTS.items():
        if seg.runs and seg.has("is_mine") and seg.mod.is_mine(text):
            return sid, text
        if seg.man.get("keywords") and seg.runs and re.search(seg.man["keywords"], text, re.I):
            return sid, text
    ids = [i for i, s in SEGMENTS.items() if s.runs and s.man.get("route")]
    desc = "\n".join(f"- {i}: {SEGMENTS[i].man['route']}" for i in ids)
    prev = None
    if job.get("chat"):
        prev = sql("SELECT j.* FROM jobs j JOIN messages m ON m.job=j.id WHERE m.chat=? AND j.id<? ORDER BY j.id DESC LIMIT 1",
                   (job["chat"], job["id"]), one=True)
    if held() or plain_question(text, prev):           # in CAD mode there is no model to sort it: run_job says so
        return "ask", text
    model = chat_prefs(job.get("chat"))[0]            # the chat's own model, so the PC need not swap models to sort a message
    if small_model(model):
        return "ask", text
    said = (f"Previous job: {prev['kind']} ({prev['status']}): {prev['text'][:400]}\n\n" if prev else "") + f"LAST message: {text}"
    try:
        ensure_desktop(job["id"])
        out = llm([{"role": "system", "content": SYSTEM_ROUTE.format(segments=desc)}, {"role": "user", "content": said}],
                  max_tokens=60, temperature=0.0, model=model, on_stage=lambda s: s == "loading" and update_job(job["id"], result="Loading the model. This takes longer the first time."),
                  schema={"type": "object", "properties": {"segment": {"type": "string", "enum": ids}, "follow_up": {"type": "boolean"}},
                          "required": ["segment", "follow_up"]})
    except Cancelled:
        raise
    except Exception as e:
        print("router:", e, flush=True)
        return "ask", text
    if out["follow_up"] and prev and SEGMENTS.get(prev["kind"]) and SEGMENTS[prev["kind"]].has("follow_up"):
        seg = SEGMENTS[prev["kind"]]
        new = seg.mod.follow_up(prev, text, seg.ctx)
        if isinstance(new, tuple):                    # (request, params): what the words alone can't say, such as which picture
            new, more = new
            job["params"] = json.dumps({**json.loads(job.get("params") or "{}"), **more})
            update_job(job["id"], params=job["params"])
        if new:
            return prev["kind"], new
    return out["segment"], text


# ------------------------------------------------------------------ messages (chat, phone, Open WebUI)
def help_text():
    lines = ["You can write to me in plain words, or use these:"]
    for seg in SEGMENTS.values():
        lines += seg.man.get("help") or []
    return "\n".join(lines + ["briefing  - how things are, in a few sentences", "wake / sleep  - the desktop\nfree the graphics card  - when a game or another program needs it\ncad mode / embron back  - keep Embron off the graphics card, and let it back", "status / jobs  - what's going on"])


def handle(text, source, chat=None, params=None):
    """Turn a message into an answer or a job. Returns (reply, job id or None)."""
    t = text.strip()
    if not t:
        return "Say something, or send help.", None
    word, _, rest = t.partition(" ")
    w = word.lower().rstrip(":,.!?").lstrip("/")          # speech comes with commas and full stops
    if w in ("help", "?") and not rest:
        return help_text(), None
    if w in ("status", "skills", "segments") and not rest:
        h = desktop_health()
        dk = "asleep or off" if not h else ("on, LM Studio " + ("up" if h.get("lmstudio") else "DOWN"))
        dk += ", CAD mode is on" if held() else ""
        return f"Desktop: {dk}\nJobs waiting or running: {pending_count()}\nSegments: {', '.join(s.name for s in SEGMENTS.values())}", None
    if w == "jobs" and not rest:
        rows = get_jobs(8)
        return "\n".join(f"#{j['id']} {j['kind']} {j['status']}: {j['text'][:50]}" for j in rows) or "No jobs yet.", None
    if re.fullmatch(r"(?i)(give me |read me |дай ми |прочети ми )?(the |a |my )?(briefing|brief me|report|good (morning|afternoon|evening)|добро утро|добър (ден|вечер)|брифинг|доклад|отчет)(,? (embron|емброн))?[.!?]*", t):
        return briefing("bg" if voice.language(t) == "bg" else None if w == "briefing" else "en"), None
    # segments that answer at once (notes, reminders, change a part ...) get the first look
    for seg in SEGMENTS.values():
        if seg.has("instant"):
            try:
                out = seg.mod.instant(t, seg.ctx, source)
            except Exception as e:
                traceback.print_exc()
                return f"{seg.name} ran into a problem: {type(e).__name__}: {e}", None
            if out is not None:
                return out if isinstance(out, tuple) else (out, None)
    # a command word that names a segment: "cad ...", "photos ...", "book ..."
    for seg in SEGMENTS.values():
        if seg.runs and w in seg.commands and rest.strip():
            jid = add_job(seg.id, rest.strip(), source, params, chat)
            wake = "desktop" in seg.needs and not STATE["desktop"]
            if held() and waits({"kind": seg.id}):
                return f"Got it, {seg.name} job #{jid} waits in line. {WAITS}", jid
            return f"Got it, {seg.name} job #{jid} queued." + (" Waking the desktop first." if wake else ""), jid
    jid = add_job("auto", t, source, params, chat)
    return f"Got it, job #{jid} queued.", jid


def run_action(seg, action_id, params, source="web", job=None):
    """A form in the app was sent. The segment's prepare() may turn it into (text, params); else the
    "text" field is the request. Returns {"job": id} or {"reply": text}."""
    pool = (seg.man.get("job_actions") or []) if job else seg.actions()
    asked = json.loads(job.get("params") or "{}").get("ask") if job else None      # the form that ctx.ask() put on this job
    if asked:
        pool = pool + [asked]
    act = next((a for a in pool if a.get("id") == action_id), None)
    if not act:
        raise ValueError(f"{seg.name} has no action called {action_id}")
    clean = {}
    for f in act.get("fields") or []:
        v = params.get(f["name"])
        if f.get("type") == "switch":
            v = bool(v)
        elif isinstance(v, str):
            v = v.strip()[:8000]
        if f.get("type") == "number" and v not in (None, ""):
            v = float(v)
        if f.get("required") and v in (None, ""):
            raise ValueError(f"{f.get('label') or f['name']} is missing")
        if f.get("type") == "choice" and asked and act is asked and v not in (None, "") and v not in f["options"]:
            raise ValueError(f"{f['label']}: pick one of {', '.join(f['options'])}")
        if v not in (None, ""):
            clean[f["name"]] = v
    text = clean.get("text") or (job or {}).get("text") or act.get("label") or seg.name
    if seg.has("prepare"):
        out = seg.mod.prepare(action_id, clean, job, seg.ctx)
        if isinstance(out, dict):
            return out
        if out:
            text, clean = out
    return {"job": add_job(seg.id, text, source, clean)}


# ------------------------------------------------------------------ chats
def chat_history(chat, limit=12):
    """The newest messages of a chat as [{role, content}], jobs shown as their result."""
    out = []
    for m in reversed(sql("SELECT * FROM messages WHERE chat=? ORDER BY id DESC LIMIT ?", (chat, limit))):
        text = m["text"] or ""
        if m["job"]:
            j = get_job(m["job"])
            if not j or j["status"] in ("queued", "waking", "running"):
                continue
            text = (j["result"] or "") if j["kind"] == "ask" else f"[{j['kind']} job #{j['id']}, {j['status']}] {(j['result'] or '')[:600]}"
        if text:
            out.append({"role": m["role"], "content": text[:4000]})
    return out


def retry_job(j):
    """Ask again after a failed or cancelled chat answer, in the same place in the chat."""
    if j["kind"] not in ("ask", "auto") or j["status"] not in ("failed", "cancelled"):
        raise ValueError("Only a chat answer that failed can be tried again.")
    update_job(j["id"], status="queued", result=None, remote_id=None, progress=None)
    WAKE[lane_of(j["kind"])].set()
    return {"ok": True}


def chat_say(chat, text, params=None, prefs=None):
    now = time.time()
    if not chat or not sql("SELECT id FROM chats WHERE id=?", (chat,), one=True):
        chat = sql("INSERT INTO chats (title,created,updated) VALUES (?,?,?)", (text[:60], now, now))
    set_chat_prefs(chat, prefs or {})
    sql("INSERT INTO messages (chat,role,text,created) VALUES (?,?,?,?)", (chat, "user", text, now))
    if (prefs or {}).get("voice"):                    # a spoken conversation: short answers, see segments/ask
        params = {**(params or {}), "voice": True}
    reply, jid = handle(text, "web", chat, params)
    sql("INSERT INTO messages (chat,role,text,job,created) VALUES (?,?,?,?,?)",
        (chat, "assistant", None if jid else reply, jid, time.time()))
    sql("UPDATE chats SET updated=? WHERE id=?", (time.time(), chat))
    emit("chat", {"id": chat})
    return get_chat(chat)


def get_chat(chat):
    c = sql("SELECT * FROM chats WHERE id=?", (chat,), one=True)
    if c:
        c["model"], c["think"] = c["model"] or C["CHAT_MODEL"], C["CHAT_THINK"] == "1" if c["think"] is None else bool(c["think"])
        c["messages"] = sql("SELECT * FROM messages WHERE chat=? ORDER BY id", (chat,))
        for m in c["messages"]:
            j = get_job(m["job"]) if m["job"] else None
            m["job"] = public_job(j) if j else None
            if m["role"] == "assistant" and not j and not m["text"]:
                m["text"] = "(this job was deleted)"
    return c


def ntfy_listener():
    if not C["NTFY_URL"]:
        return
    if not C["NTFY_TOKEN"]:               # whoever can write to the topic gives Embron orders
        print("ntfy: only sending. Embron reads messages from the phone when NTFY_TOKEN is set and the topic is protected.", flush=True)
        return
    h = {"Authorization": f"Bearer {C['NTFY_TOKEN']}"}
    while True:
        since = kv_get("ntfy_since") or str(int(time.time()))
        url = f"{C['NTFY_URL'].rstrip('/')}/{C['NTFY_TOPIC']}/json?since={since}"
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=h), timeout=120) as r:
                for raw in r:
                    ev = json.loads(raw)
                    if ev.get("event") != "message":
                        continue
                    kv_set("ntfy_since", ev["id"])
                    if ev["id"] in STATE["sent_ids"] or (ev.get("title") or "").startswith(("Embron", "=?UTF-8")):
                        continue
                    msg = (ev.get("message") or "").strip()
                    if msg:
                        reply, jid = handle(msg, "phone")
                        if not jid or get_job(jid)["kind"] != "ask":       # an answer needs no "queued" first
                            notify(reply)
        except Exception as e:
            print("ntfy listener:", e, flush=True)
            time.sleep(15)


def cleanup():
    """Delete result files of jobs older than KEEP_DAYS (the job list itself stays). 0 = keep all."""
    while True:
        days = float(C["KEEP_DAYS"] or 0)
        if days > 0:
            for r in sql("SELECT id FROM jobs WHERE created<? AND files IS NOT NULL AND files!='[]'",
                         (time.time() - days * 86400,)):
                d = os.path.join(C["DATA_DIR"], "jobs", str(r["id"]))
                for f in os.listdir(d) if os.path.isdir(d) else []:
                    os.remove(os.path.join(d, f))
                update_job(r["id"], files="[]")
        up = os.path.join(C["DATA_DIR"], "uploads")
        for d in os.listdir(up) if os.path.isdir(up) else []:       # uploads are only needed until their job ran
            if time.time() - os.path.getmtime(os.path.join(up, d)) > 3 * 86400:
                shutil.rmtree(os.path.join(up, d), ignore_errors=True)
        time.sleep(6 * 3600)


# ------------------------------------------------------------------ web
WEB = os.path.join(HERE, "web")
CTYPES = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8",
          ".svg": "image/svg+xml", ".woff2": "font/woff2", ".json": "application/json", ".webmanifest": "application/manifest+json",
          ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp",
          ".md": "text/plain; charset=utf-8", ".py": "text/plain; charset=utf-8", ".txt": "text/plain; charset=utf-8",
          ".csv": "text/plain; charset=utf-8", ".pdf": "application/pdf"}
MAX_UPLOAD = 400 << 20


class H(BaseHTTPRequestHandler):
    server_version, sys_version = "Embron", ""
    protocol_version = "HTTP/1.1"
    timeout = 120                         # a device that stops talking does not keep a thread

    def log_message(self, fmt, *a):
        pass

    def allowed(self):
        """Tailscale and this laptop only, under a name that is ours (a web page elsewhere can't point its name here)."""
        try:
            ip = ipaddress.ip_address(self.client_address[0].split("%")[0])
            if getattr(ip, "ipv4_mapped", None):
                ip = ip.ipv4_mapped
        except ValueError:
            return False
        nets = TAILNET + (LAN if C["ALLOW_LAN"] == "1" else [])
        if not any(ip in n for n in nets):
            return False
        # "tailscale serve" passes requests on from this laptop itself, so look at who really asked. This also keeps
        # the internet out if someone turns on Tailscale Funnel for Embron's port by mistake.
        if self.headers.get("Tailscale-Funnel-Request"):
            return False
        for via in ",".join(self.headers.get_all("X-Forwarded-For") or []).split(","):
            try:
                if via.strip() and not any(ipaddress.ip_address(via.strip()) in n for n in nets):
                    return False
            except ValueError:
                return False
        host = urllib.parse.urlsplit("//" + (self.headers.get("Host") or "")).hostname or ""
        try:
            ipaddress.ip_address(host)
            return True
        except ValueError:
            me, public = socket.gethostname().lower().split(".")[0], urllib.parse.urlsplit(C["PUBLIC_URL"]).hostname
            return "." not in host or host in (me, public) or (host.split(".")[0] == me and host.endswith((".ts.net", ".local", ".lan")))

    def same_site(self):
        o = self.headers.get("Origin")
        if self.headers.get("Sec-Fetch-Site") == "cross-site" and self.headers.get("Sec-Fetch-Mode") != "navigate":
            return False
        return not o or urllib.parse.urlsplit(o).netloc == self.headers.get("Host")

    def send(self, code, obj=None, body=None, ctype="application/json", extra=None):
        data = body if body is not None else json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("X-Content-Type-Options", "nosniff")
        if code >= 400:                       # the request body may be unread: don't reuse the connection
            self.send_header("Connection", "close")
            self.close_connection = True
        for k, v in (extra or {"Cache-Control": "no-store"}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    def send_path(self, path, download=False, cache="no-cache", made=False):
        ext = os.path.splitext(path)[1].lower()
        size = os.path.getsize(path)
        self.send_response(200)
        self.send_header("Content-Type", CTYPES.get(ext, "application/octet-stream"))
        self.send_header("Content-Length", str(size))
        self.send_header("Cache-Control", cache)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Permissions-Policy", "microphone=(self), camera=(), geolocation=()")
        if made and ext != ".pdf":            # results are data: a page or an SVG among them must not run as the app
            self.send_header("Content-Security-Policy", "sandbox; default-src 'none'; img-src 'self' data:; style-src 'unsafe-inline'")
        elif ext == ".html":
            self.send_header("Content-Security-Policy", "default-src 'self'; img-src 'self' blob: data:; style-src 'self' 'unsafe-inline'; "
                                                        "frame-ancestors 'self'")
        if download:
            self.send_header("Content-Disposition", "attachment; filename*=UTF-8''" + urllib.parse.quote(os.path.basename(path)))
        self.end_headers()
        with open(path, "rb") as f:
            shutil.copyfileobj(f, self.wfile, 1 << 18)

    def events(self):
        """Live updates (server-sent events). One thread per open app; a ping keeps the line open."""
        q = queue.Queue(maxsize=500)
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Connection", "close")
        self.end_headers()
        self.close_connection = True
        LISTENERS.add(q)
        try:
            self.wfile.write(f"event: status\ndata: {json.dumps(status())}\n\n".encode())
            self.wfile.flush()
            while q in LISTENERS:
                try:
                    kind, data = q.get(timeout=15)
                    out = f"event: {kind}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"
                except queue.Empty:
                    out = ": ping\n\n"
                self.wfile.write(out.encode())
                self.wfile.flush()
        except OSError:
            pass
        finally:
            LISTENERS.discard(q)

    def do_GET(self):
        self.serve("GET")

    def do_POST(self):
        self.serve("POST")

    def do_DELETE(self):
        self.serve("DELETE")

    def serve(self, method):
        try:
            if not self.allowed():
                return self.send(403, {"error": "Only devices on your tailnet can open Embron."})
            if not self.same_site():
                return self.send(403, {"error": "That request came from another web page."})
            url = urllib.parse.urlsplit(self.path)
            p = urllib.parse.unquote(url.path)
            q = {k: v[0] for k, v in urllib.parse.parse_qs(url.query).items()}
            if method == "GET" and self.get_file(p, q):
                return
            if p == "/api/uploads" and method == "POST":
                return self.upload(q)
            if p == "/api/voice/hear" and method == "POST":
                return self.hear()
            body = None
            if method != "GET":
                n = int(self.headers.get("Content-Length") or 0)
                if not 0 <= n <= 2 << 20:
                    return self.send(413, {"error": "too big"})
                raw = self.rfile.read(n)
                if raw and "json" not in (self.headers.get("Content-Type") or ""):
                    return self.send(415, {"error": "send JSON"})
                body = json.loads(raw or b"{}")
                if not isinstance(body, dict):
                    raise ValueError("a JSON object is needed")
            if p == "/api/voice/say" and method == "POST":
                return self.say(str(body.get("text") or ""))
            out = self.api(method, p.rstrip("/"), q, body)
            if out is None:
                return self.send(404, {"error": "not found"})
            self.send(200, out)
        except (ValueError, KeyError) as e:
            self.send(400, {"error": str(e).strip("'\"") or "bad request"})
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception as e:
            print(traceback.format_exc(), flush=True)
            self.send(500, {"error": f"{type(e).__name__}: {e}"})

    def get_file(self, p, q):
        """Static files, result files and a segment's own files. True when it answered."""
        if p == "/api/events":
            self.events()
            return True
        path, cache = None, "no-cache"
        m = re.fullmatch(r"/files/(\d+)/([^/\\]+)", p)
        s = re.fullmatch(r"/seg/([a-z0-9-]+)/((?:web/)?[\w.-]+)", p)
        if p in ("/", "/index.html"):
            path = os.path.join(WEB, "index.html")
        elif m and not m.group(2).startswith("."):
            path, cache = os.path.join(C["DATA_DIR"], "jobs", m.group(1), m.group(2)), "private, max-age=3600"
        elif s and s.group(1) in SEGMENTS and (s.group(2) in ("ui.js", "icon.svg") or s.group(2).startswith("web/")):
            path = os.path.join(SEGMENTS[s.group(1)].dir, s.group(2))
        elif re.fullmatch(r"/(fonts/)?[\w-]+(\.[\w-]+)+", p):
            path = os.path.join(WEB, p.lstrip("/"))
            if p.startswith("/fonts/"):
                cache = "public, max-age=31536000"
        if path and ".." not in path and os.path.isfile(path):
            self.send_path(path, "dl" in q, cache, made=bool(m))
            return True
        return False

    def upload(self, q):
        """POST /api/uploads?name=IMG_1.CR3&batch=<id>  (raw body). The first file of a batch leaves batch out."""
        n = int(self.headers.get("Content-Length") or 0)
        if self.headers.get("X-Embron") != "1":
            return self.send(403, {"error": "X-Embron header missing"})
        if not 0 < n <= MAX_UPLOAD:
            return self.send(413, {"error": f"Files can be up to {MAX_UPLOAD >> 20} MB."})
        batch = re.sub(r"[^\w-]", "", q.get("batch") or "") or secrets.token_hex(8)
        name = re.sub(r"[^\w. ()-]+", "_", os.path.basename(q.get("name") or "file")).lstrip(".") or "file"
        d = os.path.join(C["DATA_DIR"], "uploads", batch)
        os.makedirs(d, exist_ok=True)
        left = n
        with open(os.path.join(d, name), "wb") as f:
            while left > 0:
                chunk = self.rfile.read(min(left, 1 << 18))
                if not chunk:
                    raise ConnectionResetError
                f.write(chunk)
                left -= len(chunk)
        self.send(200, {"batch": batch, "name": name, "size": n})

    def say(self, text):
        """POST /api/voice/say {"text"}: reads it aloud. The answer is a stream of sentences, each as two blocks with their
        length in front (the sentence, then its sound as WAV), so the first words can start while the rest is made."""
        if not voice_has()["speak"]:
            raise ValueError("The voice is not installed on the laptop yet.")
        parts = voice.spoken(text)
        if not parts:
            return self.send(200, body=b"", ctype="application/octet-stream")
        for i, (shown, said, lang) in enumerate(parts):
            sound, where = voice_say(said, lang)
            if not i:
                self.send_response(200)
                self.send_header("Content-Type", "application/octet-stream")
                self.send_header("Cache-Control", "no-store")
                self.send_header("X-Voice", where)
                self.send_header("X-Content-Type-Options", "nosniff")
                self.send_header("Connection", "close")
                self.end_headers()
                self.close_connection = True
            try:
                for block in (shown.encode(), sound):
                    self.wfile.write(struct.pack(">I", len(block)) + block)
                self.wfile.flush()
            except OSError:                        # nobody listens any more: don't make the rest
                return

    def hear(self):
        """POST /api/voice/hear with raw sound (16 kHz, 16 bit, mono, up to a minute). It is not kept."""
        n = int(self.headers.get("Content-Length") or 0)
        if self.headers.get("X-Embron") != "1":
            return self.send(403, {"error": "X-Embron header missing"})
        if not 0 < n <= 32000 * 61:
            return self.send(413, {"error": "Say it in under a minute."})
        pcm = self.rfile.read(n)
        if not voice_has()["hear"]:
            raise ValueError("Listening is not installed on the laptop yet.")
        text, where = voice_hear(pcm)
        self.send(200, {"text": text, "where": where})

    def api(self, method, p, q, body):
        """The JSON API. Raise ValueError for a problem the person can fix; None means not found."""
        get, post, delete = method == "GET", method == "POST", method == "DELETE"
        if get and p == "/api/app":
            return {"version": VERSION, "segments": [s.public() for s in SEGMENTS.values()], "errors": SEGMENT_ERRORS,
                    "links": all_links(), "ntfy_topic": C["NTFY_TOPIC"] if C["NTFY_URL"] else None,
                    "owner": C["OWNER_NAME"], "voice": voice_has()}
        if get and p == "/api/health":                    # for the watchdog, and for any monitor
            return {"ok": bool(sql("SELECT 1 AS ok", one=True)["ok"]), "version": VERSION}
        if post and p == "/api/voice/ready":
            get_ready()
            return {"ok": True}
        if get and p == "/api/status":
            return {**status(), "skills": list(SEGMENTS), "help": help_text()}
        if get and p == "/api/briefing":
            return {"text": briefing(q.get("lang"))}
        if get and p == "/api/home":
            cards = []
            for s in SEGMENTS.values():
                if s.has("card"):
                    try:
                        c = s.mod.card(s.ctx)
                        if c:
                            cards.append({**c, "segment": s.id})
                    except Exception as e:
                        print(f"card {s.id}: {e}", flush=True)
            active = sql("SELECT * FROM jobs WHERE status IN ('queued','waking','running') ORDER BY id")
            recent = sql("SELECT * FROM jobs WHERE status NOT IN ('queued','waking','running') AND kind!='power' ORDER BY updated DESC LIMIT 8")
            part = next((public_job(j) for j in sql("SELECT * FROM jobs WHERE status IN ('done','partial') AND files LIKE '%.stl\"%' ORDER BY updated DESC LIMIT 1")), None)
            return {"status": status(), "vitals": STATE.get("vitals"), "part": part, "cards": cards, "active": [public_job(j) for j in active],
                    "recent": [public_job(j) for j in recent]}
        if p == "/api/jobs":
            if get:
                rows = get_jobs(min(int(q.get("limit") or 30), 200), q.get("kind"), int(q["before"]) if q.get("before") else None)
                return [public_job(j) for j in rows]
            if post:
                return self.new_job(body)
        m = re.fullmatch(r"/api/jobs/(\d+)(/cancel|/do|/retry)?", p)
        if m:
            jid, j = int(m.group(1)), get_job(int(m.group(1)))
            if not j:
                return None
            if get and not m.group(2):
                return public_job(j)
            if post and m.group(2) == "/cancel":
                if not cancel_job(jid):
                    raise ValueError("That job has already finished.")
                return {"ok": True}
            if post and m.group(2) == "/retry":
                return retry_job(j)
            if post and m.group(2) == "/do":
                if j["kind"] not in SEGMENTS:
                    raise ValueError(f"The segment '{j['kind']}' is not installed any more.")
                return run_action(SEGMENTS[j["kind"]], str(body.get("action")), body.get("params") or {}, job=j)
            if delete and not m.group(2):
                if j["status"] in ("waking", "running"):
                    raise ValueError("Cancel the job first.")
                delete_job(jid)
                return {"ok": True}
        m = re.fullmatch(r"/api/s/([a-z0-9-]+)/(run|x/.*)", p)
        if m and m.group(1) in SEGMENTS:
            seg = SEGMENTS[m.group(1)]
            if m.group(2) == "run" and post:
                return run_action(seg, str(body.get("action")), body.get("params") or {})
            if m.group(2) != "run" and seg.has("api"):
                return seg.mod.api(method, m.group(2)[2:], body if body is not None else q, seg.ctx)
        if p == "/api/models" and get:
            return chat_models()
        if p == "/api/chats" and get:
            return sql("SELECT * FROM chats ORDER BY updated DESC LIMIT 60")
        if p == "/api/chat" and post:
            text = str(body.get("text") or "").strip()[:8000]
            if not text:
                raise ValueError("Write something first.")
            return chat_say(body.get("chat"), text, prefs=body)
        m = re.fullmatch(r"/api/chats/(\d+)", p)
        if m and get:
            return get_chat(int(m.group(1)))
        if m and post:
            if not get_chat(int(m.group(1))):
                return None
            set_chat_prefs(int(m.group(1)), body)
            return get_chat(int(m.group(1)))
        if m and delete:
            sql("DELETE FROM messages WHERE chat=?", (int(m.group(1)),))
            sql("DELETE FROM chats WHERE id=?", (int(m.group(1)),))
            return {"ok": True}
        if p == "/api/settings":
            if post:
                save_settings(body)
            return [{"id": i, "name": n, "fields": [{**sp, "value": C.get(sp["key"], "")} for sp in specs]} for i, n, specs in setting_specs()]
        if p == "/api/links" and post:
            name, url = str(body.get("name") or "").strip()[:40], str(body.get("url") or "").strip()
            if not name or not re.fullmatch(r"https?://[^\s\"'<>]+", url):
                raise ValueError("A name and an address starting with http:// or https:// are needed.")
            sql("INSERT INTO links (name,url) VALUES (?,?)", (name, url))
            return all_links()
        m = re.fullmatch(r"/api/links/(\d+)", p)
        if m and delete:
            sql("DELETE FROM links WHERE id=?", (int(m.group(1)),))
            return all_links()
        if p == "/api/power" and post:
            if body.get("do") not in ("wake", "sleep", "free", "mode-on", "mode-off"):
                raise ValueError("wake, sleep, free, mode-on or mode-off")
            return {"job": add_job("power", body["do"], "web")}
        if p == "/api/notes" and get:
            return note_find("", 500)
        if p == "/api/command" and post:
            return {"reply": handle(str(body.get("text") or "")[:4000], str(body.get("source") or "api"))[0]}
        return None

    @staticmethod
    def new_job(body):
        """POST /api/jobs {"kind", "text"}: for Open WebUI and scripts. The app uses /api/s/<id>/run."""
        kind, text = str(body.get("kind") or "auto"), str(body.get("text") or "").strip()[:4000]
        if not text:
            raise ValueError("text is needed")
        for seg in SEGMENTS.values():            # e.g. CAD turns "edit 12 ..." into a full request
            if seg.has("expand"):
                kind, text = seg.mod.expand(kind, text, seg.ctx) or (kind, text)
        if kind != "auto" and not (kind in SEGMENTS and SEGMENTS[kind].runs):
            raise ValueError(f"unknown kind; there are: {', '.join(SEGMENTS)}")
        jid = add_job(kind, text, str(body.get("source") or "web"), body.get("params"))
        return {"id": jid, "status": "queued", "url": job_url(jid)}


def all_links():
    """Other web apps shown in the menu: LINKS in the conf ("Name|url;Name|url") plus the ones added in the app."""
    out = [dict(zip(("name", "url"), (x.strip() for x in item.split("|", 1)))) for item in C["LINKS"].split(";") if "|" in item]
    return out + sql("SELECT * FROM links ORDER BY id")


# ------------------------------------------------------------------ start
def new_segment(sid, name):
    src, dst = os.path.join(HERE, "segments", "_template"), os.path.join(C["DATA_DIR"], "segments", sid)
    if not re.fullmatch(r"[a-z][a-z0-9-]*", sid) or sid in {os.path.basename(d) for d in segment_dirs()}:
        raise SystemExit("Pick another id: lower-case letters, digits and dashes, not one that exists.")
    shutil.copytree(src, dst)
    p = os.path.join(dst, "segment.json")
    with open(p, encoding="utf-8") as f:
        text = f.read().replace('"template"', json.dumps(sid)).replace('"Template"', json.dumps(name, ensure_ascii=False))
    with open(p, "w", encoding="utf-8") as f:
        f.write(text)
    print(f"Made {dst}\nChange the files there, then: sudo systemctl restart embron")


def main():
    ap = argparse.ArgumentParser(description="Embron, the home platform")
    ap.add_argument("--conf", default="/etc/embron.conf")
    ap.add_argument("--new", nargs=2, metavar=("ID", "NAME"), help="start a new segment from the template")
    ap.add_argument("--check", action="store_true", help="check that every segment loads")
    a = ap.parse_args()
    C.update(load_conf(a.conf), CONF_PATH=a.conf)
    if a.new:
        return new_segment(*a.new)
    db_init()
    load_segments(start=not a.check)
    if a.check:
        for sid, why in SEGMENT_ERRORS.items():
            print(f"PROBLEM  {sid}: {why}")
        raise SystemExit(1 if SEGMENT_ERRORS else 0)
    load_settings()
    for name, fn in (("The queue for the PC", lambda: worker("desktop")), ("The queue for the laptop", lambda: worker("laptop")),
                     ("Listening to the phone", ntfy_listener), ("Putting the PC to sleep", power_manager), ("Cleaning up", cleanup),
                     ("Watching the PC", desktop_watcher), ("First look at the PC", desktop_health), ("Live readings", vitals_loop),
                     ("Voice memory", LAPTOP_VOICE.rest), ("The watchdog", alive)):
        threading.Thread(target=keep(name, fn, 15), name=name, daemon=True).start()
    class Server(ThreadingHTTPServer):
        daemon_threads = True

        def handle_error(self, request, client_address):
            if not isinstance(sys.exc_info()[1], (ConnectionError, TimeoutError)):   # a phone that went away is normal
                super().handle_error(request, client_address)

    srv = Server((C.get("EMBRON_BIND", "0.0.0.0"), int(C["EMBRON_PORT"])), H)
    print(f"Embron {VERSION} on :{C['EMBRON_PORT']}, data in {C['DATA_DIR']}", flush=True)
    srv.serve_forever()


if __name__ == "__main__":
    main()
