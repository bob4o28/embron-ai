"""calc - the shop calculator: bends, spinning blanks, weight and cost. The sums are in formulas.py, never in the model.

A clear question ("weight of a plate 200 x 100 x 2 stainless") is read by the rules below and answered at once, also while the PC sleeps.
A question in freer words goes to the model, which only picks out the sizes. A number that is not in the message is thrown away.
"""
import importlib.util, json, os, re, threading

import voice

_spec = importlib.util.spec_from_file_location("embron_calc_formulas", os.path.join(os.path.dirname(os.path.abspath(__file__)), "formulas.py"))
F = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(F)
LOCK = threading.Lock()


def tables(ctx):
    return {**F.TABLES, **(ctx.get("tables") or {})}


# ------------------------------------------------------------------ the app's screen
def page(ctx):
    return {**tables(ctx), "shapes": F.SHAPES, "methods": F.METHODS}


def api(method, path, body, ctx):
    if path == "tables":
        if method == "POST":
            with LOCK:
                ctx.set("tables", F.clean_tables(body))
        return page(ctx)
    if method != "POST":
        return None
    if path == "work":
        return F.CALCS[pick(body)](inputs(body), tables(ctx))
    if path == "row":                                       # a test bend goes into the bend table
        p = inputs(body)
        out = F.test_bend(p)
        with LOCK:
            t = tables(ctx)
            row = {"material": p.get("material") or "", "thickness": p["thickness"], "v": p.get("v"), "radius": p["radius"], "angle": p.get("angle") or 90, "deduction": out["deduction"]}
            ctx.set("tables", F.clean_tables({**t, "bends": t["bends"] + [row]}))
        return page(ctx)
    if path == "keep":
        what, p = pick(body), inputs(body)
        out = F.CALCS[what](p, tables(ctx))                 # says now what is wrong, not in a failed job
        return {"job": ctx.add_job(str(p.get("name") or "").strip()[:100] or out["title"], "web", {"what": what, "inputs": p})}
    return None


def pick(body):
    if body.get("what") not in F.CALCS:
        raise ValueError("Pick what to calculate")
    return body["what"]


def inputs(body):
    p = body.get("inputs")
    if not isinstance(p, dict) or len(json.dumps(p)) > 20000 or any(not isinstance(o, dict) for o in p.get("ops") or []) or \
            any(not isinstance(p.get(k) or [], list) for k in ("legs", "angles", "turns", "ops")):
        raise ValueError("Those inputs can't be read")
    return p


def report(what, out):
    """A kept calculation as text for its page."""
    text, points = [f"{out['main'][0]}: **{out['main'][1]}**"], out["warn"] + out["notes"]
    if what == "cost":
        text = [f"**{r['qty']} {'piece' if r['qty'] == 1 else 'pieces'}: {F.money(r['Price each'], out['currency'])} each**, {F.money(r['Total'], out['currency'])} for the order. Each costs {r['Cost each']:.2f}: "
                + ", ".join(f"{k.lower()} {r[k]:.2f}" for k in ("Material", "Work", "Set-up", "Other", "Overhead") if r[k]) + f". Markup {F.fig(out['markup'])}%." for r in out["rows"]]
        points = [f"{o['name']}: {o['run']:.2f} per part, {o['setup']:.2f} to set up" for o in out["ops"]] + points
    return "\n\n".join(text) + "\n\n" + "\n".join(f"- {x}" for x in points)


