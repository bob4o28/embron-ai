"""llm.py - the chat models in LM Studio, for Embron (GET /llm/models, POST /llm/chat on the worker).

Embron talks to LM Studio through the worker, so LM Studio itself can stay closed to the network
and only someone with the worker's token can use the models."""
import ctypes, json, os, queue, re, subprocess, threading, time, urllib.error, urllib.request

import cadforge
import tasks

LOADING = threading.Lock()               # one model goes into the card at a time
GOING = threading.Lock()                 # held while a model leaves the card, so no question goes to a model that is leaving
ASKING = [0]                             # questions being answered now
# the model we used last: when, how long it may stay without work (seconds), and how much of the card was free with it
USED = {"model": None, "at": 0.0, "keep": 180, "free": None}
# CAD mode: since when a person has the whole card for CAD or a game (0 = off), and whether something must still leave it
HOLD = {"since": 0.0, "free": False}
HOLD_MAX = 12 * 3600                     # it ends by itself after this long, or when the PC slept, so it can't be forgotten for days
KEPT = "CAD mode is on, so the chat model stays off the graphics card. Turn CAD mode off to use it."
KEYS = ("messages", "max_tokens", "temperature", "reasoning_effort", "response_format")


def base(conf):
    return re.sub(r"/v1/?$", "", conf["lmstudio_url"].rstrip("/"))


def gpu_total_gb(known=[]):
    """Asked once: the card does not change, and nvidia-smi takes a moment."""
    if known:
        return known[0]
    try:
        out = subprocess.run(["nvidia-smi", "--query-gpu=memory.total", "--format=csv,noheader,nounits"],
                             capture_output=True, text=True, timeout=10, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
        known.append(int(out.split()[0]) / 1024)
        return known[0]
    except Exception:
        return None


def ram_total_gb():
    if os.name != "nt":
        return None
    class Mem(ctypes.Structure):
        _fields_ = [("size", ctypes.c_ulong), ("load", ctypes.c_ulong)] + [(f"v{i}", ctypes.c_ulonglong) for i in range(7)]
    m = Mem(); m.size = ctypes.sizeof(Mem)
    return m.v0 / 2**30 if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m)) else None


def fit(size_gb, gpu, ram):
    """gpu = runs on the graphics card, mixed = partly in normal memory (slow), big = more than this PC can hold well."""
    if not size_gb or not gpu:
        return None
    if size_gb * 1.1 + 1.5 <= gpu:        # the model, its working memory and Windows' own share
        return "gpu"
    return "mixed" if ram is None or size_gb * 1.1 <= gpu + ram * 0.55 else "big"


def models(conf):
    """The chat models in LM Studio, smallest trouble first. Raises OSError when LM Studio does not answer."""
    with urllib.request.urlopen(base(conf) + "/api/v1/models", timeout=5) as r:
        rows = json.load(r).get("models") or []
    gpu, ram, out = gpu_total_gb(), ram_total_gb(), []
    for m in rows:
        if m.get("type") != "llm":
            continue
        size = (m.get("size_bytes") or 0) / 1e9
        out.append({"id": m["key"], "name": m.get("display_name") or m["key"], "params": m.get("params_string"),
                    "size_gb": round(size, 1), "bytes": m.get("size_bytes"), "loaded": bool(m.get("loaded_instances")), "fit": fit(size, gpu, ram),
                    "think": bool((m.get("capabilities") or {}).get("reasoning"))})
    order = {"gpu": 0, None: 1, "mixed": 2, "big": 3}
    return sorted(out, key=lambda m: (order[m["fit"]], -m["size_gb"]))


