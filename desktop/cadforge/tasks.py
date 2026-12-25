"""tasks - the desktop jobs Embron can run besides CAD. Each one keeps the GPU to itself:
it frees what the other apps hold first (LM Studio models or ComfyUI's models).

  drawing read a drawing or a photo of one: the sizes to confirm (drawing.py)
  image   text to image with ComfyUI (FLUX.2 Klein 4B, the same model Open WebUI uses)
  photos  edit photos with your LightCraft AI editor
  book    ask a question about the books in LightRAG

To add one, put a file in runners/ (see runners/_example.py); this file need not change.

Every task: run(params, outdir, log, conf) -> report dict with "status", "summary", "files".
Settings (cadforge.json, all optional) are in DEFAULTS below.
"""
import importlib.util, json, os, random, re, shutil, socket, subprocess, time, urllib.error, urllib.parse, urllib.request

DEFAULTS = {
    "comfy_url": "http://127.0.0.1:8188",
    "comfy_dir": os.path.join(os.path.expanduser("~"), "ComfyUI_windows_portable"),
    "image_model": "flux-2-klein-4b-fp8.safetensors",
    "image_text_encoder": "qwen_3_4b.safetensors",
    "image_vae": "flux2-vae.safetensors",
    "image_steps": 4,
    "lightrag_url": "http://127.0.0.1:9621",
    "lightrag_dir": os.path.join(os.path.expanduser("~"), "LightRAG"),
    "book_answer": "embron",               # "embron": LightRAG finds passages, the CAD model answers; "lightrag": LightRAG's own model
    "lightcraft_dir": os.path.join(os.path.expanduser("~"), "LightCraft-Auto"),
    "photo_roots": [os.path.join(os.path.expanduser("~"), "Pictures")],   # photo jobs may only read folders inside these
    "photos_python": "py",                 # the Python that has numpy/pillow/onnxruntime for lightcraft_ai.py
    "lms": os.path.join(os.path.expanduser("~"), ".lmstudio", "bin", "lms.exe"),
}
NOWIN = getattr(subprocess, "CREATE_NO_WINDOW", 0)
DETACH = NOWIN | getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
PHOTO_EXT = {".jpg", ".jpeg", ".png", ".tif", ".tiff", ".cr3", ".cr2", ".nef", ".arw", ".dng", ".raf", ".orf", ".rw2"}


def cfg(conf, key):
    return conf.get(key, DEFAULTS[key])


def http(url, data=None, timeout=10):
    body = json.dumps(data).encode() if data is not None else None
    req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        raw = r.read()
    try:
        return json.loads(raw)
    except ValueError:
        return raw


def up(url):
    at = urllib.parse.urlsplit(url)
    try:                                              # Windows needs 2 s to say that nothing is there: don't wait for that
        socket.create_connection((at.hostname, at.port or 80), timeout=0.4).close()
    except OSError:
        return False
    try:
        urllib.request.urlopen(url, timeout=3).close()
        return True
    except urllib.error.HTTPError:
        return True
    except Exception:
        return False


# ------------------------------------------------------------------ GPU sharing
def free_lmstudio(conf, log=None):
    """Unload every LM Studio model (JIT loads them again when someone asks)."""
    lms = cfg(conf, "lms")
    if os.path.exists(lms):
        subprocess.run([lms, "unload", "--all"], capture_output=True, timeout=60, creationflags=NOWIN)
        if log:
            log("Unloaded the LM Studio models to free the GPU")


def free_comfy(conf, log=None):
    """Ask ComfyUI (if it runs) to drop its models from VRAM."""
    url = cfg(conf, "comfy_url")
    if up(url + "/system_stats"):
        try:
            http(url + "/free", {"unload_models": True, "free_memory": True})
            if log:
                log("Asked ComfyUI to free the GPU")
        except Exception:
            pass


def start_and_wait(url, cmd, cwd, log, what, env=None, wait_s=180):
    if up(url):
        return
    log(f"Starting {what}")
    subprocess.Popen(cmd, cwd=cwd, env=env, creationflags=DETACH,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL)
    t0 = time.time()
    while time.time() - t0 < wait_s:
        time.sleep(3)
        if up(url):
            return
    raise RuntimeError(f"{what} did not start within {wait_s} s")


