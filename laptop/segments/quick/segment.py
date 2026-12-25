"""quick - small questions the laptop answers by itself, at once, also while the PC sleeps: the time and date, sums, timers,
inches and millimetres, and what is going on. Only messages that are clearly one of these; everything else goes on."""
import datetime as dt, math, re

import voice

DAYS = {"en": "Monday Tuesday Wednesday Thursday Friday Saturday Sunday".split(),
        "bg": "понеделник вторник сряда четвъртък петък събота неделя".split()}
SPELLED = {**{voice.en_int(n): n for n in range(101)}, **{voice.bg_int(n): n for n in range(101)}, **{voice.bg_int(n, "m"): n for n in (1, 2)},
           **{voice.bg_int(n, "f"): n for n in (1, 2)}}
SPELLED_RE = re.compile(r"(?<!\w)(" + "|".join(sorted(map(re.escape, SPELLED), key=len, reverse=True)) + r")(?!\w)", re.I)
N = r"(?:\d+(?:[.,]\d+)?)"
SIGNS = ((r"multiplied by|times|умножено по|по|[x×х*]", "*"), (r"divided by|over|делено на|разделено на|[/÷]", "/"),
         (r"plus|плюс|\+", "+"), (r"minus|минус|[-−–]", "-"))
ASKS = r"(?:(?:what(?:'s| is| are)|how much (?:is|are)|calculate|compute|колко (?:е|са|прави|правят)|изчисли|пресметни)\s+)?"
TIME = re.compile(r"(?:(?:what(?:'s| is) the |do you have the |tell me the )?(?:current )?time(?: is it)?(?: now)?|what time is it(?: now)?|"
                  r"колко (?:е|ли е) (?:часът|часа)(?: сега)?|кое време е)", re.I)
DATE = re.compile(r"(?:what(?:'s| is) (?:the |today'?s )?(?:date|day)(?: today| is it)?|what (?:day|date) is (?:it|today)(?: today)?|"
                  r"what(?:'s| is) today|(?:кой|какъв) ден (?:е|сме)(?: днес)?|коя дата (?:е|сме)(?: днес)?|кой ден е днес)", re.I)
HELLO = re.compile(r"(?:hello|hi|hey)(?: there)?|здравей(?:те)?|здрасти|ало", re.I)
THANKS = re.compile(r"(?:ok(?:ay)?|great|perfect)?\s*(?:thanks|thank you)(?: very much| a lot)?|(?:добре|супер)?\s*(?:благодаря|мерси)(?: ти| много)*", re.I)
STATE = re.compile(r"(?:what are you doing|what(?:'s| is) (?:going on|running|happening)|is (?:the |my )?(?:pc|computer|desktop) (?:on|awake|asleep|sleeping|ready)|"
                   r"are you (?:busy|ready)|какво (?:правиш|се случва|става)|(?:буден|включен|готов) ли е (?:компютърът|компютъра)|"
                   r"(?:компютърът|компютъра) (?:буден|включен|готов) ли е|зает[аи]? ли си)", re.I)
TIMER = re.compile(r"(?:set |start )?(?:a |an )?(?:timer (?:for |of )?(\d+) ?(min\w*|hours?|h)|(\d+)[ -](min\w*|hours?) timer)|"
                   r"(?:пусни |сложи |нагласи )?(?:ми )?таймер (?:за |от )?(\d+) ?(мин\w*|час\w*)", re.I)
INCH = re.compile(rf"{ASKS}(?:convert |how many (?:mm|millimet(?:er|re)s) (?:is|are|in) )?({N}) ?(?:inch(?:es)?|in|\"|инча?)(?: ?(?:to|in|в|на) (?:mm|millimet(?:er|re)s|мм|милиметр[аи]))?", re.I)
TO_INCH = re.compile(rf"{ASKS}(?:convert )?({N}) ?(?:mm|millimet(?:er|re)s|мм|милиметр[аи]) (?:to|in|в) (?:inch(?:es)?|инч(?:а|ове)?)", re.I)


def figure(x, bg):
    """A number as people write it: up to four decimals, no zeros behind."""
    s = f"{x:.4f}".rstrip("0").rstrip(".") if abs(x) < 1e12 else f"{x:.6g}"
    s = "0" if s == "-0" else s
    return s.replace(".", ",") if bg else s


def num(s):
    return float(s.replace(",", "."))