# ------------------------------------------------------------------ reading a question
N = r"(\d+(?:[.,]\d+)?)"
MM = r"(?: ?(?:mm|millimet(?:er|re)s?|мм|милиметр[аи]?))?"
X = r" ?(?:x|×|х|\*|by|на|по) ?"
AND = r" ?(?:,|x|×|х|\*|/|by|and|и|на|по|\+)+ ?(?:and |и )?"
MADE_OF = [(r"(?:stainless(?: steel)?|inox|неръждаем\w*(?: стомана)?|инокс) ?(?:1\.)?(?:4404|4401|316l?)|\b(?:1\.4404|1\.4401|316l?)\b", "1.4404"),
           (r"(?:stainless(?: steel)?|inox|неръждаем\w*(?: стомана)?|инокс) ?(?:1\.)?(?:4016|430)|\b1\.4016\b", "1.4016"),
           (r"(?:stainless(?: steel)?|inox|неръждаем\w*(?: стомана| ламарина)?|инокс)(?: ?(?:1\.)?(?:4301|304))?|\b1\.4301\b|\b304\b", "1.4301"),
           (r"\bs ?355\b(?: steel)?|стомана s ?355", "S355"), (r"\bdc ?01\b(?: steel)?|стомана dc ?01", "DC01"), (r"\bs ?235\b(?: steel)?|(?:mild |carbon |black )?\bsteel\b(?: s ?235)?|(?:черна )?стоман\w*(?: s ?235)?", "S235"),
           (r"(?:alumini?um|алуминий|алуминиев\w*) ?(?:aw-?)?1050", "1050"), (r"(?:alumini?um|алуминий|алуминиев\w*) ?(?:aw-?)?5083", "5083"),
           (r"(?:alumini?um|алуминий|алуминиев\w*) ?(?:aw-?)?6082", "6082"), (r"(?:alumini?um|алуминий|алуминиев\w*)(?: ?(?:aw-?)?5754)?", "5754"),
           (r"\bbrass\b|месинг\w*", "Brass"), (r"\bcopper\b|\bмед(?:ен|на|но|ни)?\b", "Copper"), (r"\btitanium\b|титан\w*", "Titanium"), (r"\bzinc\b|цинк\w*", "Zinc")]
WANTS = (("spin", r"\b(?:spinning blank|blank(?: diameter| size)?|disc to cut)\b|заготовк\w*"),
         ("weight", r"\b(?:weighs?|weight|heavy|mass)\b|\b(?:тегло\w*|тежи|тежат)\b|\bколко (?:кила|килограма)\b"),
         ("force", r"\b(?:press force|bending force|tonnage)\b|\bсила\w* (?:на|за) огъване\b"),
         ("bend", r"\b(?:flat (?:length|blank|pattern|size)|developed length|unfolded length|bend deduction|k-?factor)\b|\b(?:развивка\w*|разгъвка\w*|разгъната дължина)\b"))
FILLER = set("""a an the of for is what what's whats how much does do it this that my me in to with and one out from made steel sheet metal part parts piece mm kg calculate calc work i need please bracket profile
 bends bend at each on if have has will be are there needed required tell give inside inner outside outer spun spinning press
 какво какъв каква какви колко е са за на от с със в и ми по дай кажи сметни изчисли пресметни лист листова ламарина ламаринен детайл детайла мм кг едно един една трябва нужна нужно нужен
 long strip must should want so ли ще ако лентата трябва дълга широка скоба профил огъната огънат при моля материал дебелина дължина дължината диаметър диаметърът диаметъра кръгла огъвания огъване пресоване""".split())


SPOKEN = {}                                                 # "one hundred and twenty": 120, filled in at the first use
HALF = r"(?:half|половина|половинка)"
OLDER = (("надесет", "найсет"), ("двадесет", "двайсет"), ("тридесет", "трийсет"), ("четиридесет", "четирийсет"), ("шестдесет", "шейсет"))


def spoken_numbers():
    if not SPOKEN:
        with LOCK:
            words = {}
            for n in range(10000):
                en = voice.en_int(n).replace("-", " ")
                forms = [en, en.replace(" and ", " ")] + [voice.bg_int(n, g) for g in "nmf"]
                if n % 1000 // 100 and 1000 < n < 2000:
                    forms += [f"{voice.en_int(n // 100)} hundred" + (f"{a}{voice.en_int(n % 100).replace('-', ' ')}" if n % 100 else "") for a in (" ", " and ")]
                words.update({f: n for f in forms + ["a" + f[3:] for f in forms if f.startswith(("one hundred", "one thousand"))]})
            SPOKEN.update(words)
    return SPOKEN


