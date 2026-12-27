"""backup - a copy of Embron's memory every night, and a self-check that says when something stops.

  back up now / направи резервно копие      a copy at once
  self-check / провери се                   is everything working

The copies: ../../backup.py makes them and puts them back. They stay on this laptop, and a second one goes to the PC
the next time it is awake (Embron does not wake it for that).
The self-check looks every ten minutes at what only Embron can see: its own parts and queue, the backups, the worker and
LM Studio on the PC, the disks. A problem is told once, when it was there twice in a row, and once more when it is gone.
Nothing is sent between 22:00 and 8:00. Power, battery and the laptop's main disk are told by the Home lab segment.
"""
import hashlib, http.client, os, re, threading, time, urllib.error, urllib.request

import backup

EVERY = 600
BUSY = threading.Lock()                # one backup or restore at a time
PARTS = ("The queue for the PC", "The queue for the laptop", "Listening to the phone", "Putting the PC to sleep", "Cleaning up", "Live readings")
STOPS = {"watchdog": ("It had stopped answering.", "Беше спрял да отговаря."), "oom-kill": ("The laptop ran out of memory.", "Паметта на лаптопа свърши.")}


def folder(ctx):
    return os.path.join(ctx.conf["DATA_DIR"], "backups")


def number(ctx, key, low, high):
    return min(high, max(low, float(ctx.conf.get(key) or low)))


def on_laptop(ctx):
    """The names of the copies here, newest first."""
    return sorted(filter(backup.good_name, os.listdir(folder(ctx))), reverse=True) if os.path.isdir(folder(ctx)) else []


# ------------------------------------------------------------------ backups
def due(ctx, now=None):
    """The last moment at which there should have been a nightly backup."""
    now = now or time.time()
    d = time.localtime(now)
    at = time.mktime((d.tm_year, d.tm_mon, d.tm_mday, int(number(ctx, "BACKUP_HOUR", 0, 23)), 0, 0, 0, 0, -1))
    return at if at <= now else time.mktime((d.tm_year, d.tm_mon, d.tm_mday - 1, int(number(ctx, "BACKUP_HOUR", 0, 23)), 0, 0, 0, 0, -1))


def anything(ctx):
    """False on a new laptop: a backup of nothing would only be in the way when you look for the right one."""
    return any(ctx.sql(f"SELECT 1 AS x FROM {t} LIMIT 1", one=True) for t in ("notes", "chats", "jobs"))


def make(ctx, why=None):
    with BUSY:
        try:
            name = backup.make(ctx.conf["DATA_DIR"], ctx.conf.get("CONF_PATH"), ctx.version, why)
            backup.prune(folder(ctx), int(number(ctx, "BACKUP_KEEP", 1, 3650)))
            ctx.set("error", None)
            return name
        except (OSError, ValueError) as e:
            ctx.set("error", str(e))
            raise ValueError(f"The backup did not work: {e}") from None


def on_pc(ctx):
    """The copies on the PC as it told them last. Asks again when the PC is awake."""
    if ctx.state["desktop"] and ctx.conf["CADFORGE_URL"]:
        try:
            rows = [b for b in ctx.desktop("/backups", timeout=8) if backup.good_name(b.get("name"))]
            ctx.set("pc", rows)
            ctx.set("pc_old", False)
        except urllib.error.HTTPError as e:
            if e.code == 404:
                ctx.set("pc_old", True)                # a worker from before there were backups
        except (OSError, ValueError):
            pass
    return ctx.get("pc") or []


