#!/usr/bin/env python3
"""voice - Embron's voice and ears, on your own machines. No sound ever leaves your network.

The same file works on the laptop and, when desktop/voice_setup.py was run there, on the PC (faster, while it is awake).
Three parts:
  spoken(text)   turns written text into sentences that can be read aloud ("86.5 mm" -> "eighty-six point five
                 millimetres"), in English and Bulgarian. Plain Python, used by embron.py.
  the engine     this file started as a program, with the Python and the models that the voice setup installed.
                 It opens no port and no file: requests and sound go through its input and output.
  VoiceBox       starts that program when somebody wants to hear or say something, and stops it when it has been quiet
                 for a while. Used by embron.py on the laptop and by server.py on the PC.

    python3 voice.py --say "Hello" out.wav     try the voice on the laptop
"""
import array, datetime, io, json, os, re, struct, subprocess, sys, threading, time, wave

HERE = os.path.dirname(os.path.abspath(__file__))
WINDOWS = os.name == "nt"
HOME = os.environ.get("EMBRON_VOICE") or (os.path.join(os.path.dirname(HERE), "voice") if WINDOWS else "/opt/embron-voice")
PYTHON = os.path.join(HOME, "venv", *(("Scripts", "python.exe") if WINDOWS else ("bin", "python")))
CYR = re.compile(r"[\u0400-\u04ff]")

# ------------------------------------------------------------------ numbers in words
EN1 = ("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen "
       "eighteen nineteen").split()
EN10 = "_ _ twenty thirty forty fifty sixty seventy eighty ninety".split()
BG1 = ("нула едно две три четири пет шест седем осем девет десет единайсет дванайсет тринайсет четиринайсет петнайсет "
       "шестнайсет седемнайсет осемнайсет деветнайсет").split()
BG10 = "_ _ двайсет трийсет четирийсет петдесет шейсет седемдесет осемдесет деветдесет".split()
BG100 = "_ сто двеста триста четиристотин петстотин шестстотин седемстотин осемстотин деветстотин".split()