def digits(text):
    """Numbers written as words become digits, as speech often comes: "two point five mm" -> "2.5 mm", "сто и двайсет" -> "120"."""
    known, parts, out, i = spoken_numbers(), re.findall(r"[^\W\d_]+|[^\w\s]|\s+|[\w]+", text), [], 0
    while i < len(parts):
        words, best, j = [], None, i
        while j < len(parts) and len(words) < 10 and (parts[j].isalpha() or words and (parts[j].isspace() or parts[j] == "-" and parts[j - 1].isalpha())):
            if parts[j].isalpha():
                w = parts[j].lower()
                for a, b in OLDER:
                    w = w.replace(a, b)
                words.append(w)
                if " ".join(words) in known:
                    best = known[" ".join(words)], j + 1, len(words)
            j += 1
        # "one side" and "една скоба" are not sizes; "one mm" and "one point five" are
        if best and (best[0] != 1 or best[2] > 1 or re.match(rf"\s*(?:mm\b|millimet|мм\b|милимет|point\b|цяло\b|by\b|x\b|°|degree|градус|(?:and a|и) {HALF})", "".join(parts[best[1]:]), re.I)):
            out.append(str(best[0]))
            i = best[1]
        else:
            out.append(parts[i])
            i += 1
    t = "".join(out)
    t = re.sub(r"\b(\d+) point ((?:\d\b ?)+)", lambda m: f"{m.group(1)}.{m.group(2).replace(' ', '')}" + (" " if m.group(2).endswith(" ") else ""), t, flags=re.I)
    t = re.sub(r"\b(\d+) (?:point|цяло и|цяло) (\d+)\b", r"\1.\2", t, flags=re.I)
    t = re.sub(rf"\b(\d+) (?:and a|и) {HALF}\b", r"\1.5", t, flags=re.I)
    return re.sub(r"\b(?:half an? (?=mm\b|millimet)|половин (?=мм\b|милимет))", "0.5 ", t, flags=re.I)


class Reader:
    """Takes the parts it knows out of a message. What is left over decides if it was understood."""

    def __init__(self, text):
        self.t = " " + text + " "

    def take(self, pattern, mark=" "):
        m = re.search(pattern, self.t, re.I)
        if m:
            self.t = re.sub(r" {2,}", " ", self.t[:m.start()] + f" {mark} " + self.t[m.end():])
        return m

    def value(self, *patterns):
        for p in patterns:
            m = self.take(p)
            if m:
                return float(next(g for g in m.groups() if g).replace(",", "."))
        return None

    def rest(self):
        return [w for w in re.findall(r"[^\s,.;:!?()§]+", self.t.lower()) if w not in FILLER]


def own_materials(r, tab):
    """The owner's materials by their full name first, then the usual words for the ones that come with the kit."""
    for m in sorted(tab["materials"], key=lambda m: -len(m["name"])):
        if r.take(rf"(?<!\w){re.escape(m['name'])}(?!\w)", "§"):
            return m["name"]
    for words, key in MADE_OF:
        if re.search(words, r.t, re.I):
            m = next((m for m in tab["materials"] if key.lower() in m["name"].lower()), None)
            if m:
                r.take(words, "§")
                return m["name"]
            return None                                    # the owner took it out of the table: leave the word, so nothing is guessed
    return None


def read(text, tab):
    """A plain question -> (what, inputs), or None when any of it is not understood."""
    t = re.sub(r"(?i)^\s*(?:(?:hey |ok )?(?:embron|емброн)[, ]+)?(?:calc|calculate|сметни|изчисли|пресметни)?[: ]*", "", text.strip())
    if len(t) > 220 or len(re.findall(r"\d", t)) < 2 or re.search(r"\d ?(?:cm|m|inch\w*|in|см|м|инч\w*|ft|\")(?!\w)", t, re.I):
        return None
    r = Reader(re.sub(r"(?<=\d),(?=\s)", " , ", t))
    want = next((w for w, p in WANTS if r.take(p)), None)
    if not want:
        return None
    p = {"material": own_materials(r, tab)}
    if want in ("bend", "force"):
        return read_bend(r, p, want)
    if want == "spin" or re.search(r"\b(?:cup|cone|dome|hemisphere)\b|\b(?:чаша|чашка|конус\w*|купол|полусфера)\b", r.t, re.I):
        return read_spin(r, p) if want == "spin" else None
    return read_weight(r, p)


