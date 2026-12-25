"""power - wake the AI desktop, put it to sleep or free its graphics card ("wake", "put the PC to sleep", "събуди компютъра",
"free the graphics card", "освободи видеокартата"), and CAD mode: Embron stays off the graphics card until you bring it back
("CAD mode", "game mode", "Embron back", "режим CAD", "върни Емброн")."""
import re, urllib.error

PC = r"( the| my)? (pc|desktop|computer|windows pc)"
WAKE = re.compile(rf"wake|(wake|turn on|start|boot)( up)?{PC}( up)?|(събуди|включи|пусни) (компютъра|пс-то|pc-то)", re.I)
SLEEP = re.compile(rf"sleep|(put|send){PC} to sleep|(приспи|изключи) (компютъра|пс-то|pc-то)", re.I)

FREE = re.compile(r"(free|clear|empty|release)( up)?( the| my)? (graphics card|graphics memory|video memory|gpu( memory)?|vram)|unload( the| all)?( chat)? models?|"
                  r"(освободи|изчисти) (видеокартата|видео ?паметта|графичната карта|vram-?а?)", re.I)

# speech recognition writes "cat mode" for "CAD mode"
MODE = r"(?:the )?(?:cad|cat|game|gaming)[ -]mode"
BG_MODE = r"(?:режима?|режимът)(?: за)? (?:cad|кад|игра|игри)|(?:cad|кад|игрови|игровия|гейм)[ -]режима?"
MODE_OFF = re.compile(rf"(?:turn off|switch off|end|stop|exit|leave|quit) {MODE}|{MODE} off|turn {MODE} off|(?:bring )?embron,?(?: come)? back|bring back embron|come back,? embron|"
                      rf"(?:изключи|спри|край на|излез от) (?:{BG_MODE})|(?:{BG_MODE}) (?:изключи|край)|върни (?:се,? )?(?:embron|емброн)|(?:embron|емброн),? върни се", re.I)
MODE_ON = re.compile(rf"(?:(?:turn on|switch on|start|enter|go (?:in)?to|activate) )?{MODE}(?: on)?|turn {MODE} on|(?:(?:включи|пусни|влез в) )?(?:{BG_MODE})", re.I)

ORDERS = ((WAKE, "wake", "Waking the desktop."), (SLEEP, "sleep", "Putting the desktop to sleep."), (FREE, "free", "Freeing the graphics card."),
          (MODE_OFF, "mode-off", "Bringing Embron back."), (MODE_ON, "mode-on", "Turning on CAD mode."))


def order(text):
    """The order in a message, as (word, answer), or None when it is about something else."""
    t = re.sub(r"(?i)^(please|моля)[, ]+|[ ,]*(please|моля)?[\s.!?]*$", "", text.strip().lstrip("/"))
    return next(((word, says) for words, word, says in ORDERS if words.fullmatch(t)), None)


def instant(text, ctx, source):
    got = order(text)
    if not got:
        return None
    if got[0] in ("free", "mode-on", "mode-off") and not ctx.state["desktop"] and not ctx.desktop_health():      # never wake the PC for this
        return "The PC is asleep, so its graphics card is free." if got[0] != "mode-off" else "The PC is asleep, and CAD mode is off.", None
    return got[1], ctx.add_job(got[0], source)


def mode(ctx, on):
    """CAD mode on or off on the PC. Returns what to tell the person."""
    try:
        got = ctx.desktop("/mode", {"hold": on}, timeout=90)
    except urllib.error.HTTPError as e:
        if e.code == 404:
            raise RuntimeError("The worker on the PC is an older version. Run install-cadforge.ps1 from the newest kit there.") from None
        raise
    ctx.desktop_health()                                       # the queue and the open apps hear of it at once
    if not on:
        return "Embron is back. The chat model loads when you ask something, and jobs that waited start now."
    if got.get("busy"):
        return "CAD mode is on. The PC finishes what it is doing first, then the graphics card is yours."
    return "CAD mode is on" + (f": {got['free_mb'] / 1024:.1f} GB of the graphics card is free." if got.get("free_mb") else ".") + " Say \"Embron back\" when you are done."


def run(job, ctx):
    if job["text"] == "sleep":
        ctx.desktop("/sleep", {}, timeout=5)
        ctx.state["woke_desktop_at"] = 0.0
        ctx.update_job(job["id"], status="done", result="The desktop goes to sleep in about 10 seconds.")
    elif job["text"] == "free":
        mb = ctx.desktop("/llm/free", {}, timeout=60).get("free_mb")
        ctx.desktop_health()
        ctx.update_job(job["id"], status="done", result="The graphics card is free" + (f": {mb / 1024:.1f} GB." if mb else ".") + " The chat model comes back when you ask something.")
    elif job["text"] in ("mode-on", "mode-off"):
        ctx.update_job(job["id"], status="done", result=mode(ctx, job["text"] == "mode-on"))
    else:
        ctx.ensure_desktop(job["id"])
        ctx.update_job(job["id"], status="done", result="The desktop is awake.")
    if job["source"] != "web" or not ctx.someone_watching():
        ctx.notify(ctx.get_job(job["id"])["result"], tags="zzz" if job["text"] == "sleep" else "sunrise")