def en_int(n):
    if n < 20:
        return EN1[n]
    if n < 100:
        return EN10[n // 10] + (f"-{EN1[n % 10]}" if n % 10 else "")
    for size, name in ((10 ** 9, "billion"), (10 ** 6, "million"), (1000, "thousand"), (100, "hundred")):
        if n >= size:
            rest = n % size
            return f"{en_int(n // size)} {name}" + ((" and " if rest < 100 else " ") + en_int(rest) if rest else "")


def bg_int(n, gender="n"):
    """gender: m (един, два милиметра), f (една, две задачи), n (едно, две)."""
    parts = []
    for size, one, many, g in ((10 ** 9, "един милиард", "милиарда", "m"), (10 ** 6, "един милион", "милиона", "m"), (1000, "хиляда", "хиляди", "f")):
        if n >= size:
            k, n = divmod(n, size)
            parts.append(one if k == 1 else f"{bg_int(k, g)} {many}")
    if n >= 100:
        parts.append(BG100[n // 100])
        n %= 100
    if n >= 20:
        parts.append(BG10[n // 10])
        n %= 10
    if n or not parts:
        parts.append({"m": {1: "един", 2: "два"}, "f": {1: "една"}}.get(gender, {}).get(n) or BG1[n])
    return " ".join(parts[:-1]) + " и " + parts[-1] if len(parts) > 1 else parts[0]


def number(text, lang, gender="n"):
    """'86.5' in words. Numbers too long to say as one, or with a zero in front, are read digit by digit."""
    whole, _, part = text.partition(".")
    part = part.rstrip("0")
    one, say = (EN1, en_int) if lang == "en" else (BG1, bg_int)
    if len(whole) > 10 or (len(whole) > 1 and whole[0] == "0"):
        first = " ".join(one[int(c)] for c in whole)
    else:
        first = en_int(int(whole)) if lang == "en" else bg_int(int(whole), "n" if part else gender)
    if not part:
        return first
    if lang == "en":
        return f"{first} point " + " ".join(one[int(c)] for c in part)
    return f"{first} цяло и " + (say(int(part)) if len(part) < 3 and part[0] != "0" else " ".join(one[int(c)] for c in part))


# unit -> (English one, many), (Bulgarian one, after a number, gender)
UNITS = {
    "mm": (("millimetre", "millimetres"), ("милиметър", "милиметра", "m")), "cm": (("centimetre", "centimetres"), ("сантиметър", "сантиметра", "m")),
    "m": (("metre", "metres"), ("метър", "метра", "m")), "km": (("kilometre", "kilometres"), ("километър", "километра", "m")),
    "kg": (("kilogram", "kilograms"), ("килограм", "килограма", "m")), "g": (("gram", "grams"), ("грам", "грама", "m")),
    "gb": (("gigabyte", "gigabytes"), ("гигабайт", "гигабайта", "m")), "mb": (("megabyte", "megabytes"), ("мегабайт", "мегабайта", "m")),
    "tb": (("terabyte", "terabytes"), ("терабайт", "терабайта", "m")), "%": (("percent", "percent"), ("процент", "процента", "m")),
    "°c": (("degree", "degrees"), ("градус", "градуса", "m")), "°": (("degree", "degrees"), ("градус", "градуса", "m")),
    "min": (("minute", "minutes"), ("минута", "минути", "f")), "h": (("hour", "hours"), ("час", "часа", "m")), "s": (("second", "seconds"), ("секунда", "секунди", "f")),
    "w": (("watt", "watts"), ("ват", "вата", "m")), "kw": (("kilowatt", "kilowatts"), ("киловат", "киловата", "m")), "v": (("volt", "volts"), ("волт", "волта", "m")),
    "rpm": (("revolution per minute", "revolutions per minute"), ("оборот в минута", "оборота в минута", "m")),
}
UNITS.update({"мм": UNITS["mm"], "см": UNITS["cm"], "м": UNITS["m"], "км": UNITS["km"], "кг": UNITS["kg"], "г": UNITS["g"],
              "мин": UNITS["min"], "ч": UNITS["h"], "сек": UNITS["s"], "°с": UNITS["°c"]})
SQ = {"²": ("square ", "квадратни "), "³": ("cubic ", "кубични ")}
UNIT_RE = "|".join(sorted((re.escape(u) for u in UNITS), key=len, reverse=True))
MONTHS = {"en": "January February March April May June July August September October November December".split(),
          "bg": "януари февруари март април май юни юли август септември октомври ноември декември".split()}
# what a Bulgarian number is counting decides един/една/едно
FEM = re.compile(r"\s+(?:[а-я]+[аи]\s+)?(?:задач|минут|секунд|част|скоб|дупк|бележк|снимк|картин|седмиц|хиляд|тръб|плоч)", re.I)
MASC = re.compile(r"\s+(?:[а-я]+[аи]\s+)?(?:час|ден|дни|дена|отвор|файл|детайл|милиметр|сантиметр|метр|грам|килограм|градус|процент|път|болт|лист|компютр|резултат)", re.I)


def words(s, lang):
    """One sentence, with every number, unit and sign written the way it is said."""
    en = lang == "en"
    s = re.sub(r"(?<=\d),(?=\d{3}(?:\D|$))", "", s) if en else re.sub(r"(?<=\d),(?=\d)", ".", s)
    s = re.sub(r"(?<=\d)\s*[x×]\s*[øØ⌀∅]\s*(?=\d)", " of diameter " if en else " с диаметър ", s)
    s = re.sub(r"(?i)[øØ⌀∅]\s*(?=\d)", "diameter " if en else "диаметър ", s)
    s = re.sub(r"\bR(?=\d)", "radius " if en else "радиус ", s)
    s = re.sub(r"\s*±\s*(?=\d)", " plus or minus " if en else " плюс минус ", s)

    s = re.sub(r"\b(\d{4})\s*г\.(?=\W|$)", r"\1 година", s)
    s = re.sub(r"\d+(?:\.\d+){2,}", lambda m: m.group(0).replace(".", " dot " if en else " точка "), s)      # addresses, versions
    s = re.sub(r"(?<=[A-Za-zА-я])\.(?=\d)", " ", s)

    def date(m):
        try:
            d = datetime.date(*map(int, m.groups()))
        except ValueError:
            return m.group(0)
        return f"{d.day} {MONTHS[lang][d.month - 1]}"
    s = re.sub(r"\b(\d{4})-(\d\d)-(\d\d)\b", date, s)

    def clock(m):
        h, mi = int(m.group(1)), int(m.group(2))
        if en:
            return f"{en_int(h)} " + (en_int(mi) if mi > 9 else f"oh {en_int(mi)}" if mi else "hundred" if h > 12 else "o'clock")
        return bg_int(h, "m") + (f" и {bg_int(mi, 'f') if mi > 9 else 'нула ' + bg_int(mi)}" if mi else " часа")
    s = re.sub(r"\b([01]?\d|2[0-3]):([0-5]\d)\b(?::\d\d)?", clock, s)
    by, to, minus = (" by ", " to ", "minus ") if en else (" на ", " до ", "минус ")
    s = re.sub(r"(?<=\d)((?:\s*(?:mm|cm|мм|см))?)\s*[x×х*]\s*(?=\d)", lambda m: m.group(1) + by, s)
    s = re.sub(r"(?<=\d)x\b", " times" if en else " пъти", s)
    s = re.sub(rf"(?<=\d)\s*[–-]\s*(?=\d+(?:\.\d+)?\s*(?:{UNIT_RE})?(?:\W|$))", to, s)
    s = re.sub(r"(?<![\w.])[-−](?=\d)", minus, s)

    def unit(m):
        n, u, p = m.group(1), UNITS[m.group(2).lower()], m.group(3) or ""
        if en:
            return f"{number(n, lang)} {SQ[p][0] if p else ''}{u[0][0 if n == '1' else 1]}"
        return f"{number(n, lang, u[1][2])} {SQ[p][1] if p else ''}{u[1][0 if n == '1' and not p else 1]}"
    s = re.sub(rf"(?i)(?<![\w.])(\d+(?:\.\d+)?)\s*({UNIT_RE})([²³]?)(?![\w²³])", unit, s)
    s = re.sub(r"(?<=[A-Za-zА-я])(?=\d)", " ", s)

    def plain(m):
        after = s[m.end():]
        return number(m.group(1), lang, "f" if FEM.match(after) else "m" if MASC.match(after) else "n") + (" " if after[:1].isalpha() else "")
    s = re.sub(r"(\d+(?:\.\d+)?)", plain, s)
    for sign, a, b in (("&", " and ", " и "), ("+", " plus ", " плюс "), ("=", " equals ", " е равно на "), ("€", " euro ", " евро "),
                       ("<", " less than ", " по-малко от "), (">", " more than ", " повече от "), ("%", " percent", " процента")):
        s = s.replace(sign, a if en else b)
    return re.sub(r"\s+([,.;:!?])", r"\1", " ".join(s.split()))


def language(s):
    cyr = len(CYR.findall(s))
    return "bg" if cyr and cyr * 2 >= len(re.findall(r"[^\W\d_]", s)) else "en"


def heard(text):
    """What was understood, with times the way people write them ("at 1830", "6.30 p.m." -> 18:30, 6:30 pm)."""
    t = re.sub(r"(?i)\b([ap])\.\s?m\b\.?", r"\1m", text)
    t = re.sub(r"(?i)\b(at|в|във|от)\s+([01]?\d|2[0-3])\.([0-5]\d)\b(?!\s*(?:%|°|[mcм]))", r"\1 \2:\3", t)
    return re.sub(r"(?i)\b(at|в|във|от)\s+([01]\d|2[0-3])([0-5]\d)\b(?!\s*(?:%|°|[mcм]))", r"\1 \2:\3", t).strip()


def spoken(text, limit=6000):
    """[(sentence as written, sentence as said, language)]. Code, tables and addresses are left out."""
    t = str(text)[:limit]
    t = re.sub(r"```.*?(```|$)", " ", t, flags=re.S)
    t = re.sub(r"!?\[([^\]]*)\]\([^)]*\)", r"\1", t)
    t = re.sub(r"https?://\S+", " ", t)
    out = []
    for line in t.split("\n"):
        line = re.sub(r"^\s*(#{1,6}|>|[-*•]|\d+[.)])\s+", "", line).strip()
        if not line or line.startswith("|") or re.fullmatch(r"[-=_*\s]+", line):
            continue
        line = re.sub(r"[*_`#~|]+", " ", line)
        line = re.sub(r"[\U0001F000-\U0001FAFF\u2190-\u21ff\u2600-\u27bf\ufe0f]", " ", line)
        for s in re.split(r"(?<=[.!?…])\s+(?![a-zа-я])", line):
            while s.strip():                                   # very long sentences are cut at a comma, so the first words come soon
                cut = len(s) if len(s) <= 220 else (max(s.rfind(c, 60, 220) for c in ",;:") + 1 or s.rfind(" ", 60, 220) + 1)
                cut = cut if cut > 0 else 220
                piece, s = " ".join(s[:cut].split()), s[cut:]
                if re.search(r"\w", piece):
                    lang = language(piece)
                    said = words(piece, lang)
                    # a piece that goes on keeps its comma, so the voice does not fall as at the end of a sentence
                    out.append((piece, said if said[-1] in ".!?…" else said.rstrip(",;: ") + ("," if piece[-1] in ",;" or piece[-1] == ":" and re.search(r"\w", s) else "."), lang))
    return out


# ------------------------------------------------------------------ the engine
def folder(kind):
    d = os.path.join(HOME, kind)
    return d if os.path.isfile(os.path.join(d, "READY")) else None


def installed():
    ok = os.path.exists(PYTHON)
    return {"speak": bool(ok and folder("speak")), "hear": bool(ok and folder("hear"))}


class Engine:
    def __init__(self):
        import sherpa_onnx
        self.so, self.tts, self.asr = sherpa_onnx, None, None
        self.threads = max(1, min(4, (os.cpu_count() or 2) // 2 + 1))           # for understanding; speaking is not faster with more than two

    def load(self, speak=True, hear=True):
        """Read the models from the disk now, so the first words need not wait for it."""
        if speak and not self.tts and folder("speak"):
            d = folder("speak") + os.sep
            m = self.so.OfflineTtsSupertonicModelConfig(
                duration_predictor=d + "duration_predictor.int8.onnx", text_encoder=d + "text_encoder.int8.onnx",
                vector_estimator=d + "vector_estimator.int8.onnx", vocoder=d + "vocoder.int8.onnx", tts_json=d + "tts.json",
                unicode_indexer=d + "unicode_indexer.bin", voice_style=d + "voice.bin")
            self.tts = self.so.OfflineTts(self.so.OfflineTtsConfig(model=self.so.OfflineTtsModelConfig(supertonic=m, num_threads=min(2, self.threads))))
        if hear and not self.asr and folder("hear"):
            d = folder("hear") + os.sep
            self.asr = self.so.OfflineRecognizer.from_transducer(encoder=d + "encoder.int8.onnx", decoder=d + "decoder.int8.onnx",
                                                                 joiner=d + "joiner.int8.onnx", tokens=d + "tokens.txt",
                                                                 num_threads=self.threads, model_type="nemo_transducer")

    def say(self, text, lang, voice, speed):
        self.load(hear=False)
        g = self.so.GenerationConfig()
        g.sid, g.speed, g.num_steps = voice, speed, 6
        g.extra["lang"] = lang
        a = self.tts.generate(text, g)
        return wav(a.samples, a.sample_rate, 0.08 if text.rstrip()[-1:] == "," else 0.25)

    def hear(self, pcm):
        """16 kHz, 16 bit, mono sound -> text. The model finds out by itself which language it is."""
        self.load(speak=False)
        x = array.array("h")
        x.frombytes(pcm[:len(pcm) // 2 * 2])
        s = self.asr.create_stream()
        s.accept_waveform(16000, [v / 32768 for v in x])
        self.asr.decode_stream(s)
        return s.result.text.strip()


def trim(x, rate, after):
    """Cut the silence before the first and after the last sound: the voice puts about half a second at both ends of everything
    it says. A little stays, so soft sounds are whole, and "after" seconds of quiet follow the last one."""
    step = max(1, rate // 200)                             # looks at pieces of 5 ms
    loud = [i for i in range(0, len(x), step) if max(map(abs, x[i:i + step])) > 100]
    if not loud:
        return x
    return x[max(0, loud[0] - rate // 20):loud[-1] + step + int(rate * after)]


def wav(samples, rate, after=0.2):
    x = trim(array.array("h", (int(max(-1.0, min(1.0, v)) * 32767) for v in samples)), rate, after)
    b = io.BytesIO()
    with wave.open(b, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(x.tobytes())
    return b.getvalue()


def send(f, head, data=b""):
    h = json.dumps(head, ensure_ascii=False).encode()
    f.write(struct.pack(">II", len(h), len(data)) + h + data)
    f.flush()


def receive(f):
    """One message: two lengths, a JSON head, then the sound. None when the other side is gone."""
    raw = f.read(8)
    if len(raw) < 8:
        return None
    n, m = struct.unpack(">II", raw)
    if n > 1 << 20 or m > 64 << 20:
        raise ValueError("bad message")
    head, data = f.read(n), f.read(m)
    return (json.loads(head), data) if len(head) == n and len(data) == m else None


class VoiceBox:
    """The program that speaks and listens (this file, with its own Python). It starts when it is needed and stops after
    a quiet while, because its models take up to 1.2 GB of memory. It has no port: only this process can talk to it."""

    def __init__(self, quiet_min=15):
        self.lock, self.p, self.used, self.quiet = threading.Lock(), None, 0.0, quiet_min * 60

    def start(self):
        env = {"EMBRON_VOICE": HOME}
        if WINDOWS:
            env.update({k: os.environ[k] for k in ("SYSTEMROOT", "TEMP", "TMP", "PATH") if k in os.environ})
            extra = {"creationflags": subprocess.CREATE_NO_WINDOW | subprocess.BELOW_NORMAL_PRIORITY_CLASS}
        else:
            env["PATH"], extra = "/usr/bin:/bin", {}
        return subprocess.Popen([PYTHON, "-I", os.path.join(HERE, "voice.py")], stdin=subprocess.PIPE, stdout=subprocess.PIPE, env=env, **extra)

    def ask(self, head, data=b"", wait=90):
        with self.lock:
            if not self.p or self.p.poll() is not None:
                self.p = self.start()
            p, late = self.p, threading.Timer(wait, self.p.kill)
            late.start()
            try:
                send(p.stdin, head, data)
                got = receive(p.stdout)
            except (OSError, ValueError):
                got = None
            finally:
                late.cancel()
                self.used = time.time()
            if not got:
                p.kill()
                p.wait()
                self.p = None
                raise RuntimeError("the voice program stopped")
        if not got[0].get("ok"):
            raise RuntimeError(f"the voice did not work: {got[0].get('error')}")
        return got

    def ready(self):
        self.ask({"do": "ready"})

    def say(self, text, lang, voice, speed):
        return self.ask({"do": "say", "text": text, "lang": lang, "voice": voice, "speed": speed})[1]

    def hear(self, pcm):
        return self.ask({"do": "hear"}, pcm)[0].get("text") or ""

    def rest(self):
        while True:
            time.sleep(60)
            with self.lock:
                if self.p and time.time() - self.used > self.quiet:
                    self.p.stdin.close()
                    try:
                        self.p.wait(5)
                    except subprocess.TimeoutExpired:
                        self.p.kill()
                        self.p.wait()
                    self.p = None


def main():
    if len(sys.argv) == 4 and sys.argv[1] == "--say":
        e = Engine()
        with open(sys.argv[3], "wb") as f:
            for _, said, lang in spoken(sys.argv[2])[:1]:
                f.write(e.say(said, lang, 6, 1.0))
        return
    out = os.fdopen(os.dup(1), "wb")
    os.dup2(2, 1)                                              # libraries that print must not end up between the messages
    if hasattr(os, "nice"):
        os.nice(5)
    engine = Engine()
    while True:
        msg = receive(sys.stdin.buffer)
        if not msg:
            return
        q, data = msg
        try:
            if q["do"] == "say":
                send(out, {"ok": True}, engine.say(q["text"], q["lang"], q["voice"], q["speed"]))
            elif q["do"] == "hear":
                send(out, {"ok": True, "text": engine.hear(data)})
            elif q["do"] == "ready":
                engine.load()
                send(out, {"ok": True})
            else:
                send(out, {"ok": False, "error": "unknown request"})
        except Exception as e:
            send(out, {"ok": False, "error": f"{type(e).__name__}: {e}"})


if __name__ == "__main__":
    main()