THICK = (rf"\b{N}{MM} (?:thick|sheet(?: metal)?|дебел\w*|ламарин\w*)(?!\w)", rf"\b(?:thickness|дебелин\w*|sheet|ламарин\w*)(?: of| от|:)? ?{N}{MM}(?![\d.,]*\d)(?! ?[x×х*])", rf"(?<![\w.,x×х]){N}{MM} §", rf"§(?: sheet| ламарин\w*)?,? {N}{MM}(?![\d.,]*\d)(?! ?[x×х*])")
RADIUS = (rf"\b(?:(?:inner |inside |bend |corner )*radius|(?:вътрешен |вътрешния )?радиус\w*)(?: of| от|:)? ?{N}{MM}", rf"\br ?=? ?{N}{MM}", rf"\b{N}{MM} (?:(?:inner |inside |bend |corner )*radius|(?:вътрешен )?радиус)")


def read_bend(r, p, want):
    p["v"] = r.value(rf"\bv ?=? ?{N}{MM}", rf"\b(?:die(?: opening)?|матрица|канал)(?: of| от)? ?{N}{MM}")
    p["radius"] = r.value(*RADIUS)
    p["width"] = r.value(rf"\b{N}{MM} (?:wide|широк\w*|широчина|ширина)\b", rf"\b(?:width|широчина|ширина)(?: of| от)? ?{N}{MM}")
    m = r.take(rf"\b{N} ?(?:°|degrees?\b|deg\b|градус\w*)")
    p["angles"] = [m.group(1)] if m else []
    m = r.take(rf"\b(?:(?:l|u|z|г|п)(?:[- ](?:bracket|profile|shape|профил|скоба))?|legs?|sides|рамен\w*|страни|крил\w*)(?: of| от)?:? ?((?:\d+(?:[.,]\d+)?{MM}(?:{AND}(?=\d))?){{2,6}})")
    two = None if m else r.take(rf"\b(?:the )?(?:one|first|едната|първата) (?:side|leg|страна|рамо)?(?: is| of| е| от)? ?({N}{MM}) ?,? ?(?:and |и |а )?(?:the )?(?:other|second|другата|другото|втората)(?: side| leg| one| страна| рамо)?(?: is| of| е| от)? ?({N}{MM})")
    p["thickness"] = r.value(*THICK)
    if two:
        p["legs"] = [two.group(2), two.group(4)]
    elif not m:
        m = r.take(rf"(?<![\d.,])(\d+(?:[.,]\d+)?{MM}(?:{X}\d+(?:[.,]\d+)?{MM}){{1,5}})")
    if not two:
        p["legs"] = re.findall(r"\d+(?:[.,]\d+)?", m.group(1)) if m else []
    if p["thickness"] is None:
        p["thickness"] = r.value(rf"\b{N} ?(?:mm|мм)\b")
    p["angles"] *= max(0, len(p["legs"]) - 1)
    r.take(r"\b[luzгп]\b")
    return (want, p) if not r.rest() and len(p["legs"]) >= 2 else None