def send_to_pc(ctx):
    """Give the PC the newest copy, when it is awake and does not have it yet."""
    if ctx.conf["BACKUP_PC"] != "1" or not ctx.state["desktop"]:
        return
    mine = on_laptop(ctx)
    if not mine or any(b["name"] == mine[0] for b in on_pc(ctx)) or ctx.get("pc_old"):
        return
    with open(os.path.join(folder(ctx), mine[0]), "rb") as f:
        data = f.read()
    req = urllib.request.Request(f"{ctx.conf['CADFORGE_URL'].rstrip('/')}/backups/{mine[0]}", data=data, method="POST", headers={
        "Authorization": f"Bearer {ctx.conf['CADFORGE_TOKEN']}", "Content-Type": "application/gzip", "X-Sha256": hashlib.sha256(data).hexdigest()})
    try:
        urllib.request.urlopen(req, timeout=300).close()
        ctx.set("pc_error", None)
    except urllib.error.HTTPError as e:
        why = e.read()[:300].decode("utf-8", "replace")
        ctx.set("pc_error", why)
        raise ValueError(why) from None
    print("backup copied to the PC:", mine[0], flush=True)
    on_pc(ctx)


def restore(ctx, name):
    """Put the database of a copy back, then start again. What is there now is saved first."""
    if not backup.good_name(name):
        raise ValueError("There is no such backup.")
    if ctx.sql("SELECT id FROM jobs WHERE status IN ('queued','waking','running') LIMIT 1", one=True):
        raise ValueError("A job is still running. Wait for it or cancel it first.")
    path, b = os.path.join(folder(ctx), name), None
    if not os.path.exists(path):
        b = next((b for b in on_pc(ctx) if b["name"] == name), None)
        if not b or not ctx.state["desktop"]:
            raise ValueError("That copy is on the PC, and the PC is not awake. Wake it first.")
    if anything(ctx):
        make(ctx, "before-restore")
    if b:                                              # after the line above, which also tidies up old copies
        try:
            req = urllib.request.Request(f"{ctx.conf['CADFORGE_URL'].rstrip('/')}/backups/{name}", headers={"Authorization": f"Bearer {ctx.conf['CADFORGE_TOKEN']}"})
            with BUSY, urllib.request.urlopen(req, timeout=300) as f:
                backup.receive(folder(ctx), name, f.read, b["size"], b["sha256"])
        except (OSError, http.client.HTTPException) as e:
            raise ValueError(f"The copy did not come over from the PC: {e}") from None
    tmp = os.path.join(folder(ctx), ".restore.db")
    with BUSY:
        try:
            about, missed = backup.ready_to_restore(ctx.conf["DATA_DIR"], name, tmp)
            ctx.replace_db(tmp)
        finally:
            if os.path.exists(tmp):
                os.remove(tmp)
        ctx.restart()
    own = os.path.join(ctx.conf["DATA_DIR"], "segments")
    have = os.listdir(own) if os.path.isdir(own) else []
    return {"ok": True, "missed": missed, "segments": [s for s in about.get("own_segments") or [] if s not in have]}


