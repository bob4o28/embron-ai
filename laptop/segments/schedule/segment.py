"""schedule - reminders and recurring jobs. Times are the laptop's local time.

  remind me at 18:30 to call the supplier          one reminder today (tomorrow if 18:30 has passed)
  remind me in 20 min check the oven
  remind me tomorrow at 9 send the quote
  remind me on 2026-12-24 10:00 order sheet
  every day at 07:30 home                         run an Embron command on a schedule
  every monday at 8:00 ask what's a good spinning lubricant for aluminium
  every weekday at 17:00 remind me to back up the job files
  schedules                                        list them
  unschedule <id>                                  delete one
  напомни ми в 18:30 / след 20 минути / утре в 9 да ...     the same in Bulgarian
  всеки ден в 7:30 брифинг, всеки понеделник в 8 напомни ми да ...
"""
import datetime as dt, re, time

DAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
BG_DAYS = {"ден": "day", "делник": "weekday", "делничен ден": "weekday", "уикенд": "weekend", "понеделник": "monday", "вторник": "tuesday",
           "сряда": "wednesday", "четвъртък": "thursday", "петък": "friday", "събота": "saturday", "неделя": "sunday"}
TIME = r"(\d{1,2})(?::(\d{2}))?\s*(am|pm)?"


def setup(ctx):
    ctx.sql("""CREATE TABLE IF NOT EXISTS schedules (id INTEGER PRIMARY KEY AUTOINCREMENT,
               every TEXT, hh INTEGER, mm INTEGER, next_ts REAL, kind TEXT, text TEXT, created REAL)""")


def _hm(h, m, ap):
    h, m = int(h), int(m or 0)
    if ap and ap.lower() == "pm" and h < 12:
        h += 12
    if ap and ap.lower() == "am" and h == 12:
        h = 0
    if not (0 <= h < 24 and 0 <= m < 60):
        raise ValueError("that time doesn't exist")
    return h, m


def next_time(every, hh, mm, after=None):
    """Next run after `after` for every = day | weekday | weekend | monday..sunday."""
    now = dt.datetime.fromtimestamp(after or time.time())
    cand = now.replace(hour=hh, minute=mm, second=0, microsecond=0)
    for _ in range(9):
        if cand > now:
            wd = cand.weekday()
            if (every == "day" or (every == "weekday" and wd < 5) or (every == "weekend" and wd >= 5)
                    or (every in DAYS and DAYS.index(every) == wd)):
                return cand.timestamp()
        cand += dt.timedelta(days=1)
    raise ValueError("can't work out the next time")


def parse_once(rest):
    """'at 18:30 X' / 'in 20 min X' / 'tomorrow at 9 X' / 'on 2026-12-24 10:00 X' -> (timestamp, X)."""
    now = dt.datetime.now()
    m = re.match(r"(?i)in\s+(\d+)\s*(m|min|mins|minutes?|h|hrs?|hours?|d|days?)\b\s*(?:to\s+)?(.*)$", rest, re.S)
    if m:
        n, unit = int(m.group(1)), m.group(2)[0].lower()
        secs = n * {"m": 60, "h": 3600, "d": 86400}[unit]
        return time.time() + secs, m.group(3)
    m = re.match(r"(?i)on\s+(\d{4}-\d{2}-\d{2})\s+(?:at\s+)?" + TIME + r"\s*(?:to\s+)?(.*)$", rest, re.S)
    if m:
        h, mi = _hm(m.group(2), m.group(3), m.group(4))
        d = dt.datetime.strptime(m.group(1), "%Y-%m-%d").replace(hour=h, minute=mi)
        return d.timestamp(), m.group(5)
    m = re.match(r"(?i)(tomorrow\s+)?(?:at\s+)" + TIME + r"\s*(?:to\s+)?(.*)$", rest, re.S) or \
        re.match(r"(?i)(tomorrow\s+)(?:at\s+)?" + TIME + r"\s*(?:to\s+)?(.*)$", rest, re.S)
    if m:
        h, mi = _hm(m.group(2), m.group(3), m.group(4))
        d = now.replace(hour=h, minute=mi, second=0, microsecond=0)
        if m.group(1):
            d += dt.timedelta(days=1)
        elif d <= now:
            d += dt.timedelta(days=1)
        return d.timestamp(), m.group(5)
    raise ValueError("I didn't get the time. Try: remind me at 18:30 ..., in 20 min ..., tomorrow at 9 ...")


