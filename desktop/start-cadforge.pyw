# start-cadforge.pyw - runs at logon (Task Scheduler "CadForge worker") with pythonw, so there is no window to close.
# Makes sure the LM Studio server is up, runs the worker on :6710 and starts it again if it stops.
# The model loads on demand and unloads after 15 idle minutes, so the GPU stays free for other apps.
import json, msvcrt, os, subprocess, sys, time, urllib.parse, urllib.request

ROOT = os.path.dirname(os.path.abspath(__file__))
LOG = os.path.join(ROOT, "cadforge.log")
LMS = os.path.join(os.environ["USERPROFILE"], ".lmstudio", "bin", "lms.exe")
NO_WINDOW = 0x08000000


def bind():
    """The network setting LM Studio had: "lms server start" would otherwise close it to other devices again."""
    try:
        with open(os.path.join(os.environ["USERPROFILE"], ".lmstudio", ".internal", "http-server-config.json"), encoding="utf-8-sig") as f:
            return ["--bind", json.load(f)["networkInterface"]]
    except (OSError, ValueError, KeyError):
        return []


def lmstudio():
    try:
        with open(os.path.join(ROOT, "app", "cadforge.json"), encoding="utf-8-sig") as f:
            url = json.load(f)["lmstudio_url"].rstrip("/")
        at = urllib.parse.urlsplit(url)
        port = str(at.port or 1234)
    except (OSError, ValueError, KeyError):
        return
    if at.hostname not in ("127.0.0.1", "localhost") or not os.path.exists(LMS):
        return
    for _ in range(6):
        try:
            urllib.request.urlopen(url + "/models", timeout=3).close()
            return
        except OSError:
            try:
                subprocess.run([LMS, "server", "start", "--port", port, *bind()], creationflags=NO_WINDOW, timeout=60,
                               stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            except (OSError, subprocess.TimeoutExpired):
                pass
            time.sleep(10)


def fresh_log():
    """Start a new log when the old one is big or was written by PowerShell (another text encoding)."""
    try:
        with open(LOG, "rb") as f:
            odd = f.read(2) == b"\xff\xfe"
        if odd or os.path.getsize(LOG) > 5_000_000:
            os.replace(LOG, os.path.join(ROOT, "cadforge.old.log"))
    except OSError:
        pass


def main():
    lock = open(os.path.join(ROOT, "worker.lock"), "a")   # only one of these at a time
    try:
        msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
    except OSError:
        sys.exit("already running")
    lmstudio()
    wait = 5
    while True:
        fresh_log()
        t = time.time()
        with open(LOG, "ab") as log:
            log.write(time.strftime("%Y-%m-%d %H:%M:%S starting the worker\n").encode())
            log.flush()
            code = subprocess.call([os.path.join(ROOT, "venv", "Scripts", "python.exe"), "-u", "server.py"],
                                   cwd=os.path.join(ROOT, "app"), creationflags=NO_WINDOW,
                                   stdin=subprocess.DEVNULL, stdout=log, stderr=log)
            log.write(time.strftime(f"%Y-%m-%d %H:%M:%S the worker stopped (code {code})\n").encode())
        wait = 5 if time.time() - t > 300 else min(wait * 2, 300)
        time.sleep(wait)


main()
