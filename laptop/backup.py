#!/usr/bin/env python3
"""backup - copies of everything Embron knows, and putting one back.

In a copy: the database (notes, chats, reminders, job list, settings made in the app), your own segments, and
/etc/embron.conf without its passwords and tokens. Not in it: result files (parts, pictures) and the voice.
The laptop keeps its copies in <DATA_DIR>/backups. The worker on the PC uses the same file to keep a second one.

    sudo python3 /opt/embron/backup.py list              the copies on this laptop and on the PC
    sudo python3 /opt/embron/backup.py make              make one now
    sudo python3 /opt/embron/backup.py restore 3         put number 3 of the list back

The app does the first two and the database part of the third by itself (segments/backup). Python standard library only.
"""
import argparse, contextlib, datetime as dt, hashlib, io, json, os, re, shutil, sqlite3, subprocess, sys, tarfile, tempfile, time

NAME = re.compile(r"embron-(\d{4}-\d\d-\d\d-\d{6})(?:-([a-z]+(?:-[a-z]+)*))?\.tar\.gz")
SECRET = re.compile(r"TOKEN|PASS|SECRET|KEY$|_KEY")
MACHINE = ("DESKTOP_IP", "DESKTOP_MAC", "WOL_BROADCAST", "PUBLIC_URL", "CADFORGE_URL")      # the installer finds these out itself
WHAT = ("notes", "chats", "schedules", "jobs")
MAX_DB, MAX_OWN, ROOM = 2 << 30, 20 << 20, 200 << 20
DAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]


# ------------------------------------------------------------------ a folder of copies (laptop and PC)
def good_name(name):
    return bool(NAME.fullmatch(str(name)))


def made_at(name):
    return dt.datetime.strptime(NAME.fullmatch(name).group(1), "%Y-%m-%d-%H%M%S").timestamp()