def read_spin(r, p):
    m = r.take(r"\b(cup|cylinder|can|чаша|чашка|цилиндър|cone|конус\w*|dome|bowl|hemisphere|купол|полусфера)\b")
    if not m:
        return None
    w = m.group(1).lower()
    p["shape"] = "cone" if w.startswith(("cone", "конус")) else "dome" if w in ("dome", "bowl", "hemisphere", "купол", "полусфера") else "cup"
    p["radius"] = r.value(*RADIUS)
    p["flange"] = r.value(rf"\b(?:flange|фланец)(?: diameter| диаметър)?(?: of| от)? ?ø? ?{N}{MM}")
    p["bottom"] = r.value(rf"\b(?:bottom|дъно\w*)(?: diameter| диаметър)?(?: of| от)? ?ø? ?{N}{MM}", rf"\bø? ?{N}{MM} (?:at the bottom|bottom|дъно|долу)\b") if p["shape"] == "cone" else None
    p["depth"] = r.value(rf"\b(?:depth|deep|height|high|дълбочина|височина)(?: of| от)? ?{N}{MM}", rf"\b{N}{MM} (?:deep|high|tall|дълбок\w*|висок\w*|дълбочина|височина)\b")
    p["thickness"] = r.value(*THICK)
    p["rim"] = r.value(rf"(?:\b(?:diameter|dia|диаметър\w*)|ø|⌀|\bф)(?: of| от)? ?{N}{MM}", rf"\b{N}{MM} (?:in )?(?:diameter|dia|wide|диаметър)\b")
    if p["rim"] is None or p["depth"] is None and p["shape"] != "dome":
        m = r.take(rf"(?<![\d.,]){N}{MM}{X}{N}{MM}(?![\d.,]*\d)(?!{X})")
        if m and p["rim"] is None and p["depth"] is None:
            p["rim"], p["depth"] = m.group(1), m.group(2)
        elif m:
            return None
    if p["thickness"] is None:
        p["thickness"] = r.value(rf"\b{N} ?(?:mm|мм)\b")
    return ("spin", p) if not r.rest() and p["rim"] else None


BARS = (("disc", r"\b(?:dis[ck]|circle|диск\w*|кръг\w*|шайба)\b", "dt"), ("tube", r"\b(?:(?:round )?(?:tube|pipe)|тръба\w*)\b", "dtl"), ("square", r"\b(?:square bar|квадратен прът|квадрат)\b", "al"),
        ("hex", r"\b(?:hex(?:agon)?(?: bar)?|шестостен\w*(?: прът)?)\b", "al"), ("round", r"\b(?:round bar|bar|rod|shaft|(?:кръгъл )?прът|вал|ос)\b", "dl"),
        ("plate", r"\b(?:plate|sheet|blank|плоча|лист|планка|ламарина)\b", "abt"))


def read_weight(r, p):
    p["count"] = r.value(r"\b(\d+) ?(?:pieces|pcs|parts|of them|броя|бройки|бр)\b")
    m = r.take(rf"ø?(?<![\d.,])(\d+(?:[.,]\d+)?{MM}(?:{X}ø?\d+(?:[.,]\d+)?{MM}){{1,2}})(?! ?[x×х*])")
    sizes = re.findall(r"\d+(?:[.,]\d+)?", m.group(1)) if m else []
    kind = next(((s, k) for s, w, k in BARS if r.take(w)), None)
    r.take(r"\b(?:diameter|dia|диаметър\w*)\b|ø|⌀")
    if not kind and len(sizes) == 3:
        kind = ("plate", "abt")
    if not kind:
        return None
    p["shape"], keys = kind
    if len(sizes) == len(keys) - 1 and keys[-1] in "tl":
        x = r.value(rf"\b{N}{MM} (?:long|дъл\w*)\b", rf"\b(?:length|дължина)(?: of| от)? ?{N}{MM}") if keys[-1] == "l" else r.value(*THICK)
        sizes += [x] if x else []
    if len(sizes) != len(keys) or r.rest():
        return None
    return "weight", {**p, **dict(zip(keys, sizes))}


# ------------------------------------------------------------------ answers in two languages
METAL_BG = (("Stainless", "неръждаема стомана"), ("Steel", "стомана"), ("Aluminium", "алуминий"), ("Brass", "месинг"), ("Copper", "мед"), ("Titanium grade", "титан клас"), ("Zinc", "цинк"))
WHY = {"the same as the sheet thickness": "колкото дебелината на ламарината", "from your bend table": "от твоята таблица"}


