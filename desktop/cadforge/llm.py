"""llm.py - the chat models in LM Studio, for Embron (GET /llm/models, POST /llm/chat on the worker).

Embron talks to LM Studio through the worker, so LM Studio itself can stay closed to the network
and only someone with the worker's token can use the models."""
import ctypes, json, os, queue, re, subprocess, threading, time, urllib.error, urllib.request

import cadforge
import tasks

KEYS = ("messages", "max_tokens", "temperature", "reasoning_effort", "response_format")


def base(conf):
    return re.sub(r"/v1/?$", "", conf["lmstudio_url"].rstrip("/"))


def gpu_total_gb():
    try:
        out = subprocess.run(["nvidia-smi", "--query-gpu=memory.total", "--format=csv,noheader,nounits"],
                             capture_output=True, text=True, timeout=10, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
        return int(out.split()[0]) / 1024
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
                    "size_gb": round(size, 1), "loaded": bool(m.get("loaded_instances")), "fit": fit(size, gpu, ram),
                    "think": bool((m.get("capabilities") or {}).get("reasoning"))})
    order = {"gpu": 0, None: 1, "mixed": 2, "big": 3}
    return sorted(out, key=lambda m: (order[m["fit"]], -m["size_gb"]))


def make_room(conf, keep=None, log=None):
    """Take models that LM Studio loaded by itself out of the graphics card before another one (keep) goes in.
    Without this LM Studio measures the card while the old model is still there, and puts the new one in normal
    memory: about 12 times slower. A model that was loaded by hand (it has no time limit) is left alone."""
    lms, nowin = tasks.cfg(conf, "lms"), {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0)}
    keep, gone = keep or conf["model"], []
    if not os.path.exists(lms):
        return
    try:
        out = subprocess.run([lms, "ps", "--json"], capture_output=True, text=True, encoding="utf-8", timeout=20, **nowin).stdout
        for m in json.loads(out or "[]"):
            if m.get("ttlMs") and m.get("status", "idle") == "idle" and keep not in (m.get("modelKey"), m.get("identifier")):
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


def explain(e):
    """LM Studio's own words when it refuses."""
    if isinstance(e, urllib.error.HTTPError):
        try:
            err = json.loads(e.read()).get("error")
            return str(err.get("message") if isinstance(err, dict) else err)[:400]
        except Exception:
            return f"LM Studio answered {e.code}"
    return f"LM Studio stopped answering ({getattr(e, 'reason', e)})"


def chat(conf, body, write):
    """Stream one answer. write(bytes) sends to Embron and raises when Embron has gone; that also stops the model.
    Returns (code, error) if it could not start, else None."""
    want = str(body.get("model") or conf["model"])
    try:
        found = next((m for m in models(conf) if m["id"] == want), None)
    except (OSError, ValueError):
        return 503, "LM Studio on the PC is not answering. Open LM Studio, go to Developer and start the server."
    if not found:                  # LM Studio would quietly answer with whatever model is loaded
        return 404, f"The model {want} is not in LM Studio any more. Pick another one."
    if not found["loaded"]:
        tasks.free_comfy(conf)
        write(b"data: " + json.dumps({"stage": "loading"}).encode() + b"\n\n")
        make_room(conf, want)
    req = urllib.request.Request(conf["lmstudio_url"].rstrip("/") + "/chat/completions", headers={"Content-Type": "application/json"},
                                 data=json.dumps({**{k: body[k] for k in KEYS if body.get(k) is not None}, "model": want, "stream": True,
                                                  "ttl": int(conf.get("ttl_s") or 900)}).encode())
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
    if found["loaded"]:
        write(b"data: " + json.dumps({"stage": "thinking"}).encode() + b"\n\n")
    try:
        while True:
            try:
                line = q.get(timeout=2)
            except queue.Empty:
                line = b": still working\n\n"       # keeps the line open, and notices when Embron cancels
            if line is None:
                return None
            write(line)
    finally:
        box["stop"] = True
        while not q.empty():
            q.get_nowait()