# ------------------------------------------------------------------ image (ComfyUI)
def klein_prompt(text, width, height, seed, conf):
    """ComfyUI API graph for FLUX.2 Klein 4B (distilled: 4 steps, cfg 1)."""
    return {
        "1": {"class_type": "UNETLoader", "inputs": {"unet_name": cfg(conf, "image_model"), "weight_dtype": "default"}},
        "2": {"class_type": "CLIPLoader", "inputs": {"clip_name": cfg(conf, "image_text_encoder"), "type": "flux2", "device": "default"}},
        "3": {"class_type": "VAELoader", "inputs": {"vae_name": cfg(conf, "image_vae")}},
        "4": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["2", 0], "text": text}},
        "5": {"class_type": "ConditioningZeroOut", "inputs": {"conditioning": ["4", 0]}},
        "6": {"class_type": "CFGGuider", "inputs": {"model": ["1", 0], "positive": ["4", 0], "negative": ["5", 0], "cfg": 1.0}},
        "7": {"class_type": "KSamplerSelect", "inputs": {"sampler_name": "euler"}},
        "8": {"class_type": "Flux2Scheduler", "inputs": {"steps": int(cfg(conf, "image_steps")), "width": width, "height": height}},
        "9": {"class_type": "RandomNoise", "inputs": {"noise_seed": seed}},
        "10": {"class_type": "EmptyFlux2LatentImage", "inputs": {"width": width, "height": height, "batch_size": 1}},
        "11": {"class_type": "SamplerCustomAdvanced", "inputs": {"noise": ["9", 0], "guider": ["6", 0], "sampler": ["7", 0],
                                                                 "sigmas": ["8", 0], "latent_image": ["10", 0]}},
        "12": {"class_type": "VAEDecode", "inputs": {"samples": ["11", 0], "vae": ["3", 0]}},
        "13": {"class_type": "SaveImage", "inputs": {"images": ["12", 0], "filename_prefix": "embron"}},
    }


SIZES = {"square": (1024, 1024), "wide": (1344, 768), "landscape": (1216, 832), "tall": (768, 1344), "portrait": (832, 1216)}


def run_image(p, outdir, log, conf):
    url = cfg(conf, "comfy_url")
    d = cfg(conf, "comfy_dir")
    start_and_wait(url + "/system_stats",
                   [os.path.join(d, "python_embeded", "python.exe"), "-s", os.path.join("ComfyUI", "main.py"),
                    "--windows-standalone-build", "--listen", "127.0.0.1", "--port", "8188", "--disable-auto-launch"],
                   d, log, "ComfyUI")
    free_lmstudio(conf, log)
    w, h = SIZES.get(str(p.get("size") or "square"), SIZES["square"])
    n = max(1, min(int(p.get("count") or 1), 4))
    files = []
    for i in range(n):
        seed = random.randint(1, 2 ** 48)
        r = http(url + "/prompt", {"prompt": klein_prompt(p["prompt"], w, h, seed, conf), "client_id": "embron"})
        pid = r["prompt_id"]
        log(f"Image {i + 1}/{n} queued in ComfyUI")
        t0 = time.time()
        while time.time() - t0 < 600:
            time.sleep(2)
            hist = http(f"{url}/history/{pid}")
            if pid in hist:
                break
        else:
            raise RuntimeError("ComfyUI took longer than 10 minutes")
        st = hist[pid].get("status", {})
        if st.get("status_str") == "error":
            msgs = [m for m in st.get("messages", []) if m[0] == "execution_error"]
            raise RuntimeError("ComfyUI error: " + (msgs[0][1].get("exception_message", "") if msgs else "unknown"))
        for node in hist[pid]["outputs"].values():
            for img in node.get("images", []):
                q = urllib.parse.urlencode({"filename": img["filename"], "subfolder": img.get("subfolder", ""), "type": img.get("type", "output")})
                name = f"image-{i + 1}.png"
                open(os.path.join(outdir, name), "wb").write(http(f"{url}/view?{q}", timeout=60))
                files.append(name)
        log(f"Image {i + 1}/{n} done ({time.time() - t0:.0f} s)")
    free_comfy(conf)
    return {"status": "done" if files else "failed", "files": files,
            "summary": f"{len(files)} image(s), {w}x{h}, FLUX.2 Klein 4B. Prompt: {p['prompt']}"}