def say(what, out, bg, tab):
    f = (lambda x, n=2: F.fig(x, n).replace(".", ",")) if bg else F.fig
    text, extra = [], []
    if what in ("bend", "force"):
        legs, ang = (" × ".join(map(f, out["legs"])), ", ".join(f"{f(a)}°" for a in dict.fromkeys(out["angles"])))
        n = len(out["angles"])
        if what == "force":
            per = 1.42 * F.material(tab, out["material"])["rm"] * out["thickness"] ** 2 / out["die"]
            force, L = (out["force"], out["width"]) if out["width"] else (per, 1000)
            text.append(f"Силата на огъване е около {f(force, 0)} kN за {f(L)} мм дължина." if bg else f"The press force is about {f(force, 0)} kN over {f(L)} mm.")
            text.append((f"Сметнато за {f(out['thickness'])} мм {out['material']} на матрица V {f(out['die'])}, свободно огъване на 90°.") if bg else
                        f"That is for {f(out['thickness'])} mm {out['material']} on a V {f(out['die'])} die, air bending to 90°.")
            return "\n\n".join(text)
        text.append(f"Дължината на развивката е {f(out['flat'])} мм." if bg else f"The flat length is {f(out['flat'])} mm.")
        method = {"your bend table": "твоята таблица за огъване", "a fixed K-factor": "твърд K-фактор"}.get(out["method"], out["method"]) if bg else out["method"]
        text.append(f"Сметнато за рамена {legs} мм отвън, {n} {'огъване' if n == 1 else 'огъвания'} на {ang}, {f(out['thickness'])} мм {out['material']}, вътрешен радиус {f(out['radius'])} мм, по {method}." if bg else
                    f"That is for legs of {legs} mm measured outside, {n} bend{'' if n == 1 else 's'} of {ang}, {f(out['thickness'])} mm {out['material']}, inner radius {f(out['radius'])} mm, with {method}.")
        extra.append(("Линии на огъване от ръба: " if bg else "Bend lines from the edge: ") + ("; " if bg else ", ").join(map(f, out["lines"])) + (" мм" if bg else " mm"))
        if out.get("kg"):
            extra.append(("Тегло: " if bg else "Weight: ") + f(out["kg"], 3) + (" кг" if bg else " kg"))
        if out.get("other"):
            extra.append(f"С {'K 0,44' if 'K 0.44' in out['other'][0] else out['other'][0]} е {f(out['other'][1])} мм. Пробно огъване показва кое важи за твоята преса" if bg else
                         f"With {out['other'][0].replace(', as CAD parts uses', '')} it is {f(out['other'][1])} mm. A test bend shows which one fits your press")
    elif what == "spin":
        text.append(f"Заготовката е диск с диаметър {f(out['cut'], 1)} мм." if bg else f"The blank is a disc of {f(out['cut'], 1)} mm diameter.")
        shape = {"cup": "чаша", "cone": "конус", "dome": "купол"}.get(out["shape"], "детайл") if bg else out["shape"]
        base = (f", дъно {f(out['bottom'])}" if bg else f", bottom {f(out['bottom'])}") if out["shape"] == "cone" and out["bottom"] else ""
        text.append(f"Сметнато за {shape} с вътрешен диаметър {f(out['rim'])}{base} и дълбочина {f(out['depth'])} мм, {f(out['thickness'])} мм {out['material']}, без изтъняване и без добавка за обрязване." if bg else
                    f"That is for a {shape} of {f(out['rim'])} mm inside diameter{base} and {f(out['depth'])} mm depth, {f(out['thickness'])} mm {out['material']}, with no thinning and nothing added for trimming.")
        extra.append(("Тегло на заготовката: " if bg else "Blank weight: ") + f(out["blank_kg"], 3) + (" кг" if bg else " kg"))
    else:
        many = out["count"] != 1
        total, places = out["total"], 3 if out["total"] < 10 else 2
        text.append(f"{'Общото тегло' if many else 'Теглото'} е {f(total, places)} кг." if bg else f"{'Together they weigh' if many else 'It weighs'} {f(total, places)} kg.")
        words = out["words"]
        for a, b in (("Plate", "плоча"), ("Disc", "диск"), ("Round bar", "кръгъл прът"), ("Tube", "тръба"), ("Square bar", "квадратен прът"), ("Hexagon bar", "шестостен"), ("length", "дължина")) if bg else ():
            words = words.replace(a, b)
        words = re.sub(r"(\d)\.(\d)", r"\1,\2", words) if bg else words[0].lower() + words[1:]
        text.append(f"Сметнато за {f(out['count']) + ' бр. ' if many else ''}{words} мм, {out['material']} ({f(out['density'])} кг/дм³)." if bg else
                    f"Counted as {f(out['count']) + ' pieces of ' if many else ''}{words} mm, {out['material']} ({f(out['density'])} kg/dm³).")
        price = F.material(tab, out["material"]).get("price")
        if price:
            extra.append(("Материал по твоята цена: " if bg else "Material at your price: ") + f"{f(total * price)} {tab['currency']}")
    if out["no_material"]:
        extra.append(f"Материал не е даден, взех {out['material']}" if bg else f"No material was given, so I took {out['material']}")
    for key, value, why in out["assumed"]:
        w = why if not bg else WHY.get(why, why.replace("of the die opening", "от отвора на матрицата"))
        extra.append(f"Радиус не е даден, взех {f(value)} мм, {w}" if bg else f"No radius was given, so I took {f(value)} mm, {w}")
    out_text = "\n\n".join(text) + ("\n\n" + "\n".join(f"- {e}." for e in extra) if extra else "")
    for en, word in METAL_BG if bg else ():
        out_text = out_text.replace(en, word)
    return out_text