def make_room(conf, keep=None, log=None, everything=False, only=None):
    """Take models that LM Studio loaded by itself out of the graphics card before another one (keep) goes in.
    Without this LM Studio measures the card while the old model is still there, and puts the new one in normal
    memory: about 12 times slower. A model that was loaded by hand (it has no time limit) is left alone."""
    lms, nowin = tasks.cfg(conf, "lms"), {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0)}
    keep, gone = None if everything else keep or conf["model"], []
    if not os.path.exists(lms):
        return
    try:
        out = subprocess.run([lms, "ps", "--json"], capture_output=True, text=True, encoding="utf-8", timeout=20, **nowin).stdout
        for m in json.loads(out or "[]"):
            names = (m.get("modelKey"), m.get("identifier"))
            if m.get("ttlMs") and m.get("status", "idle") == "idle" and keep not in names and (not only or only in names):
                subprocess.run([lms, "unload", m["identifier"]], capture_output=True, timeout=60, **nowin)
                gone.append(m.get("displayName") or m["identifier"])
    except (OSError, ValueError, KeyError, subprocess.SubprocessError):
        pass                                        # LM Studio then sorts it out itself, only slower
    if gone:
        free = cadforge.gpu_free_mb() or 0
        for _ in range(10):                         # the card needs a moment to give the memory back
            time.sleep(0.5)
            now = cadforge.gpu_free_mb() or 0
            if now <= free + 50:
                break
            free = now
        if log:
            log(f"Unloaded {', '.join(gone)} to free the GPU")


def free_ram_gb():
    if os.name != "nt":
        return None
    class Mem(ctypes.Structure):
        _fields_ = [("size", ctypes.c_ulong), ("load", ctypes.c_ulong)] + [(f"v{i}", ctypes.c_ulonglong) for i in range(7)]
    m = Mem(); m.size = ctypes.sizeof(Mem)
    return m.v1 / 2**30 if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m)) else None


def model_files(size, root=None, known={}):
    """The files of a model on the disk, found by their size together (LM Studio doesn't tell where they are). It counts a few
    small files as well, so the nearest size wins, when it is nearer than 0.2 %."""
    if size in known and all(map(os.path.exists, known[size])):
        return known[size]
    if not root:
        root = os.path.join(os.path.expanduser("~"), ".lmstudio", "models")
        try:
            with open(os.path.join(os.path.dirname(root), "settings.json"), encoding="utf-8") as f:
                root = json.load(f).get("downloadsFolder") or root
        except (OSError, ValueError):
            pass
    best, off = [], size * 0.002
    for d, _, names in os.walk(root):
        ggufs = {os.path.join(d, n): os.path.getsize(os.path.join(d, n)) for n in names if n.lower().endswith(".gguf")}
        eyes = {f: n for f, n in ggufs.items() if "mmproj" in os.path.basename(f).lower()}
        for f, n in ggufs.items():
            for group in ({f: n}, {f: n, **eyes}, ggufs):
                if f not in eyes and abs(sum(group.values()) - size) < off:
                    best, off = list(group), abs(sum(group.values()) - size)
    known[size] = best
    return best


def read_ahead(size):
    """Read a model's files from front to back while LM Studio loads the model, so Windows has every part in memory just before
    it is needed. LM Studio picks them up in thousands of small pieces, and alone that takes 18 to 60 s."""
    room = free_ram_gb()
    if not size or room is None or room < 2:
        return
    buf = bytearray(16 << 20)
    try:
        for path in model_files(size):
            with open(path, "rb", buffering=0) as f:
                while f.readinto(buf):
                    pass
    except OSError:
        pass                                        # then it only loads slower


def full_screen():
    """2 while a program fills the screen, 3 for a game that has the card for itself, 4 for a presentation, else 0 (Windows only)."""
    if os.name != "nt":
        return 0
    state = ctypes.c_int()
    ok = ctypes.windll.shell32.SHQueryUserNotificationState(ctypes.byref(state)) == 0
    return state.value if ok and state.value in (2, 3, 4) else 0      # the lock screen and a screen saver give 1


def crowded(free):
    """Is another program filling the graphics card? free = its free memory in MB."""
    if free is None or USED["free"] is None:
        return False
    USED["free"] = max(USED["free"], free)
    return free < 2500 and free < USED["free"] - 500 or free < 1000 and free < USED["free"] - 200