# ------------------------------------------------------------------ the self-check
def look(ctx):
    """Everything that is checked: [{"id", "name", "ok": True / False / None = can't say now, "text", "bg", "tell"}]"""
    now, out, st = time.time(), [], ctx.state

    def say(id, name, ok, text, bg="", tell=True):
        out.append({"id": id, "name": name, "ok": ok, "text": text, "bg": bg, "tell": tell and ok is False})

    alive = {t.name for t in threading.enumerate()}
    gone = [p for p in PARTS if p not in alive and (p != "Listening to the phone" or ctx.conf["NTFY_URL"] and ctx.conf["NTFY_TOKEN"])]
    often = [n for n, at in st["crashes"].items() if sum(now - t < 3600 for t in at) >= 3]
    if gone or often:
        say("parts", "Embron's own parts", False, f"Not working: {', '.join(gone or often)}. Restart the laptop, or run: sudo systemctl restart embron",
            "Част от Embron не работи. Рестартирай лаптопа.")
    else:
        n = sum(now - t < 86400 for at in st["crashes"].values() for t in at)
        say("parts", "Embron's own parts", True, "All running" if not n else f"All running. Started again after a crash in the last day: {n}")

    old = ctx.sql("SELECT COUNT(*) AS n, MIN(updated) AS t FROM jobs WHERE status='queued'", one=True)
    active = ctx.sql("SELECT 1 AS x FROM jobs WHERE status IN ('waking','running') LIMIT 1", one=True)
    stuck = old["n"] and not active and not (st["desktop"] or {}).get("hold") and now - max(old["t"], st["last_job_end"]) > 900
    say("queue", "Jobs", not stuck, f"{old['n']} waiting, but nothing works on them. Run on the laptop: sudo systemctl restart embron" if stuck else
        f"{old['n']} waiting" if old["n"] else "None waiting", "Има чакащи задачи, но никой не работи по тях.")

    h, why = None, None
    if ctx.conf["CADFORGE_URL"]:
        try:
            h = ctx.desktop("/health", timeout=4)
        except urllib.error.HTTPError as e:
            why = e.code
        except Exception:                               # asleep, off, or not there
            pass
        if h or st["desktop"]:
            h = ctx.desktop_health()                    # the rest of Embron, and the open apps, hear of it too
    if ctx.conf["BACKUP_PC"] == "1":
        on_pc(ctx)

    mine = on_laptop(ctx)
    err, last = ctx.get("error"), backup.made_at(mine[0]) if mine else 0
    late = now - last > 36 * 3600 and anything(ctx)
    say("backup", "Backup on the laptop", None if not mine and not late else not (late or err), (f"The last backup failed: {err}" if err else
        f"The last one is {(now - last) / 86400:.0f} days old" if mine and late else "There is no backup yet" if not mine else f"Last one {time.strftime('%d %b, %H:%M', time.localtime(last))}"),
        "Последното резервно копие не се получи." if err else "Няма ново резервно копие.")
    if ctx.conf["BACKUP_PC"] == "1" and ctx.conf["CADFORGE_URL"]:
        pc = ctx.get("pc") or []
        day, no = max((b["made"] for b in pc), default=0), ctx.get("pc_error")
        if ctx.get("pc_old"):
            say("backup-pc", "Backup on the PC", None, "The PC has an older version. Run install-cadforge.ps1 from the newest kit there")
        elif no:
            say("backup-pc", "Backup on the PC", False, f"The PC did not take the last copy: {no}", "Компютърът не прие резервното копие.")
        else:
            behind = bool(day) and now - day > 14 * 86400 and bool(mine)
            say("backup-pc", "Backup on the PC", None if not day else not behind, "None yet. It is copied the next time the PC is awake" if not day else
                f"The last copy is {(now - day) / 86400:.0f} days old. It is copied when the PC is awake" if behind else f"Last one {time.strftime('%d %b, %H:%M', time.localtime(day))}",
                "Копието на компютъра е старо.")

    if ctx.conf["CADFORGE_URL"]:
        if why == 403:
            say("worker", "Worker on the PC", False, "It refuses the token. Run install-on-laptop.cmd on the PC again", "Компютърът не приема паролата на лаптопа.")
        elif why:
            say("worker", "Worker on the PC", False, f"It answers with an error ({why}). See CadForge\\cadforge.log on the PC", "Програмата на компютъра дава грешка.")
        else:
            say("worker", "Worker on the PC", True if h else None, "Answers" if h else "No answer. The PC sleeps or is off, or the worker is not running")
        if h:
            say("lmstudio", "LM Studio on the PC", bool(h.get("lmstudio")), "Answers" if h.get("lmstudio") else "Its server is not running, so chat and parts won't work",
                "LM Studio на компютъра не отговаря.", tell=False)      # often switched off on purpose
            low = number(ctx, "CHECK_PC_GB", 0, 100000)
            ds = h.get("disks") or []
            for d in ds:
                bad = d["free_gb"] < low
                say("disk-" + d["name"].lower(), f"PC disk {d['name']}", not bad, f"{d['free_gb']:.0f} of {d['total_gb']:.0f} GB free" + (". Make some room" if bad else ""),
                    f"На диска {d['name']} на компютъра остават {d['free_gb']:.0f} GB.")
    for d in backup.disks(["/", ctx.conf["DATA_DIR"]]):
        used = 1 - d["free_gb"] / d["total_gb"] if d["total_gb"] else 0
        home = d["name"] == "/" and ctx.conf.get("HOME_WATCH") == "1"         # the Home lab segment sends that message
        say("disk-laptop-" + d["name"], "Laptop disk", used <= 0.92, f"{d['free_gb']:.0f} of {d['total_gb']:.0f} GB free", f"Дискът на лаптопа е пълен на {used * 100:.0f}%.", tell=not home)
    if ctx.errors:
        say("segments", "Tools", False, "Did not load: " + ", ".join(ctx.errors) + ". Tools shows why", "Част от инструментите не се заредиха.")
    if ctx.conf["NTFY_URL"]:
        e = st["phone_error"]
        say("phone", "Messages to the phone", not e, f"The last one was not sent: {e}" if e else "Working", "Съобщенията към телефона не се изпращат.")
    if ctx.conf["CHECK_SERVICES"] == "1":
        for item in (ctx.conf.get("HOME_CHECKS") or "").split(";"):
            if "|" in item:
                name, url = (x.strip() for x in item.split("|", 1))
                up = answers(url)
                say("service-" + name, name, up, "Answers" if up else "Does not answer", f"{name} не отговаря.")
    return out