# ------------------------------------------------------------------ photos (LightCraft AI editor)
def thumb(src, dst, edge=1280):
    try:
        from PIL import Image
        im = Image.open(src, formats=["JPEG", "PNG", "WEBP", "BMP", "TIFF"])
        im.thumbnail((edge, edge))
        im.convert("RGB").save(dst, quality=85)
        return True
    except Exception:
        return False


def allowed_folder(path, conf):
    """The folder, if it is inside one of photo_roots. No network paths: opening \\\\server\\share would send that
    server this PC's sign-in."""
    if path.startswith(("\\\\", "//")) or not os.path.isabs(path):
        raise RuntimeError("Give a full folder path on this PC, for example D:\\Photos\\June. Network folders are not allowed.")
    full, roots = os.path.realpath(path), cfg(conf, "photo_roots")
    if full.startswith("\\\\"):
        raise RuntimeError("Network folders are not allowed.")
    for r in [roots] if isinstance(roots, str) else roots:
        root = os.path.normcase(os.path.realpath(r)).rstrip("\\/")
        if os.path.normcase(full) == root or os.path.normcase(full).startswith(root + os.sep):
            return full
    raise RuntimeError(f"{path} is not inside a folder that photo jobs may read. Add it to photo_roots in cadforge.json on the PC.")


def run_photos(p, outdir, log, conf):
    root = cfg(conf, "lightcraft_dir")
    inbox, out = os.path.join(root, "Inbox"), os.path.join(root, "Out")
    src = (p.get("folder") or "").strip().strip('"')
    if src:
        src = allowed_folder(src, conf)
        if not os.path.isdir(src):
            raise RuntimeError(f"folder not found on the desktop: {src}")
        os.makedirs(inbox, exist_ok=True)
        n = 0
        for f in sorted(os.listdir(src)):
            if os.path.splitext(f)[1].lower() in PHOTO_EXT and os.path.isfile(os.path.join(src, f)):
                shutil.copy2(os.path.join(src, f), os.path.join(inbox, f))     # copy: your originals stay where they are
                n += 1
        log(f"Copied {n} photos from {src} to the Inbox")
    if p.get("upload_dir"):                    # photos sent from the phone through Embron
        os.makedirs(inbox, exist_ok=True)
        sent = [f for f in os.listdir(p["upload_dir"]) if os.path.splitext(f)[1].lower() in PHOTO_EXT]
        for f in sent:
            shutil.copy2(os.path.join(p["upload_dir"], f), os.path.join(inbox, f))
        log(f"Put {len(sent)} uploaded photos in the Inbox")
    todo = [f for f in os.listdir(inbox) if os.path.splitext(f)[1].lower() in PHOTO_EXT] if os.path.isdir(inbox) else []
    if not todo:
        return {"status": "failed", "files": [], "summary": f"No photos in {inbox}"}
    free_comfy(conf, log)
    before = set(os.listdir(out)) if os.path.isdir(out) else set()
    py = cfg(conf, "photos_python")
    cmd = ([py, "-3"] if py.lower() in ("py", "py.exe") else [py]) + [os.path.join(root, "lightcraft_ai.py"), "edit"]
    if p.get("rounds"):
        cmd += ["--rounds", str(int(p["rounds"]))]
    if p.get("no_ai"):
        cmd += ["--no-ai"]
    log(f"Editing {len(todo)} photos with your style (LightCraft AI editor)")
    t0 = time.time()
    with open(os.path.join(outdir, "photos-log.txt"), "w", encoding="utf-8") as lf:
        proc = subprocess.Popen(cmd, cwd=root, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                                encoding="utf-8", errors="replace", creationflags=NOWIN,
                                env=dict(os.environ, PYTHONIOENCODING="utf-8"))
        for line in proc.stdout:
            lf.write(line)
            if line.strip():
                log(line.strip()[:200])
        proc.wait()
    made = sorted(f for f in (set(os.listdir(out)) - before) if f.lower().endswith(".jpg"))
    files = ["photos-log.txt"]
    for f in made[:6]:
        name = "preview-" + re.sub(r"[^\w.-]+", "_", os.path.splitext(f)[0]) + ".jpg"
        if thumb(os.path.join(out, f), os.path.join(outdir, name)):
            files.append(name)
    if p.get("upload_dir"):                    # uploaded photos go back full size
        for f in made[:40]:
            shutil.copy2(os.path.join(out, f), os.path.join(outdir, re.sub(r"[^\w.-]+", "_", f)))
            files.append(re.sub(r"[^\w.-]+", "_", f))
    status = "done" if made and proc.returncode == 0 else ("partial" if made else "failed")
    return {"status": status, "files": files,
            "summary": f"{len(made)} of {len(todo)} photos edited in {(time.time() - t0) / 60:.0f} min. "
                       f"Full size: {out}  (review sheets in Out\\_review, originals in Inbox\\_done)"}