def last_used(conf, model):
    """When LM Studio last worked with a model (also for another program), or None when it is not loaded or was loaded by hand."""
    lms = tasks.cfg(conf, "lms")
    if not os.path.exists(lms):
        return None
    try:
        out = subprocess.run([lms, "ps", "--json"], capture_output=True, text=True, encoding="utf-8", timeout=20,
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
        for m in json.loads(out or "[]"):
            if model in (m.get("modelKey"), m.get("identifier")) and m.get("ttlMs"):
                return time.time() if m.get("status", "idle") != "idle" else (m.get("lastUsedTime") or 0) / 1000
    except (OSError, ValueError, subprocess.SubprocessError):
        pass
    return None


def look_after(conf, busy):
    """One look at the graphics card: the model goes when nobody has asked it anything for a while, and almost at once
    when a game or another program needs the memory. Returns why it went, or None."""
    now = time.time()
    if busy() or ASKING[0]:
        USED.update(at=now, model=USED["model"] or conf["model"])
        return None
    if not USED["model"] or now - USED["at"] < 10:
        return None
    need = crowded(cadforge.gpu_free_mb())
    limit = 10 if need else min(45, USED["keep"]) if full_screen() else USED["keep"]
    if now - USED["at"] < limit:
        return None
    with GOING:
        if ASKING[0]:
            return None
        used = last_used(conf, USED["model"])
        if used and now - used < limit:             # another program works with the same model
            USED["at"] = used
            return None
        if used is not None:
            make_room(conf, everything=True, only=USED["model"])
        USED.update(model=None, free=None)
    return None if used is None else "another program needs it" if need else "a program fills the screen" if limit < USED["keep"] else "nobody asked it anything"


def end_hold(slept):
    """CAD mode ends when the PC was asleep (nobody works at it any more) and after HOLD_MAX. Returns True when it did."""
    if not held() or slept < 90 and time.time() - HOLD["since"] < HOLD_MAX:
        return False
    HOLD.update(since=0.0, free=False)
    return True


def give_back(conf, busy, running):
    """Runs in its own thread, all the time."""
    while True:
        before = time.time()
        time.sleep(4)
        try:
            if end_hold(time.time() - before):
                print(f"{time.strftime('%Y-%m-%d %H:%M:%S')} CAD mode ended by itself", flush=True)
            clear(conf, running)
            why = look_after(conf, busy)
            if why:
                print(f"{time.strftime('%Y-%m-%d %H:%M:%S')} the chat model left the graphics card: {why}", flush=True)
        except Exception as e:
            print("graphics card:", e, flush=True)


def held():
    return bool(HOLD["since"])


def hold(conf, on, running):
    """CAD mode on or off. On: no model goes into the card any more, and everything leaves it as soon as the job and the
    answer that go on now are finished. Returns the free memory in MB, or None when that is still to come."""
    with GOING:                                     # after this no new answer can start
        HOLD.update(since=time.time() if on else 0.0, free=bool(on))
    return clear(conf, running) if on else None


def clear(conf, running):
    """In CAD mode: empty the card when that is still to do and nothing uses it. Returns the free memory in MB when it did."""
    if not HOLD["free"] or running() or ASKING[0]:
        return None
    HOLD["free"] = False
    return free_now(conf)


def free_now(conf):
    """Somebody wants the whole card: every model leaves it, also one that was loaded by hand. Returns the free memory in MB."""
    with GOING:
        tasks.free_lmstudio(conf)
        USED.update(model=None, free=None)
    tasks.free_comfy(conf)
    time.sleep(1)
    return cadforge.gpu_free_mb()


def get_in(conf, found):
    """Everything that has to happen before LM Studio loads a model."""
    threading.Thread(target=read_ahead, args=(found.get("bytes"),), daemon=True).start()
    tasks.free_comfy(conf)
    if any(m["loaded"] for m in models(conf)):
        make_room(conf, found["id"])


def fetch(conf, model=None):
    """A job is about to use a model: when it is not loaded yet, start to read its files."""
    found = next((m for m in models(conf) if m["id"] == (model or conf["model"])), None)
    if found and not found["loaded"]:
        threading.Thread(target=read_ahead, args=(found["bytes"],), daemon=True).start()


def room_for(conf, model):
    """True when the model fits next to what is on the card now, and no other model has to go for it."""
    if any(m["loaded"] for m in models(conf)):
        return False
    free = cadforge.gpu_free_mb()
    return free is None or free / 1024 > model["size_gb"] * 1.1 + 0.8


def explain(e):
    """LM Studio's own words when it refuses."""
    if isinstance(e, urllib.error.HTTPError):
        try:
            err = json.loads(e.read()).get("error")
            return str(err.get("message") if isinstance(err, dict) else err)[:400]
        except Exception:
            return f"LM Studio answered {e.code}"
    return f"LM Studio stopped answering ({getattr(e, 'reason', e)})"


def chat(conf, body, write, busy=lambda: False):
    """Stream one answer. write(bytes) sends to Embron and raises when Embron has gone; that also stops the model.
    Returns (code, error) if it could not start, else None."""
    with GOING:                                     # when a model is just leaving the card, wait until it is out
        if held():
            return 409, KEPT
        ASKING[0] += 1
    try:
        return ask(conf, body, write, busy)
    finally:
        with GOING:
            ASKING[0] -= 1


def ask(conf, body, write, busy):
    want = str(body.get("model") or conf["model"])
    try:
        found = next((m for m in models(conf) if m["id"] == want), None)
    except (OSError, ValueError):
        return 503, "LM Studio on the PC is not answering. Open LM Studio, go to Developer and start the server."
    if not found:                  # LM Studio would quietly answer with whatever model is loaded
        return 404, f"The model {want} is not in LM Studio any more. Pick another one."
    if found["loaded"] and not LOADING.locked():    # LM Studio already lists a model while it is still loading
        return answer(conf, body, want, True, write)
    if body.get("gentle") and (busy() or full_screen() == 3 or not room_for(conf, found)):
        return 409, "The graphics card is in use."
    write(b"data: " + json.dumps({"stage": "loading"}).encode() + b"\n\n")
    while not LOADING.acquire(timeout=2):           # a model is being loaded already: a second copy would not fit
        write(b": still loading\n\n")
    held = [1]

    def loaded():
        if held:
            held.pop()
            LOADING.release()

    try:
        if any(m["id"] == want and m["loaded"] for m in models(conf)):
            loaded()                                # it came in while we waited
        else:
            get_in(conf, found)
        return answer(conf, body, want, False, write, loaded)
    finally:
        loaded()


def answer(conf, body, want, ready, write, loaded=lambda: None):
    """The question goes to LM Studio, and its answer to write() as it comes. loaded() is called at the first word."""
    try:
        keep = min(43200, max(30, int(body.get("keep_s") or 180)))
    except (TypeError, ValueError):
        keep = 180
    ttl = keep + 60                                 # LM Studio's own limit, in case this program is stopped
    if body.get("gentle"):                          # Talk was only opened: if no question comes, the model goes soon
        keep = min(keep, 90)
    if not (body.get("gentle") and USED["model"] == want):
        USED.update(model=want, keep=keep, at=time.time())
    req = urllib.request.Request(conf["lmstudio_url"].rstrip("/") + "/chat/completions", headers={"Content-Type": "application/json"},
                                 data=json.dumps({**{k: body[k] for k in KEYS if body.get(k) is not None}, "model": want, "stream": True,
                                                  "ttl": ttl}).encode())
    q, box = queue.Queue(maxsize=200), {}

    def read():
        try:
            with urllib.request.urlopen(req, timeout=1200) as r:
                for line in r:
                    if box.get("stop"):
                        return
                    q.put(line)
        except Exception as e:
            q.put(b"data: " + json.dumps({"error": explain(e)}).encode() + b"\n\n")
        q.put(None)

    threading.Thread(target=read, daemon=True).start()
    if ready:
        write(b"data: " + json.dumps({"stage": "thinking"}).encode() + b"\n\n")
    try:
        while True:
            try:
                line = q.get(timeout=2)
            except queue.Empty:
                line = b": still working\n\n"       # keeps the line open, and notices when Embron cancels
            if line is None:
                USED.update(free=cadforge.gpu_free_mb(), at=time.time())
                return None
            if line.startswith(b"data:"):
                loaded()
            write(line)
    finally:
        box["stop"] = True
        while not q.empty():
            q.get_nowait()