def english(t):
    """A Bulgarian reminder in the words the rest of this file understands; None if it isn't one."""
    m = re.match(r"(?is)(?:моля[, ]+)?напомни(?:\s+ми)?\s+(.+)$", t)
    if m:
        r = m.group(1)
        r = re.sub(r"(?i)^след\s+(?:един\s+)?час\b", "след 1 час", r)
        r = re.sub(r"(?i)^след\s+(\d+)\s*(минути|минута|мин|часа|час|ч|дни|ден|дена)\b\.?", lambda k: f"in {k.group(1)} " +
                   {"м": "min", "ч": "h", "д": "days"}[k.group(2)[0].lower()], r)
        r = re.sub(r"(?i)^утре\s+(?:във\s+|в\s+)?(?=\d)", "tomorrow at ", r)
        r = re.sub(r"(?i)^(?:днес\s+)?(?:във|в)\s+(?=\d)", "at ", r)
        r = re.sub(r"(?i)^((?:tomorrow )?at \d{1,2}(?::\d{2})?)\s*(?:часа|ч\.?)(?=\s)", r"\1", r)
        return "remind me " + re.sub(r"(?i)^((?:tomorrow )?at \d{1,2}(?::\d{2})?|in \d+ \w+)[,]?\s+", r"\1 ", r)
    m = re.match(r"(?is)(?:всек[иа]|всяка)\s+(" + "|".join(sorted(BG_DAYS, key=len, reverse=True)) + r")\s+(?:във\s+|в\s+)?(\d{1,2}(?::\d{2})?)\s*(?:часа\s+)?(.+)$", t)
    if m:
        what = re.sub(r"(?i)^напомни(?:\s+ми)?\s+", "remind me ", m.group(3))
        return f"every {BG_DAYS[m.group(1).lower()]} at {m.group(2)} {what}"
    return None


def fmt(ts, bg=False):
    d = dt.datetime.fromtimestamp(ts)
    if bg:
        days = (d.date() - dt.date.today()).days
        return f"{'днес' if not days else 'утре' if days == 1 else d.strftime('%d.%m')} в {d:%H:%M}"
    day = "today" if d.date() == dt.date.today() else ("tomorrow" if d.date() == dt.date.today() + dt.timedelta(days=1)
                                                       else d.strftime("%a %d %b"))
    return f"{day} {d:%H:%M}"


def instant(text, ctx, source):
    t = re.sub(r"(?i)^please[, ]+", "", text.strip())
    bg = english(t)
    t = bg or t
    try:
        m = re.match(r"(?is)remind(?:\s+me)?\s+(.+)$", t)
        if m:
            ts, what = parse_once(m.group(1).strip())
            what = what.strip(" .") or "(reminder)"
            sid = ctx.sql("INSERT INTO schedules (every,hh,mm,next_ts,kind,text,created) VALUES (?,?,?,?,?,?,?)",
                          ("once", 0, 0, ts, "remind", what, time.time()))
            if bg:
                return f"Добре, ще ти напомня {fmt(ts, True)}: {what}."
            return f"OK, I'll remind you {fmt(ts)}: {what}  (schedule {sid})"
        m = re.match(r"(?is)every\s+(day|weekday|weekend|" + "|".join(DAYS) + r")s?\s+(?:at\s+)?" + TIME + r"\s+(.+)$", t)
        if m:
            every = m.group(1).lower()
            hh, mm = _hm(m.group(2), m.group(3), m.group(4))
            cmd = m.group(5).strip(" .")
            kind = "remind" if re.match(r"(?i)remind(\s+me)?(\s+to)?\s+", cmd) else "command"
            if kind == "remind":
                cmd = re.sub(r"(?i)^remind(\s+me)?(\s+to)?\s+", "", cmd)
            ts = next_time(every, hh, mm)
            sid = ctx.sql("INSERT INTO schedules (every,hh,mm,next_ts,kind,text,created) VALUES (?,?,?,?,?,?,?)",
                          (every, hh, mm, ts, kind, cmd, time.time()))
            if bg:
                return f"Добре, записах го. Първият път е {fmt(ts, True)}: {cmd}."
            return f"OK, every {every} at {hh:02d}:{mm:02d}: {cmd}. First time {fmt(ts)}  (schedule {sid})"
    except ValueError as e:
        return "Не разбрах часа. Опитай така: напомни ми в 18:30 да ..., след 20 минути ..., утре в 9 ..." if bg else f"Can't do that: {e}"
    if re.fullmatch(r"(?i)(my )?(schedules?|reminders?)[.?!]*|(моите )?напомняния(та)?[.?!]*", t):
        rows = ctx.sql("SELECT * FROM schedules ORDER BY next_ts")
        return "\n".join(f"{r['id']}. {fmt(r['next_ts'])}" + ("" if r["every"] == "once" else f" (every {r['every']})") +
                         f": {r['text'][:70]}" for r in rows) or "Nothing scheduled."
    m = re.fullmatch(r"(?i)(unschedule|cancel)\s+#?(\d+)", t)
    if m:
        r = ctx.sql("SELECT * FROM schedules WHERE id=?", (int(m.group(2)),), one=True)
        if not r:
            return f"There is no schedule {m.group(2)}."
        ctx.sql("DELETE FROM schedules WHERE id=?", (r["id"],))
        return f"Deleted schedule {r['id']}: {r['text'][:70]}"
    return None