MISSING_BG = {"Sheet thickness is missing": "Каква е дебелината на ламарината?", "Depth is missing": "Каква е дълбочината?"}
MISSING_EN = {"Sheet thickness is missing": "How thick is the sheet?", "Depth is missing": "How deep is it?"}


def answer(what, p, bg, tab):
    try:
        out = F.CALCS["bend" if what == "force" else what](p, tab)
        return say(what, {**out, "no_material": not p.get("material")}, bg, tab)
    except ValueError as e:
        ask = (MISSING_BG if bg else MISSING_EN).get(str(e))
        if ask:
            return ask + (" Напиши всичко в едно съобщение." if bg else " Please send it all in one message.")
        return (f"Не мога да го сметна. {e}." if bg else f"I can't work that out. {e}.")


def instant(text, ctx, source):
    if len(text) > 300 or not any(re.search(p, text, re.I) for _, p in WANTS):
        return None
    tab = tables(ctx)
    got = read(digits(text), tab)
    return answer(*got, voice.language(text) == "bg", tab) if got else None


# ------------------------------------------------------------------ questions in freer words, and kept calculations
SCHEMA = {"type": "object", "required": ["what"], "properties": {
    "what": {"type": "string", "enum": ["bend", "force", "spin", "weight", "none"]},
    "shape": {"type": "string", "enum": ["plate", "disc", "round", "tube", "square", "hex", "box", "angle", "cup", "cone", "dome", ""]},
    "material": {"type": "string"}, "legs": {"type": "array", "items": {"type": "number"}}, "angles": {"type": "array", "items": {"type": "number"}},
    **{k: {"type": ["number", "null"]} for k in ("thickness", "radius", "width", "die_opening", "diameter", "depth", "bottom_diameter", "flange_diameter", "side_a", "side_b", "wall", "length", "hole_diameter", "pieces")}}}
SYSTEM = """You read sizes out of a message for a workshop calculator. You do not calculate anything. Fill in only what the message says, in millimetres. Use null for what it does not say.
what: bend = flat length of a bent sheet part; force = press force for a bend; spin = blank for a spun part (cup, cone or dome); weight = weight of a plate, disc, bar or tube; none = anything else.
legs: outside leg lengths of a bent part in order. angles: how far each bend turns, 90 for a right angle.
side_a, side_b: length and width of a plate or the sides of a section. diameter: outside diameter of a disc, bar or tube, or the rim of a spun part.
material: one of these names or empty: """