def total(t):
    """'12 * 7 - 4' -> 80.0, or None when it is not only a sum."""
    for words, sign in SIGNS:
        t = re.sub(rf"(?<=[\d\s])\s*(?:{words})\s*(?=\s*-?\d)", f" {sign} ", t, flags=re.I)
    if not re.fullmatch(rf"-?{N}(?:\s+[-+*/]\s+-?{N})+", t.strip()):
        return None
    parts = t.split()
    vals, ops = [num(parts[0])], []
    for op, v in zip(parts[1::2], map(num, parts[2::2])):
        if op == "*":
            vals[-1] *= v
        elif op == "/":
            if not v:
                return None
            vals[-1] /= v
        else:
            ops.append(op)
            vals.append(v)
    out = vals[0]
    for op, v in zip(ops, vals[1:]):
        out = out + v if op == "+" else out - v
    return out


def sums(t, bg):
    m = re.fullmatch(rf"{ASKS}({N}) ?(?:%|percent|процента?|на сто) (?:of|от) ({N}) ?%?", t, re.I)       # "of 80%" is how speech is often written down
    if m:
        return figure(num(m.group(1)) * num(m.group(2)) / 100, bg)
    m = re.fullmatch(rf"{ASKS}(?:the )?(?:square root of|корен(?: квадратен)? от) ({N})", t, re.I)
    if m:
        return figure(math.sqrt(num(m.group(1))), bg)
    m = TO_INCH.fullmatch(t)
    if m:
        return figure(num(m.group(1)) / 25.4, bg) + (" инча" if bg else " inches")
    m = INCH.fullmatch(t)
    if m and re.search(r"(?i)mm|millim|мм|милим", t):
        return figure(num(m.group(1)) * 25.4, bg) + (" мм" if bg else " mm")
    rest = re.sub(rf"^{ASKS}", "", t, flags=re.I)
    if rest == t and re.search(r"\d[-–/]\d", t):              # a phone number or a date, not a sum
        return None
    x = total(rest)
    return None if x is None else figure(x, bg)


def going_on(ctx, bg):
    d = ctx.state["desktop"]
    out = ["Компютърът е буден." if bg else "The PC is awake."] if d else ["Компютърът спи." if bg else "The PC is asleep."]
    if d and d.get("hold"):
        out.append("CAD режимът е включен." if bg else "CAD mode is on.")
    rows = ctx.sql("SELECT text FROM jobs WHERE status IN ('queued','waking','running') ORDER BY id")
    if not rows:
        out.append("Нищо не се изпълнява." if bg else "Nothing is running.")
    else:
        what = rows[0]["text"].split("\n")[0][:80].rstrip(" .")
        out.append(f"Работя по това: {what}." if bg else f"I am working on this: {what}.")
        if len(rows) > 1:
            out.append(f"Още {len(rows) - 1} чакат." if bg else f"{len(rows) - 1} more waiting.")
    return " ".join(out)


def instant(text, ctx, source):
    if len(text) > 90:
        return None
    bg = voice.language(text) == "bg"
    t = re.sub(r"(?i)^(?:(?:hey |ok )?(?:embron|емброн)|please|моля(?: те)?)[, ]+", "", text.strip())
    t = re.sub(r"(?i)[\s,]*(?:please|моля|embron|емброн)?[\s.!?]*$", "", t)
    now, lang = dt.datetime.now(), "bg" if bg else "en"
    if TIME.fullmatch(t):
        return f"Часът е {now:%H:%M}." if bg else f"It is {now:%H:%M}."
    if DATE.fullmatch(t):
        day, month = DAYS[lang][now.weekday()], voice.MONTHS[lang][now.month - 1]
        return f"Днес е {day}, {now.day} {month}." if bg else f"It is {day}, {now.day} {month}."
    if HELLO.fullmatch(t):
        who = ctx.conf.get("OWNER_NAME")
        return ("Здравей" if bg else "Hello") + (f", {who}" if who else "") + (". С какво да помогна?" if bg else ". What can I do for you?")
    if THANKS.fullmatch(t):
        return "Моля." if bg else "You are welcome."
    if STATE.fullmatch(t):
        return going_on(ctx, bg)
    t = SPELLED_RE.sub(lambda m: str(SPELLED[m.group(1).lower()]), t)
    m = TIMER.fullmatch(t)
    if m:
        n, unit = next((m.group(i), m.group(i + 1)) for i in (1, 3, 5) if m.group(i))
        hours = unit[0].lower() in "hч"
        ctx.handle_text(f"remind me in {n} {'h' if hours else 'min'} {'Таймерът свърши' if bg else 'The timer is done'}", source)
        if bg:
            return f"Готово, таймер за {n} {('час' if n == '1' else 'часа') if hours else ('минута' if n == '1' else 'минути')}."
        return f"Timer set for {n} {'hour' if hours else 'minute'}{'' if n == '1' else 's'}."
    out = sums(t, bg)
    return f"{out}." if out else None