def answers(url):
    try:
        with urllib.request.urlopen(url, timeout=6) as r:
            return r.status < 500
    except urllib.error.HTTPError as e:
        return e.code < 500
    except Exception:
        return False


def check(ctx):
    rows = look(ctx)
    ctx.set("checks", {"at": time.time(), "rows": rows})
    return rows


def quiet(now=None):
    return not 8 <= time.localtime(now or time.time()).tm_hour < 22


def tell(ctx, rows, night=None):
    """One message for what is new and one for what is over. Remembers what was told, also after a restart."""
    told, seen = ctx.get("told") or {}, ctx.get("seen") or {}
    bad = {r["id"]: r for r in rows if r["tell"]}
    seen = {i: seen.get(i, 0) + 1 for i in bad}
    ctx.set("seen", seen)
    if ctx.conf["CHECK_WATCH"] != "1" or (quiet() if night is None else night):
        return
    new = [r for i, r in bad.items() if seen[i] >= 2 and i not in told]
    fine = {r["id"] for r in rows if r["ok"]}                       # "can't say now" is not "fine again"
    over = [i for i in told if i in fine or i not in {r["id"] for r in rows} and not i.startswith(("disk-", "lmstudio", "worker"))]
    if new and ctx.notify("\n".join(f"{r['name']}: {r['text']}" for r in new), title="Embron: please check", tags="warning", click=ctx.base_url() + "/#/s/backup"):
        told.update({r["id"]: r["name"] for r in new})
    if over and ctx.notify("Working again: " + ", ".join(told[i] for i in over), title="Embron: fixed", tags="white_check_mark"):
        for i in over:
            told.pop(i)
    ctx.set("told", told)


def last_stop(ctx):
    """How Embron ended the last time; systemd writes it down (ExecStopPost in embron.service)."""
    p = os.path.join(ctx.conf["DATA_DIR"], "last-stop")
    try:
        with open(p) as f:
            why = f.read().strip()
        os.remove(p)
    except OSError:
        return
    if why and why != "success":
        print("Embron stopped by itself:", why, flush=True)
        ctx.set("stopped", {"at": time.time(), "why": why})
        ctx.set("stop_told", False)


def tell_stop(ctx, night=None):
    s = ctx.get("stopped")
    if not s or ctx.get("stop_told") or ctx.conf["CHECK_WATCH"] != "1" or (quiet() if night is None else night) or time.time() - (ctx.get("stop_sent") or 0) < 6 * 3600:
        return
    if ctx.notify(f"Embron stopped by itself at {time.strftime('%H:%M', time.localtime(s['at']))} and started again. {STOPS.get(s['why'], ('It crashed.',))[0]}",
                  title="Embron: restarted", tags="warning"):
        ctx.set("stop_told", True)
        ctx.set("stop_sent", time.time())


def background(ctx):
    last_stop(ctx)
    time.sleep(90)                                     # let everything start first
    tried = 0
    while True:
        rows = check(ctx)
        now = time.time()
        mine = on_laptop(ctx)
        if (not mine or backup.made_at(mine[0]) < due(ctx)) and now - tried > 3600 and anything(ctx):
            tried = now
            try:
                make(ctx)
            except ValueError as e:
                print(e, flush=True)
            rows = check(ctx)
        _quietly(send_to_pc, ctx)
        tell(ctx, rows)
        tell_stop(ctx)
        time.sleep(EVERY)