# ------------------------------------------------------------------ book (LightRAG)
def run_book(p, outdir, log, conf):
    url = cfg(conf, "lightrag_url")
    d = cfg(conf, "lightrag_dir")
    env = dict(os.environ, TIKTOKEN_CACHE_DIR=os.path.join(d, "tiktoken_cache"), PYTHONIOENCODING="utf-8")
    exe = shutil.which("lightrag-server") or os.path.join(os.path.expanduser("~"), ".local", "bin", "lightrag-server.exe")
    start_and_wait(url + "/health", [exe], d, log, "LightRAG", env=env)
    free_comfy(conf, log)
    question = p["question"]
    t0 = time.time()
    if cfg(conf, "book_answer") == "lightrag":
        # LightRAG answers with its own model (LLM_MODEL in its .env)
        log("Asking LightRAG (it loads its own model, so the first answer is slow)")
        r = http(url + "/query", {"query": question, "mode": p.get("mode") or "mix"}, timeout=1800)
        ans = r.get("response") if isinstance(r, dict) else str(r)
    else:
        # LightRAG only finds the passages (vector search, embedder only); the CAD model answers.
        # Works whatever chat model LightRAG's .env names, and nothing else has to load.
        log("Finding the passages in LightRAG")
        r = http(url + "/query", {"query": question, "mode": "naive", "only_need_context": True,
                                  "chunk_top_k": int(p.get("passages") or 8)}, timeout=600)
        context = r.get("response") if isinstance(r, dict) else str(r)
        if not context or "no relevant" in context.lower()[:200]:
            return {"status": "failed", "files": [], "summary": "LightRAG found nothing about that in your books."}
        log(f"Found {len(context)} characters of text; answering with {conf['model']}")
        import cadforge
        c = dict(conf, max_tokens=1500)
        ans = cadforge.chat(c, [{"role": "system", "content": BOOK_PROMPT},
                                {"role": "user", "content": f"BOOK PASSAGES:\n{context[:14000]}\n\nQUESTION: {question}"}],
                            temperature=0.2)
    open(os.path.join(outdir, "answer.md"), "w", encoding="utf-8").write(f"# {question}\n\n{ans}\n")
    log(f"Answered in {time.time() - t0:.0f} s")
    return {"status": "done", "files": ["answer.md"], "summary": ans}


BOOK_PROMPT = ("Answer the question using ONLY the book passages given. Quote numbers and terms exactly as the book "
               "gives them, and say which chapter or section they come from when the passage shows it. If the passages "
               "don't answer the question, say so plainly. Answer in the language of the question. Keep it short: "
               "it is read on a phone.")


def run_drawing(p, outdir, log, conf):
    import drawing
    return drawing.run(p, outdir, log, conf)


RUNNERS = {"drawing": run_drawing, "image": run_image, "photos": run_photos, "book": run_book}


def load_runners():
    """Add every runners/*.py: a file with TYPE = "name" and run(params, outdir, log, conf)."""
    d = os.path.join(os.path.dirname(os.path.abspath(__file__)), "runners")
    for fn in sorted(os.listdir(d)) if os.path.isdir(d) else []:
        if not fn.endswith(".py") or fn.startswith("_"):
            continue
        try:
            spec = importlib.util.spec_from_file_location("runner_" + fn[:-3], os.path.join(d, fn))
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            RUNNERS[mod.TYPE] = mod.run
        except Exception as e:
            print(f"runner {fn} not loaded: {e}", flush=True)


load_runners()


def run(kind, params, outdir, log, conf):
    if kind not in RUNNERS:
        raise RuntimeError(f"unknown task {kind}")
    os.makedirs(outdir, exist_ok=True)
    rep = RUNNERS[kind](params, outdir, log, conf)
    rep.update({"kind": kind, "params": params})
    json.dump(rep, open(os.path.join(outdir, "report.json"), "w", encoding="utf-8"), indent=1)
    return rep