def background(ctx):
    while True:
        for r in ctx.sql("SELECT * FROM schedules WHERE next_ts<=?", (time.time(),)):
            if r["kind"] == "remind":
                ctx.notify(r["text"], title="Embron: reminder", tags="alarm_clock")
                ctx.emit("reminder", {"text": r["text"]})             # an open app shows it, and reads it aloud if you want
            else:
                reply = ctx.handle_text(r["text"], "schedule")
                if reply and not reply.startswith("Got it"):      # queued jobs report when they finish
                    ctx.notify(reply, title=f"Embron: {r['text'][:50]}", tags="calendar")
            if r["every"] == "once":
                ctx.sql("DELETE FROM schedules WHERE id=?", (r["id"],))
            else:
                ctx.sql("UPDATE schedules SET next_ts=? WHERE id=?",
                        (next_time(r["every"], r["hh"], r["mm"], after=time.time() + 30), r["id"]))
        time.sleep(20)


def rows(ctx):
    return [{**r, "when": fmt(r["next_ts"])} for r in ctx.sql("SELECT * FROM schedules ORDER BY next_ts")]


def api(method, path, body, ctx):
    """The Reminders screen (ui.js) calls this: /api/s/schedule/x/items."""
    if path != "items":
        return None
    if method == "DELETE":
        ctx.sql("DELETE FROM schedules WHERE id=?", (int(body["id"]),))
    if method == "POST":
        text = str(body.get("text") or "").strip()[:1000]
        if not text:
            raise ValueError("Say what it is about.")
        every, hh, mm = body.get("every") or "once", 0, 0
        if every == "once":
            ts = dt.datetime.fromisoformat(str(body.get("at") or "")).timestamp()
            if ts < time.time() - 60:
                raise ValueError("That time has passed.")
        else:
            if every not in ["day", "weekday", "weekend"] + DAYS:
                raise ValueError("Pick how often.")
            hh, mm = _hm(*str(body.get("time") or "").split(":")[:2], None)
            ts = next_time(every, hh, mm)
        ctx.sql("INSERT INTO schedules (every,hh,mm,next_ts,kind,text,created) VALUES (?,?,?,?,?,?,?)",
                (every, hh, mm, ts, "command" if body.get("kind") == "command" else "remind", text, time.time()))
    return rows(ctx)


def card(ctx):
    """The next few reminders on the home screen."""
    items = rows(ctx)
    today = [d.hour + d.minute / 60 for d in (dt.datetime.fromtimestamp(r["next_ts"]) for r in items) if d.date() == dt.date.today()]
    return {"title": "Next", "lines": [[r["when"], r["text"]] for r in items[:3]], "marks": today} if items else None


def briefing(ctx, lang):
    """Today's reminders for the spoken briefing."""
    now = time.time()
    items = [r for r in ctx.sql("SELECT * FROM schedules WHERE kind='remind' ORDER BY next_ts") if now < r["next_ts"] and
             dt.date.fromtimestamp(r["next_ts"]) == dt.date.today()][:3]
    if not items:
        return ["There are no more reminders today." if lang == "en" else "Днес няма повече напомняния."]
    return [f"{'At' if lang == 'en' else 'В'} {dt.datetime.fromtimestamp(r['next_ts']):%H:%M}: {r['text']}." for r in items]


def about(ctx):
    """For questions about Embron itself."""
    n = ctx.sql("SELECT COUNT(*) AS n FROM schedules", one=True)["n"]
    return [f"Reminders and schedules set: {n}."]