def numbers(text):
    """Every number the message holds, also written as a word, in mm as well when it may be cm, m or inches."""
    out = [float(x.replace(",", ".")) for x in re.findall(r"\d+(?:[.,]\d+)?", digits(text))]
    units = [1.0] + [k for p, k in ((r"\d ?(?:cm|см)|centimet|сантимет", 10.0), (r"\d ?(?:m|м)\b|\bmet(?:er|re)|\bметр", 1000.0), (r"inch|\d ?(?:in\b|\")|инч", 25.4)) if re.search(p, text, re.I)]
    # a radius given for a round thing is a diameter too
    return {round(x * k * d, 4) for x in out for k in units for d in ((1, 2) if re.search(r"radius|радиус", text, re.I) else (1,))}


def from_model(got, text, tab):
    """What the model read -> (what, inputs). A size that is not in the message is left out, never used."""
    said = numbers(text)

    def real(v, fine=()):
        return v if v and (round(float(v), 4) in said or v in fine) else None
    g = {k: real(got.get(k)) for k, s in SCHEMA["properties"].items() if s["type"] == ["number", "null"]}
    what, mats = got["what"], [m["name"] for m in tab["materials"]]
    p = {"material": next((m for m in mats if m.lower() == str(got.get("material") or "").strip().lower()), None) or own_materials(Reader(text), tab)}
    shape = got.get("shape") or ""
    if g["thickness"] is None and what in ("bend", "force", "spin"):        # the model sometimes passes over it, and the rules know "2 mm steel"
        r = Reader(digits(text))
        own_materials(r, tab)
        g["thickness"] = r.value(*THICK)
    if what == "weight" and shape in ("cup", "cone", "dome"):
        what = "spin"                                       # its answer has the weight too
    if what in ("bend", "force"):
        legs = [real(x) for x in got.get("legs") or [x for x in (got.get("side_a"), got.get("side_b")) if x]]
        angles = [real(x, (90,)) for x in got.get("angles") or []][:max(0, len(legs) - 1)]
        if None in legs or None in angles:
            legs = []
        p.update(legs=legs, angles=angles, thickness=g["thickness"], radius=g["radius"], width=g["width"], v=g["die_opening"])
    elif what == "spin":
        p.update(shape=shape if shape in ("cup", "cone", "dome") else "cup", rim=g["diameter"], depth=g["depth"], bottom=g["bottom_diameter"], flange=g["flange_diameter"], thickness=g["thickness"], radius=g["radius"])
    elif what == "weight":
        p.update(shape=shape if shape in F.SHAPES else "plate", a=g["side_a"], b=g["side_b"], d=g["diameter"], l=g["length"], t=g["wall"] or g["thickness"], bore=g["hole_diameter"], count=g["pieces"])
        if p["shape"] == "plate" and not p["a"]:
            p["a"], p["b"] = p["l"], p["b"] or g["width"]
    return what, p


def run(job, ctx):
    p, tab, jid = ctx.params(job), tables(ctx), job["id"]
    if p.get("what") in F.CALCS:                            # kept from the app's screen
        out = F.CALCS[p["what"]](p["inputs"], tab)
        return ctx.update_job(jid, status="done", result=report(p["what"], out), facts=[out["main"]] + out["facts"])
    bg = voice.language(job["text"]) == "bg"
    asked = digits(job["text"])
    got = read(asked, tab)
    if got:
        return ctx.update_job(jid, status="done", result=answer(*got, bg, tab))
    ctx.ensure_desktop(jid)
    ctx.update_job(jid, status="running", result="Reading the sizes")
    what, q = from_model(ctx.llm([{"role": "system", "content": SYSTEM + ", ".join(m["name"] for m in tab["materials"])}, {"role": "user", "content": asked}],
                                       max_tokens=400, temperature=0.0, schema=SCHEMA, model=ctx.chat_prefs(job.get("chat"))[0]), job["text"], tab)
    if what == "none":
        text = "Това не мога да го сметна с формула. Мога развивка на огънат детайл, заготовка за ротационно изтегляне, тегло и сила на огъване." if bg else \
            "I have no formula for that. I can work out the flat length of a bend, the blank for a spun part, a weight and a press force. Cost is under Tools, Shop calculator."
    else:
        text = answer(what, q, bg, tab)
    ctx.update_job(jid, status="done", result=text)