def digest(path):
    with open(path, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest() if hasattr(hashlib, "file_digest") else hashlib.sha256(f.read()).hexdigest()


def info(path):
    """What is in a copy (info.json is always its first file); {} when it can't be read."""
    try:
        with tarfile.open(path, "r:gz") as t:
            m = t.next()
            if m and m.name == "info.json" and m.isfile() and m.size < 1 << 16:
                out = json.load(t.extractfile(m))
                return out if isinstance(out, dict) else {}
    except (OSError, EOFError, ValueError, tarfile.TarError):
        pass
    return {}


def listing(folder):
    """The copies in a folder, newest first."""
    names = [n for n in os.listdir(folder) if good_name(n)] if os.path.isdir(folder) else []
    out = []
    for n in sorted(names, reverse=True):
        p = os.path.join(folder, n)
        i = info(p)
        out.append({"name": n, "made": made_at(n), "size": os.path.getsize(p), "why": NAME.fullmatch(n).group(2), "version": i.get("version"),
                    "counts": i.get("counts") or {}, "readable": bool(i)})
    return out


def prune(folder, days=14, weeks=8, now=None):
    """Keep every copy of the last days, then one a week. The newest three always stay."""
    now, seen, gone = now or time.time(), set(), []
    for i, n in enumerate(sorted((n for n in os.listdir(folder) if good_name(n)), reverse=True)):
        t = made_at(n)
        week = dt.datetime.fromtimestamp(t).isocalendar()[:2]
        if i >= 3 and now - t > days * 86400 and (week in seen or now - t > (days + weeks * 7) * 86400):
            os.remove(os.path.join(folder, n))
            gone.append(n)
        elif now - t > days * 86400:
            seen.add(week)
    return gone


def receive(folder, name, read, size, sha):
    """Save a copy that comes in over the network: complete and unchanged, or not at all."""
    if not good_name(name):
        raise ValueError("not a backup name")
    os.makedirs(folder, mode=0o700, exist_ok=True)
    if shutil.disk_usage(folder).free < size + ROOM:
        raise OSError("the disk is too full for another backup")
    tmp, h = os.path.join(folder, name + ".part"), hashlib.sha256()
    try:
        with open(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_BINARY", 0), 0o600), "wb") as f:
            while size > 0:
                chunk = read(min(size, 1 << 18))
                if not chunk:
                    break
                f.write(chunk)
                h.update(chunk)
                size -= len(chunk)
            f.flush()
            os.fsync(f.fileno())
        if size or h.hexdigest() != sha:
            raise ValueError("the backup did not arrive in one piece")
        os.replace(tmp, os.path.join(folder, name))
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


def disks(paths):
    """Free space where these folders are, each disk once."""
    out, seen = [], set()
    for p in paths:
        try:
            p = os.path.abspath(p)
            while not os.path.exists(p) and os.path.dirname(p) != p:
                p = os.path.dirname(p)
            dev = os.stat(p).st_dev
            if dev not in seen:
                seen.add(dev)
                u = shutil.disk_usage(p)
                out.append({"name": os.path.splitdrive(p)[0] or p, "free_gb": round(u.free / 1e9, 1), "total_gb": round(u.total / 1e9, 1)})
        except OSError:
            pass
    return out


# ------------------------------------------------------------------ making a copy (laptop)
def without_secrets(text):
    """embron.conf with every password and token emptied: (text, their names)."""
    out, left = [], []
    for line in text.splitlines():
        m = re.match(r"\s*([A-Z_][A-Z0-9_]*)=(.*)", line)
        if m and SECRET.search(m.group(1)):
            if m.group(2).split("#")[0].strip().strip("\"'"):
                left.append(m.group(1))
            line = f'{m.group(1)}=""'
        elif m:
            line = re.sub(r"(://)[^/\s@\"']+@", r"\1", line)            # http://name:password@host
        out.append(line)
    return "\n".join(out) + "\n", left


def check_db(path):
    """Raise ValueError unless this is a healthy Embron database."""
    try:
        con = sqlite3.connect(path)
        try:
            bad = con.execute("PRAGMA quick_check").fetchone()[0]
            have = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        finally:
            con.close()
    except sqlite3.DatabaseError as e:
        raise ValueError(f"the database is damaged: {e}") from None
    if bad != "ok":
        raise ValueError(f"the database is damaged: {bad[:200]}")
    if not {"jobs", "kv", "notes", "settings", "chats", "messages"} <= have:
        raise ValueError("this is not an Embron database")


def counts(path):
    con = sqlite3.connect(path)
    try:
        have = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        return {t: con.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in WHAT if t in have}
    finally:
        con.close()


def own_segments(data):
    """[(path, name in the copy)] of your own segments: plain files only, and nothing huge."""
    out, total, root = [], 0, os.path.join(data, "segments")
    for d, dirs, files in os.walk(root):
        dirs[:] = sorted(x for x in dirs if x != "__pycache__" and not os.path.islink(os.path.join(d, x)))
        for f in sorted(files):
            p = os.path.join(d, f)
            if os.path.isfile(p) and not os.path.islink(p):
                total += os.path.getsize(p)
                if total > MAX_OWN:
                    raise ValueError(f"your own segments are bigger than {MAX_OWN >> 20} MB: keep data files somewhere else")
                out.append((p, "segments/" + os.path.relpath(p, root).replace(os.sep, "/")))
    return out


def make(data, conf_path=None, version="", why=None):
    """Make a copy and check it. Embron can keep running: SQLite gives a complete picture of one moment. Returns its name."""
    folder, db = os.path.join(data, "backups"), os.path.join(data, "embron.db")
    if not os.path.exists(db):
        raise ValueError("there is no database yet")
    os.makedirs(folder, mode=0o700, exist_ok=True)
    if shutil.disk_usage(folder).free < 2 * os.path.getsize(db) + ROOM:
        raise OSError("the laptop's disk is too full to make a backup")
    name = f"embron-{dt.datetime.now():%Y-%m-%d-%H%M%S}{'-' + why if why else ''}.tar.gz"
    if not good_name(name):
        raise ValueError("bad name")
    with tempfile.TemporaryDirectory(dir=folder, prefix=".making-") as tmp:
        copy = os.path.join(tmp, "embron.db")
        src, dst = sqlite3.connect(db, timeout=30), sqlite3.connect(copy)
        try:
            src.backup(dst)
            dst.execute("PRAGMA journal_mode=DELETE")          # one file, without the -wal beside it
        except sqlite3.DatabaseError as e:
            raise ValueError(f"the database can't be read: {e}") from None
        finally:
            src.close()
            dst.close()
        check_db(copy)
        about = {"version": version, "made": time.time(), "counts": counts(copy), "sha256": digest(copy), "left_out": []}
        conf = None
        if conf_path and os.path.exists(conf_path):
            with open(conf_path, encoding="utf-8-sig") as f:
                conf, about["left_out"] = without_secrets(f.read())
        own = own_segments(data)
        about["own_segments"] = sorted({n.split("/")[1] for _, n in own if n.count("/") > 1})
        out = os.path.join(tmp, name)
        with tarfile.open(out, "w:gz") as t:
            for n, text in (("info.json", json.dumps(about)), ("embron.conf", conf)):
                if text is not None:
                    m = tarfile.TarInfo(n)
                    m.size, m.mtime, m.mode = len(text.encode()), int(time.time()), 0o600
                    t.addfile(m, io.BytesIO(text.encode()))
            t.add(copy, "embron.db", filter=plain)
            for p, n in own:
                t.add(p, n, filter=plain)
        os.chmod(out, 0o600)
        with open(out, "rb") as f:
            os.fsync(f.fileno())
        unpack(out, os.path.join(tmp, "again.db"))              # read it back: a copy that can't be opened is no copy
        os.replace(out, os.path.join(folder, name))
    return name


def plain(m):
    m.uid = m.gid = 0
    m.uname = m.gname = ""
    return m


# ------------------------------------------------------------------ putting one back (laptop)
def unpack(path, to):
    """Take the database out of a copy and check it. Nothing else is written, whatever is in the file."""
    about = info(path)
    try:
        with tarfile.open(path, "r:gz") as t:
            m = t.getmember("embron.db")
            if not m.isfile() or m.size > MAX_DB:
                raise ValueError("this backup has no database")
            with t.extractfile(m) as src, open(to, "wb") as dst:
                shutil.copyfileobj(src, dst, 1 << 20)
    except (KeyError, EOFError, OSError, tarfile.TarError) as e:
        raise ValueError(f"this backup can't be read: {e}") from None
    if about.get("sha256") != digest(to):
        raise ValueError("this backup is damaged")
    check_db(to)
    return about


def next_day(ts, every, now):
    """The first time a repeating reminder is due from now on, at the same time of day."""
    d = dt.datetime.fromtimestamp(ts)
    fits = {"day": range(7), "weekday": range(5), "weekend": (5, 6)}.get(every) or ([DAYS.index(every)] if every in DAYS else range(7))
    day = max(d.date(), dt.date.fromtimestamp(now))
    for _ in range(9):
        t = dt.datetime.combine(day, d.time())
        if t.timestamp() > now and t.weekday() in fits:
            return t.timestamp()
        day += dt.timedelta(days=1)
    return now + 86400


def settle(path, live=None, now=None):
    """Make an old database fit for today, so putting it back starts nothing by itself:
      - unfinished jobs are not run again, and reminders whose time has passed are not sent all at once
      - messages from the phone that Embron has already answered are not answered again
      - new jobs get new numbers, because the result files of newer jobs are still on the disk
    live: the database in use now, if it can still be read. Returns how many old reminders were left out."""
    now, keep, seq = now or time.time(), [], {}
    try:
        if live and os.path.exists(live):
            old = sqlite3.connect(live, timeout=30)
            try:
                keep = old.execute("SELECT k,v FROM kv WHERE k='ntfy_since' OR k LIKE 'backup:%'").fetchall()
                seq = dict(old.execute("SELECT name,seq FROM sqlite_sequence"))
            finally:
                old.close()
    except sqlite3.DatabaseError:
        pass
    con = sqlite3.connect(path)
    try:
        with con:
            con.execute("UPDATE jobs SET status='cancelled', result='Not finished when this backup was made.' WHERE status IN ('queued','waking','running')")
            con.execute("DELETE FROM kv WHERE k='ntfy_since' OR k LIKE 'backup:%'")
            con.executemany("INSERT INTO kv VALUES (?,?)", keep)
            for name, n in seq.items():
                if not con.execute("UPDATE sqlite_sequence SET seq=MAX(seq,?) WHERE name=?", (n, name)).rowcount:
                    con.execute("INSERT INTO sqlite_sequence (name,seq) VALUES (?,?)", (name, n))
            missed = 0
            if con.execute("SELECT 1 FROM sqlite_master WHERE name='schedules'").fetchone():
                missed = con.execute("DELETE FROM schedules WHERE every='once' AND next_ts<=?", (now,)).rowcount
                for i, ts, every in con.execute("SELECT id,next_ts,every FROM schedules WHERE next_ts<=?", (now,)).fetchall():
                    con.execute("UPDATE schedules SET next_ts=? WHERE id=?", (next_day(ts, every, now), i))
        return missed
    finally:
        con.close()


def ready_to_restore(data, name, into):
    """Unpack a copy from the laptop's folder and settle it, without touching the database in use. Returns (info, reminders left out)."""
    if not good_name(name):
        raise ValueError("not a backup name")
    path = os.path.join(data, "backups", name)
    if not os.path.isfile(path):
        raise ValueError("that backup is not on the laptop")
    about = unpack(path, into)
    return about, settle(into, os.path.join(data, "embron.db"))


# ------------------------------------------------------------------ by hand, in a terminal
def merge_conf(now, old):
    """Today's embron.conf with the settings of an old one. Passwords, tokens and addresses that are set today stay."""
    rx = re.compile(r'(?m)^([A-Z_][A-Z0-9_]*)=("[^"\n]*"|\'[^\'\n]*\'|[^\s#]*)')
    have, changed = {m.group(1): m.group(2) for m in rx.finditer(now)}, []
    for m in rx.finditer(old):
        k, v = m.groups()
        cur = have.get(k)
        if not v.strip("\"'") or cur == v or (cur or "").strip("\"'") == v.strip("\"'") or SECRET.search(k) or k == "DATA_DIR":
            continue
        if k in MACHINE and (cur or "").strip("\"'"):
            continue
        changed.append(k)
        if cur is None:
            now = now.rstrip("\n") + f"\n{k}={v}\n"
        else:
            now = re.sub(rf"(?m)^{k}=(\"[^\"\n]*\"|'[^'\n]*'|[^\s#]*)", lambda _: f"{k}={v}", now, count=1)
    return now, changed


@contextlib.contextmanager
def as_owner(data):
    """With sudo: touch the data folder as the user it belongs to, so the files stay theirs and no link in it can lead root elsewhere."""
    root, who = hasattr(os, "geteuid") and os.geteuid() == 0, os.stat(data)
    if root:
        os.setegid(who.st_gid)
        os.seteuid(who.st_uid)
    try:
        yield
    finally:
        if root:
            os.seteuid(0)
            os.setegid(0)


def words(b):
    c = b["counts"]
    return ", ".join(f"{c[k]} {n}{'s' * (c[k] != 1)}" for k, n in (("notes", "note"), ("chats", "chat"), ("schedules", "reminder"), ("jobs", "job")) if c.get(k)) or ("nothing in it" if c else "can't be read")


def main():
    ap = argparse.ArgumentParser(description="Copies of Embron's notes, chats and settings")
    ap.add_argument("do", choices=("list", "make", "restore"))
    ap.add_argument("which", nargs="?", help="restore: the number or the name from the list; make: a word for the file name")
    ap.add_argument("--conf", default="/etc/embron.conf")
    ap.add_argument("--yes", action="store_true", help="don't ask")
    a = ap.parse_args()
    sys.dont_write_bytecode = True
    import embron
    conf = embron.load_conf(a.conf)
    embron.C.update(conf)
    data = conf["DATA_DIR"]
    folder = os.path.join(data, "backups")
    if a.do == "make":
        with as_owner(data):
            print("Made", make(data, a.conf, embron.VERSION, a.which))
        return
    rows = {b["name"]: {**b, "where": "laptop"} for b in listing(folder)}
    try:
        for b in embron.cf("/backups", timeout=8):
            if good_name(b.get("name")):
                rows.setdefault(b["name"], {**b, "where": "PC"})
    except Exception as e:
        print(f"(The PC's copies are not in this list: {e})")
    rows = sorted(rows.values(), key=lambda b: b["name"], reverse=True)
    for i, b in enumerate(rows, 1):
        print(f"{i:3}  {dt.datetime.fromtimestamp(b['made']):%a %d %b %Y %H:%M}  on the {b['where']:6}  {words(b)}" + (f"  ({b['why']})" if b["why"] else ""))
    if a.do == "list" or not rows:
        return print("" if rows else "There are no backups yet.")
    b = next((b for i, b in enumerate(rows, 1) if a.which in (str(i), b["name"])), None)
    if not b:
        raise SystemExit("\nSay which one, by its number:  sudo python3 /opt/embron/backup.py restore 1")
    if not a.yes and input(f"\nPut back number {rows.index(b) + 1}? What Embron knows now is saved first. [y/N] ").strip().lower() not in ("y", "yes"):
        raise SystemExit("Nothing was changed.")
    if b["where"] == "PC":
        got = embron.cf(f"/backups/{b['name']}", raw=True, timeout=300)
        with as_owner(data):
            receive(folder, b["name"], io.BytesIO(got).read, len(got), b["sha256"])
    service = shutil.which("systemctl") and subprocess.run(["systemctl", "is-enabled", "-q", "embron"], stderr=subprocess.DEVNULL).returncode == 0
    if service:
        subprocess.run(["systemctl", "stop", "embron"], check=True)
    try:
        with as_owner(data):
            about, old, put, missed = put_back(data, b["name"], a.conf, embron.VERSION)
        if old and os.path.exists(a.conf):
            with open(a.conf, encoding="utf-8-sig") as f:
                now = f.read()
            text, changed = merge_conf(now, old)
            if changed:
                shutil.copy2(a.conf, a.conf + ".before-restore")
                with open(a.conf, "w", encoding="utf-8") as f:      # keeps the file's owner and rights
                    f.write(text)
                print("Settings put back in", a.conf + ":", ", ".join(changed))
            now_set = embron.load_conf(a.conf)
            empty = [k for k in about.get("left_out") or [] if not now_set.get(k)]
            if empty:
                print("Passwords and tokens are never in a backup. Fill in by hand:", ", ".join(empty))
        if put:
            print("Your own segments put back:", ", ".join(put))
        if missed:
            print(f"Reminders left out because their time has passed: {missed}")
        print(f"Done. Embron is back as it was on {dt.datetime.fromtimestamp(b['made']):%a %d %b %Y %H:%M}.")
    finally:
        if service:
            subprocess.run(["systemctl", "start", "embron"])


def put_back(data, name, conf_path, version):
    """Swap the database file for the one in a copy (Embron must be stopped), and add the own segments that are missing."""
    folder, db = os.path.join(data, "backups"), os.path.join(data, "embron.db")
    new = os.path.join(folder, ".restore.db")
    saved = None
    try:
        saved = make(data, conf_path, version, "before-restore")
        if any(info(os.path.join(folder, saved))["counts"].values()):
            print("Saved what was there as", saved)
        else:                                           # a new laptop: nothing to go back to
            os.remove(os.path.join(folder, saved))
    except (ValueError, OSError) as e:                  # damaged or missing: that is why we are here
        print("What was there could not be saved as a backup:", e)
    try:
        about, missed = ready_to_restore(data, name, new)
        for end in ("", "-wal", "-shm"):
            if os.path.exists(db + end):
                os.remove(db + end) if saved else os.replace(db + end, f"{db}.damaged{end}")
        os.replace(new, db)
    finally:
        if os.path.exists(new):
            os.remove(new)
    put = set()
    with tarfile.open(os.path.join(folder, name), "r:gz") as t:
        members = {m.name: m for m in t if m.isfile()}
        old = t.extractfile(members["embron.conf"]).read().decode() if "embron.conf" in members else ""
        there = set(os.listdir(os.path.join(data, "segments"))) if os.path.isdir(os.path.join(data, "segments")) else set()
        for n, m in members.items():
            parts = n.split("/")
            if parts[0] == "segments" and len(parts) > 2 and parts[1] not in there and all(re.fullmatch(r"\w[\w. ()-]*", p) for p in parts):
                to = os.path.join(data, *parts)
                os.makedirs(os.path.dirname(to), exist_ok=True)
                with t.extractfile(m) as src, open(to, "wb") as f:
                    shutil.copyfileobj(src, f)
                put.add(parts[1])
    return about, old, sorted(put), missed


if __name__ == "__main__":
    main()
