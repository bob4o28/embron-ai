"""power - wake the AI desktop or put it to sleep ("wake", "put the PC to sleep", "събуди компютъра")."""
import re

PC = r"( the| my)? (pc|desktop|computer|windows pc)"
WAKE = re.compile(rf"wake|(wake|turn on|start|boot)( up)?{PC}( up)?|(събуди|включи|пусни) (компютъра|пс-то|pc-то)", re.I)
SLEEP = re.compile(rf"sleep|(put|send){PC} to sleep|(приспи|изключи) (компютъра|пс-то|pc-то)", re.I)


def instant(text, ctx, source):
    t = re.sub(r"(?i)^(please|моля)[, ]+|[ ,]*(please|моля)?[\s.!?]*$", "", text.strip().lstrip("/"))
    w = "wake" if WAKE.fullmatch(t) else "sleep" if SLEEP.fullmatch(t) else None
    if not w:
        return None
    return ("Waking the desktop." if w == "wake" else "Putting the desktop to sleep."), ctx.add_job(w, source)


def run(job, ctx):
    if job["text"] == "sleep":
        ctx.desktop("/sleep", {}, timeout=5)
        ctx.state["woke_desktop_at"] = 0.0
        ctx.update_job(job["id"], status="done", result="The desktop goes to sleep in about 10 seconds.")
    else:
        ctx.ensure_desktop(job["id"])
        ctx.update_job(job["id"], status="done", result="The desktop is awake.")
    if job["source"] != "web" or not ctx.someone_watching():
        ctx.notify(ctx.get_job(job["id"])["result"], tags="zzz" if job["text"] == "sleep" else "sunrise")