# ------------------------------------------------------------------ the app, the chat, the briefing
def last_rows(ctx):
    c = ctx.get("checks") or {}
    return c.get("rows") or [] if time.time() - (c.get("at") or 0) < 3600 else []


def api(method, path, body, ctx):
    """The screen (ui.js): now = the self-check and the copies, make = a backup now, restore = put one back."""
    if path == "now" and method == "GET":
        rows, here = check(ctx), backup.listing(folder(ctx))
        pc = {b["name"]: b for b in ctx.get("pc") or []}
        names = {b["name"] for b in here}
        copies = [{**b, "laptop": True, "pc": b["name"] in pc} for b in here] + [{**b, "laptop": False, "pc": True} for n, b in pc.items() if n not in names]
        return {"checks": rows, "copies": sorted(copies, key=lambda b: b["name"], reverse=True), "awake": bool(ctx.state["desktop"])}
    if path == "make" and method == "POST":
        name = make(ctx)
        threading.Thread(target=lambda: _quietly(send_to_pc, ctx), daemon=True).start()
        return {"name": name}
    if path == "restore" and method == "POST":
        return restore(ctx, str(body.get("name")))
    return None


def _quietly(fn, *a):
    try:
        fn(*a)
    except (OSError, ValueError, http.client.HTTPException) as e:
        print("backup to the PC:", e, flush=True)


def instant(text, ctx, source):
    t = re.sub(r"(?i)^(please|моля)[, ]+|[\s.!?]+$", "", text.strip().lstrip("/"))
    if re.fullmatch(r"(?i)(make a |do a )?back ?up( now| yourself)?|(направи )?(резервно копие|бекъп)( сега)?", t):
        bg = bool(re.search("[а-я]", t, re.I))
        name = make(ctx)
        threading.Thread(target=lambda: _quietly(send_to_pc, ctx), daemon=True).start()
        n = backup.info(os.path.join(folder(ctx), name)).get("counts") or {}
        return (f"Готово. Запазих {n.get('notes', 0)} бележки и {n.get('chats', 0)} разговора." if bg else
                f"Done. I saved {n.get('notes', 0)} note{'s' * (n.get('notes') != 1)} and {n.get('chats', 0)} chat{'s' * (n.get('chats') != 1)}.")
    if re.fullmatch(r"(?i)(do a |run a )?self[- ]?check|check yourself|провери се|самопроверка", t):
        bg = bool(re.search("[а-я]", t, re.I))
        bad = [r for r in check(ctx) if r["ok"] is False]
        return "\n".join((r["bg"] if bg else f"{r['name']}: {r['text']}.") for r in bad) or ("Всичко работи." if bg else "Everything I can check is working.")
    return None


def card(ctx):
    """On the home screen only when something is wrong. LM Studio is told there already."""
    bad = [r for r in last_rows(ctx) if r["ok"] is False and r["id"] != "lmstudio"]
    return {"title": "Please check", "lines": [[r["name"], r["text"]] for r in bad[:3]]} if bad else None


def briefing(ctx, lang):
    """Only what needs you, and not what the Home lab segment says already."""
    return [f"{r['name']}: {r['text']}." if lang == "en" else r["bg"] for r in last_rows(ctx) if r["tell"]][:3] or None


def about(ctx):
    """For questions about Embron itself: the newest copy, and what the last self-check found."""
    mine, rows = on_laptop(ctx), last_rows(ctx)
    bad = [f"{r['name']}: {r['text']}" for r in rows if r["ok"] is False]
    return [f"The newest backup of notes, chats and settings is from {time.strftime('%d %b, %H:%M', time.localtime(backup.made_at(mine[0])))}." if mine else "There is no backup yet."] + \
           ([f"The self-check found a problem. {b}." for b in bad] or ["The last self-check found no problem."] if rows else [])
