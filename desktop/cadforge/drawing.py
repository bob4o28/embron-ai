"""drawing.py - read a drawing, a sketch or a photo of one, so that its sizes can be confirmed and built.

  read(picture)   the vision model lists every size that is written on the drawing, then fills in the sizes of that
                  kind of part. The two answers are compared: a size that was not seen written, and a written
                  number that nothing uses, are both pointed out to the person.
  script(spec)    the confirmed sizes -> a CadQuery script, made here and not by a model.
  targets(spec)   what the finished solid is measured against.

Nothing is built from a reading. Embron shows the sizes first, and the person confirms or corrects them.
"""
import base64, io, json, math, os, re, subprocess, time

import cadforge

PICTURES = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tif", ".tiff", ".pdf"}
FORMATS = ["JPEG", "PNG", "WEBP", "BMP", "TIFF"]      # whatever a file calls itself, no other reader touches it
MAX_PICTURES, EDGE = 4, 1600

# kind -> what it is, for the model
KINDS = {
    "disc": "round flat plate, disc, washer or flange ring of one thickness, usually with a centre bore and holes on a pitch circle",
    "turned": "turned part: shaft, pin, bushing, spacer, flanged bushing; round sections of different diameter along one axis",
    "plate": "flat rectangular plate of one thickness, with holes",
    "block": "rectangular solid block, housing or bearing block, with a pocket, a bore or holes",
    "bent": "bent sheet metal or thin profile: L angle, U channel (also when its corners are drawn sharp) or Z profile, one thickness",
    "spun": "spun or deep-drawn round shell with a thin wall: cup, cone, funnel, shade",
    "other": "anything else",
}
# kind -> its sizes: (key, label in the app, what the model is told)
F = lambda key, label, tell: (key, label, tell)
HOLES = [F("hole_count", "Number of holes", "how many small equal holes there are (the 8 in 8 x Ø11)"),
         F("hole_d", "Hole diameter", "diameter of those small holes (the 11 in 8 x Ø11)")]
FIELDS = {
    "disc": [F("diameter", "Outer diameter", "outer diameter"), F("thickness", "Thickness", "thickness, from the side view or the title block"),
             F("bore", "Centre hole diameter", "diameter of the hole in the centre"), *HOLES,
             F("pcd", "Pitch circle diameter", "diameter of the thin circle that the small holes lie on (PCD)"),
             F("chamfer", "Chamfer", "chamfer on the outer edge (the 1 in 1x45°)")],
    "turned": [F("overall_length", "Overall length", "total length of the part along its axis"),
               F("bore", "Hole through the centre", "diameter of the hole along the axis, right through"),
               F("chamfer", "Chamfer on both ends", "chamfer on the ends (the 1 in 1x45°)")],
    "plate": [F("length", "Length", "longer outside size"), F("width", "Width", "shorter outside size"),
              F("thickness", "Thickness", "thickness, from the side view or the title block"),
              F("corner_radius", "Corner radius", "radius of the plate's own outside corners (R)"),
              F("bore", "Centre hole diameter", "diameter of the one big hole in the middle"), *HOLES,
              F("pitch_l", "Hole spacing along the length", "centre-to-centre distance of the small holes along the length"),
              F("pitch_w", "Hole spacing along the width", "centre-to-centre distance of the small holes along the width"),
              F("edge", "Hole centre to edge", "distance from the edge to the centre of a small hole, only if it is written")],
    "block": [F("length", "Length", "longer outside size in the top view"), F("width", "Width", "shorter outside size in the top view"),
              F("height", "Height", "outside height, from the side view or section"),
              F("pocket_l", "Pocket length", "length of the rectangular pocket"), F("pocket_w", "Pocket width", "width of the rectangular pocket"),
              F("pocket_depth", "Pocket depth", "depth of the pocket from the top"),
              F("pocket_radius", "Pocket corner radius", "radius in the pocket's corners"),
              F("bore", "Centre hole diameter", "diameter of the one big hole in the middle, right through"),
              F("seat_d", "Bearing seat diameter", "diameter of a wider step around the centre hole"),
              F("seat_depth", "Bearing seat depth", "depth of that wider step"), *HOLES,
              F("pitch_l", "Hole spacing along the length", "centre-to-centre distance of the small holes along the length"),
              F("pitch_w", "Hole spacing along the width", "centre-to-centre distance of the small holes along the width"),
              F("edge", "Hole centre to edge", "distance from the edge to the centre of a small hole, only if it is written")],
    "bent": [F("leg_1", "Leg 1 (outside)", ""),
             F("leg_2", "Leg 2 (outside)", ""),
             F("leg_3", "Leg 3 (outside)", ""),
             F("width", "Length along the bend", "the size of the part along the bend line, seen in the other view"),
             F("thickness", "Sheet thickness", "sheet thickness (t)"), F("radius", "Inside bend radius", "inside bend radius (R)"), *HOLES,
             F("pitch_leg", "Hole spacing across the leg", "centre-to-centre distance of the holes at a right angle to the bend"),
             F("pitch_width", "Hole spacing along the bend", "centre-to-centre distance of the holes parallel to the bend"),
             F("from_end", "First hole from the leg's free end", "distance from the free end of the leg to the first hole centre, only if it is written")],
    "spun": [F("rim_d", "Diameter at the rim", "diameter at the open rim, without the flange"), F("depth", "Depth", "depth from the bottom to the rim"),
             F("thickness", "Wall thickness", "wall thickness (t)"), F("bottom_d", "Flat bottom diameter", "diameter of the flat bottom"),
             F("radius", "Bottom corner radius", "radius between the bottom and the wall (R)"),
             F("flange_d", "Flange outer diameter", "outer diameter of the flat flange around the rim"),
             F("bottom_hole", "Hole in the bottom", "diameter of the hole in the middle of the bottom"), *HOLES],
    "other": [],
}
NEED = {"disc": ("diameter", "thickness"), "turned": (), "plate": ("length", "width", "thickness"), "block": ("length", "width", "height"),
        "bent": ("leg_1", "leg_2", "width", "thickness"), "spun": ("rim_d", "depth", "thickness"), "other": ()}
SHAPES = ["L", "U", "Z"]

LOOK_PROMPT = """You read technical drawings and hand sketches of mechanical parts. The picture can be a photo taken at an angle.
Go over the whole picture view by view, left to right, and list EVERY size that is written on it, each one once,
exactly as written: Ø150, R10, 4 x Ø9, 1x45°, t=2, M8, 35 H7. Text can be rotated 90 degrees. The words can be Bulgarian
(отв. = holes, дебелина = thickness, фаска = chamfer, радиус = radius, дължина = length, проходен = right through,
П-профил = U channel, винкел = angle, ламарина = sheet metal, втулка = bushing, вал = shaft, фланец = flange, планка = plate).
Never work out or guess a number that is not written. Leave out the title block's drawing number, revision, date and scale.
For each one:
 "text": exactly what is written
 "measures": what it measures, from where its arrows end, in a few English words
 "clear": false if any digit is hard to read
Then:
 "kind": """ + "; ".join(f'"{k}" = {v}' for k, v in KINDS.items()) + """
 "name": short English file name for the part
 "material": the material as written, or null
 "about": one or two English sentences: what the part is and which features it has, without sizes"""

FILL_PROMPT = """This drawing shows a part of this kind: {kind} ({what}).
These sizes were found written on it:
{found}

Fill in the sizes below. Look at the picture to see what each size really measures. Use plain numbers in mm.
Use null for everything that is not written on the drawing: never estimate from the picture and never invent.
{fields}
{more}"""

MORE = {
    "turned": """"sections": the round outside steps from one end to the other, each {"diameter", "length"}. The length of a section is its own
length only, null if it is not written. Follow both arrows of every length: one that runs from end to end of the whole part, past a
step or a flange, is the overall_length, and the section it was read next to then has length null. A flange or a head is a section too. Do not list the hole through the centre as a section.""",
    "bent": """"shape": L, U or Z, the form of the bent cross-section. It is drawn as a thin double line in one of the views.
"section": the outside sizes of that cross-section, leg by leg from one end of the strip to the other.
 An L 60 long and 45 high -> [60, 45]. A U with a 70 wide base and 25 high sides -> [25, 70, 25], also when the 25 is written once.
 A Z with flanges of 20 and 30 and 55 between them -> [20, 55, 30].
"width": the other view shows the part from the front, as a rectangle. Its width is the side of that rectangle that is not in "section".
"hole_leg_size": the size out of "section" of the leg that the holes go through, or null. For a U that is mostly the base.
Holes in one row along the long side of the rectangle: their distance is pitch_width, and pitch_leg is null.""",
    "spun": '"datum": "inner" if the drawing says inside sizes or does not say, "outer" if it says outside sizes.',
}
EXTRA = """"extra": features on the drawing that have no place above (a slot, a thread, a second hole pattern, a rib), in short
English with their sizes, or "" if there are none. Tolerances, material and finish do not belong here."""

NUMN = {"type": ["number", "null"]}


def look_schema():
    return {"type": "object", "properties": {
        "sizes": {"type": "array", "items": {"type": "object", "properties": {
            "text": {"type": "string"}, "measures": {"type": "string"}, "clear": {"type": "boolean"}}, "required": ["text", "measures", "clear"]}},
        "about": {"type": "string"}, "kind": {"type": "string", "enum": list(KINDS)}, "name": {"type": "string"},
        "material": {"type": ["string", "null"]}}, "required": ["sizes", "about", "kind", "name", "material"]}


def fill_schema(kind):
    p = {}
    if kind == "bent":
        p["shape"] = {"type": "string", "enum": SHAPES}
    if kind == "turned":
        p["sections"] = {"type": "array", "items": {"type": "object", "properties": {"diameter": NUMN, "length": NUMN}, "required": ["diameter", "length"]}}
    if kind == "bent":
        p["section"] = {"type": "array", "items": {"type": "number"}}
    p.update({k: NUMN for k, _, _ in FIELDS[kind] if not k.startswith("leg_")})
    if kind == "bent":
        p["hole_leg_size"] = NUMN
    if kind == "spun":
        p["datum"] = {"type": "string", "enum": ["inner", "outer"]}
    p["extra"] = {"type": "string"}
    return {"type": "object", "properties": p, "required": list(p)}


# ------------------------------------------------------------------ the picture
def open_pictures(folder, log=lambda m: None):
    """Every picture in the folder (and every page of a PDF), upright, as PIL images."""
    from PIL import Image, ImageOps
    Image.MAX_IMAGE_PIXELS = 200_000_000
    out = []
    for name in sorted(os.listdir(folder)):
        ext, path = os.path.splitext(name)[1].lower(), os.path.join(folder, name)
        if ext not in PICTURES:
            log(f"{name} is not a picture or a PDF, left out")
            continue
        if ext == ".pdf":
            try:
                import pypdfium2
            except ImportError:
                raise RuntimeError("Reading a PDF needs one more package on the PC. Run install-cadforge.ps1 from the newest kit, or send a picture.") from None
            pdf = pypdfium2.PdfDocument(path)
            for i in range(min(len(pdf), MAX_PICTURES)):
                w, h = pdf[i].get_size()
                out.append(pdf[i].render(scale=min(4, 2 * EDGE / max(w, h))).to_pil().convert("RGB"))
            continue
        im = ImageOps.exif_transpose(Image.open(path, formats=FORMATS))
        if im.mode in ("RGBA", "LA", "P"):                 # a transparent background would turn black
            im = im.convert("RGBA")
            im = Image.alpha_composite(Image.new("RGBA", im.size, "white"), im)
        out.append(im.convert("RGB"))
    return out[:MAX_PICTURES]


def straighten(im):
    """Cut the sheet of paper out of a photo and pull it straight, so the text gets bigger and upright.
    The picture stays as it is when no sheet stands out from its background (a scan, a screenshot, a close-up)."""
    try:
        import numpy as np
        from scipy import ndimage
    except ImportError:
        return im
    from PIL import Image, ImageFilter, ImageOps
    small = im.copy()
    small.thumbnail((500, 500))
    g = np.asarray(ImageOps.grayscale(small).filter(ImageFilter.GaussianBlur(2)), float)
    lo, hi = np.percentile(g, (3, 90))
    if hi - lo < 40:
        return im
    best = None
    for cut in (0.35, 0.45, 0.55, 0.65):                  # shadows move the border between paper and table: try a few
        paper = ndimage.binary_closing(np.pad(g > lo + cut * (hi - lo), 6), iterations=5)[6:-6, 6:-6]
        parts, n = ndimage.label(paper)
        if not n:
            continue
        y, x = np.nonzero(ndimage.binary_fill_holes(parts == 1 + np.argmax(ndimage.sum(paper, parts, range(1, n + 1)))))
        q = [(x[i], y[i]) for i in (np.argmin(x + y), np.argmax(x - y), np.argmax(x + y), np.argmin(x - y))]
        area = abs(sum(float(q[i][0]) * q[(i + 1) % 4][1] - float(q[(i + 1) % 4][0]) * q[i][1] for i in range(4))) / 2
        off = abs(1 - len(x) / max(area, 1))              # 0 = the bright area really is a four-sided sheet
        if 0.25 * g.size < area < 0.97 * g.size and off < 0.06 and (best is None or off < best[0]):
            best = (off, q)
    if not best:
        return im
    k = im.width / small.width
    q = [(a * k, b * k) for a, b in best[1]]
    far = lambda a, b: math.hypot(a[0] - b[0], a[1] - b[1])
    w, h = int(max(far(q[0], q[1]), far(q[3], q[2]))), int(max(far(q[0], q[3]), far(q[1], q[2])))
    rows, right = [], []
    for (x, y), (u, v) in zip([(0, 0), (w, 0), (w, h), (0, h)], q):
        rows += [[x, y, 1, 0, 0, 0, -u * x, -u * y], [0, 0, 0, x, y, 1, -v * x, -v * y]]
        right += [u, v]
    return im.transform((w, h), Image.PERSPECTIVE, np.linalg.solve(np.array(rows, float), np.array(right, float)), Image.BICUBIC)


def flatten(im):
    """Even out shadows and yellow light: every spot is divided by the brightness of the paper around it."""
    from PIL import Image, ImageFilter, ImageOps
    im = im.copy()
    im.thumbnail((EDGE, EDGE), Image.LANCZOS)
    g = ImageOps.grayscale(im)
    small = g.resize((max(1, g.width // 8), max(1, g.height // 8)))
    paper = small.filter(ImageFilter.MaxFilter(5)).filter(ImageFilter.GaussianBlur(8)).resize(g.size)
    try:
        import numpy as np
        out = Image.fromarray(np.clip(255.0 * np.asarray(g, float) / np.maximum(np.asarray(paper, float), 24), 0, 255).astype("uint8"))
    except ImportError:
        out = g
    return out.convert("RGB")


def data_url(im):
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=92)
    return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()


# ------------------------------------------------------------------ reading
def numbers(text):
    """The sizes inside a written text: '4 x Ø4,2' -> [4, 4.2]. A tolerance class (H7), an angle and a +0.1 are not sizes."""
    t = re.sub(r"(\d),(\d)", r"\1.\2", text)
    t = re.sub(r"\d+(?:\.\d+)?\s*°", " ", t)
    t = re.sub(r"(?<=\d)\s*[A-Za-z]{1,2}\d{1,2}\b(?!\s*[.\d])", lambda m: m.group(0) if m.group(0).strip()[0] in "xXRrMt" else " ", t)
    t = re.sub(r"[+±-]\s*0?\.\d+", " ", t)
    return [float(x) for x in re.findall(r"\d+(?:\.\d+)?", t)]


def ask(conf, prompt, pics, schema, max_tokens=1800):
    msgs = [{"role": "user", "content": [*({"type": "image_url", "image_url": {"url": u}} for u in pics), {"type": "text", "text": prompt}]}]
    last = None
    for t in (0.0, 0.3):
        try:
            return cadforge.extract_json(cadforge.chat(conf, msgs, model=conf["vision_model"], max_tokens=max_tokens, temperature=t, schema=schema))
        except ValueError as e:                          # cut off or not JSON
            last = e
    raise RuntimeError(f"The model's answer could not be read ({last}). Try a sharper picture, or one view at a time.")


def look(conf, pics, hint=""):
    return ask(conf, LOOK_PROMPT + (f"\nThe person says about this drawing: {hint}" if hint else ""), pics, look_schema(), 2400)


def fill(conf, pics, seen, kind, hint=""):
    found = "\n".join(f"- {s['text']}  ({s['measures']})" for s in seen["sizes"]) or "- none"
    fields = "\n".join(f'"{k}": {tell}' for k, _, tell in FIELDS[kind] if not k.startswith("leg_"))
    more = "\n".join(x for x in (MORE.get(kind, ""), EXTRA, f"The person says about this drawing: {hint}" if hint else "") if x)
    return ask(conf, FILL_PROMPT.format(kind=kind, what=KINDS[kind], found=found, fields=fields, more=more), pics, fill_schema(kind), 900)


# ------------------------------------------------------------------ comparing the two answers
def tidy(kind, got, seen):
    """Repairs that need no guessing, on what the model filled in."""
    v = {k: x for k, x in got.items() if x not in (None, "", 0)}
    if kind == "turned":
        secs = [dict(s) for s in v.get("sections") or [] if s.get("diameter")]
        total = v.get("overall_length")
        whole = [s for s in secs if total and s.get("length") == total]
        if len(secs) > 1 and len(whole) == 1:             # the overall length was also given to one step
            whole[0]["length"] = None
        written = {n for s in seen["sizes"] for n in numbers(s["text"])}
        if total and total not in written:                # worked out by the model: the app says so instead
            v.pop("overall_length")
        for s in secs:                                    # worked out too: we do that sum ourselves
            if s.get("length") and s["length"] not in written and v.get("overall_length"):
                s["length"] = None
        v["sections"] = secs[:MAX_STEPS]
    if kind == "bent":
        legs = [x for x in v.pop("section", []) if x > 0][:3]
        if v.get("shape") == "U" and len(legs) == 2:
            legs.append(legs[0])                          # drawn once, both sides are the same
        v.update({f"leg_{i}": x for i, x in enumerate(legs[:2] if v.get("shape") == "L" else legs, 1)})
    if kind == "bent" and v.get("hole_count"):
        legs = {i: v.get(f"leg_{i}") for i in (2, 1, 3) if v.get(f"leg_{i}")}      # a U is mostly drilled in its base
        size = v.pop("hole_leg_size", None)
        v["hole_leg"] = next((i for i, x in legs.items() if x == size), 2 if v.get("shape") != "L" else 1)
        far = legs.get(v["hole_leg"], 0)
        if v.get("pitch_leg", 0) >= far > 0 and not v.get("pitch_width") and v["pitch_leg"] < v.get("width", 0):
            v["pitch_width"] = v.pop("pitch_leg")          # wider apart than the leg is: it must run along the bend
    v.pop("hole_leg_size", None)
    if v.get("hole_count") and not v.get("hole_d"):
        v.pop("hole_count")
    elif v.get("hole_d") and not v.get("hole_count"):
        v["hole_count"] = 1
    return v


def compare(kind, v, seen):
    """(notes per size, the written sizes nothing uses)."""
    notes, used = {}, set()
    written = [(s, numbers(s["text"])) for s in seen["sizes"]]
    flat = {n for _, ns in written for n in ns}
    vague = {n for s, ns in written if not s["clear"] for n in ns}
    pairs = [(k, x) for k, x in v.items() if isinstance(x, (int, float)) and k != "hole_leg"]
    for i, s in enumerate(v.get("sections") or [], 1):
        pairs += [(f"d{i}", s.get("diameter")), (f"l{i}", s.get("length"))]
    for k, x in pairs:
        if x is None:
            continue
        used.add(float(x))
        if float(x) in vague:
            notes[k] = "Hard to read on the drawing. Check it."
        elif float(x) not in flat and k != "hole_count":
            notes[k] = "Not seen written on the drawing. Check it."
    extra = numbers(str(v.get("extra") or ""))
    left = [f"{s['text']} ({s['measures']})" for s, ns in written if ns and not set(ns) & (used | set(extra))]
    return notes, left


MAX_STEPS = 6


def questions(kind, v, left):
    """What the person has to look at before building, most important first."""
    out = []
    labels = {k: label for k, label, _ in FIELDS[kind]}
    gone = [labels[k].lower() for k in NEED[kind] if not v.get(k)]
    if gone:
        out.append(f"Not found on the drawing: {', '.join(gone)}. Fill it in below.")
    if kind == "turned":
        open_ = [i for i, s in enumerate(v["sections"], 1) if not s.get("length")]
        if not v["sections"]:
            out.append("No steps were found. Fill in the diameter and length of each one below.")
        elif len(open_) > 1 or (open_ and not v.get("overall_length")):
            out.append(f"The length of step {' and '.join(map(str, open_))} was not found. Fill it in below.")
        elif not open_ and not v.get("overall_length") and len(v["sections"]) > 1:
            total = sum(s["length"] for s in v["sections"])
            out.append(f"No overall length was read. The steps add up to {total:g} mm. If one of these lengths is really the total, "
                       "write it under Overall length and leave that step's length empty.")
    if kind in ("plate", "block") and v.get("hole_count", 0) > 1 and not (v.get("edge") or v.get("pitch_l") or v.get("pitch_w")):
        out.append("The position of the holes was not found. Fill in their spacing or their distance to the edge.")
    if kind == "bent" and v.get("hole_count"):
        out.append("Check which leg has the holes, and which way each hole spacing runs. The model gets that wrong now and then.")
    if kind == "disc" and v.get("hole_count") and not v.get("pcd"):
        out.append("The pitch circle of the holes was not found. Fill it in below.")
    if left:
        out.append("Written on the drawing but not used below: " + "; ".join(left) + ".")
    return out


# ------------------------------------------------------------------ the form that Embron shows
KIND_NAMES = {"disc": "Disc or flange", "turned": "Turned part", "plate": "Flat plate", "block": "Block or housing", "bent": "Bent sheet metal",
              "spun": "Spun part", "other": "Something else"}


def form(kind, v, notes, seen):
    """The fields to confirm: a list like "fields" in a segment.json."""
    num = lambda name, label, value, **kw: {"name": name, "label": label, "type": "number", "default": value, **kw,
                                            **({"warn": notes[name]} if name in notes else {})}
    if kind == "other":
        sizes = "\n".join(f"{s['text']}: {s['measures']}" for s in seen["sizes"])
        return [{"name": "text", "label": "Describe the part", "type": "long", "rows": 10, "required": True, "default": f"{seen['about']}\n{sizes}".strip(),
                 "help": "This kind of part is built from words. Correct the sizes, and say what each one is measured to."}]
    out = []
    if kind == "bent":
        out.append({"name": "shape", "label": "Shape", "type": "choice", "style": "buttons", "options": SHAPES, "default": v.get("shape") or "L"})
    if kind == "turned":
        steps = v["sections"] + [{}]
        for i, s in enumerate(steps[:MAX_STEPS], 1):
            new = {} if s else {"placeholder": "empty = no more steps"}
            out += [num(f"d{i}", f"Step {i} diameter", s.get("diameter"), unit="mm", **new),
                    num(f"l{i}", f"Step {i} length", s.get("length"), unit="mm", **({} if s.get("length") or new else {"placeholder": "worked out from the overall length"}))]
    for k, label, _ in FIELDS[kind]:
        out.append(num(k, label, v.get(k), **({} if k == "hole_count" else {"unit": "mm"}), **({"required": True} if k in NEED[kind] else {})))
        if k == "hole_d" and kind == "bent":
            leg = v.get("hole_leg") if v.get("hole_leg") in (1, 2, 3) else 1
            out.append({"name": "hole_leg", "label": "The holes are in", "type": "choice", "style": "buttons",
                        "options": ["Leg 1", "Leg 2", "Leg 3"], "default": f"Leg {leg}"})
    if kind == "spun":
        out.append({"name": "datum", "label": "Diameters and depth are measured", "type": "choice", "style": "buttons", "options": ["Inside", "Outside"],
                    "default": "Outside" if v.get("datum") == "outer" else "Inside"})
    out.append({"name": "extra", "label": "Anything else on the part", "type": "long", "rows": 2, "default": v.get("extra") or "",
                "help": "Leave this empty when the sizes above say it all: then the part is built from them exactly. "
                        "What you write here is added by the model."})
    return out


def run(p, outdir, log, conf):
    """The worker's task "drawing": pictures in, the sizes to confirm out."""
    import llm, tasks
    t0, kind, hint = time.time(), str(p.get("part") or ""), str(p.get("hint") or "").strip()[:600]
    pages = open_pictures(p["upload_dir"], log) if p.get("upload_dir") and os.path.isdir(p["upload_dir"]) else []
    if not pages:
        raise RuntimeError("There was no picture to read. Send a JPG, a PNG or a PDF.")
    pics, files = [], []
    for i, im in enumerate(pages, 1):
        im = straighten(im)
        flat = flatten(im)
        pics.append(data_url(flat))
        im.thumbnail((2000, 2000))
        files.append(f"drawing-{i}.jpg")
        im.save(os.path.join(outdir, files[-1]), "JPEG", quality=88)
    tasks.free_comfy(conf, log)
    try:
        llm.make_room(conf, keep=conf["vision_model"], log=log)
        llm.fetch(conf, conf["vision_model"])
    except (OSError, ValueError, subprocess.SubprocessError):
        pass
    cadforge.wait_for_gpu(conf, log)
    log("Reading every size on the drawing" + (f" ({len(pics)} pictures)" if len(pics) > 1 else ""))
    seen = look(conf, pics, hint)
    seen["sizes"] = [s for s in seen["sizes"] if s["text"].strip()][:60]
    if kind not in KINDS:
        kind = seen["kind"]
    log(f"Found {len(seen['sizes'])} written sizes on a {KIND_NAMES[kind].lower()}: " + "; ".join(s["text"] for s in seen["sizes"]))
    v, notes, left = {}, {}, []
    if kind != "other":
        log("Working out what each size belongs to")
        v = tidy(kind, fill(conf, pics, seen, kind, hint), seen)
        notes, left = compare(kind, v, seen)
    ask_first = questions(kind, v, left)
    name = re.sub(r"[^A-Za-z0-9_-]+", "-", seen["name"]).strip("-")[:40] or "part"
    material = str(seen.get("material") or "")[:60]
    summary = "\n".join(f"- {q}" for q in ask_first) or "- Every size below was seen written on the drawing, and none was left over."
    log(f"Read in {time.time() - t0:.0f} s")
    return {"status": "done", "files": files, "summary": summary, "facts": [["Kind of part", KIND_NAMES[kind]]] + ([["Material", material]] if material else []),
            "reading": {"part": kind, "name": name, "material": material, "about": seen["about"], "sizes": seen["sizes"], "fields": form(kind, v, notes, seen)}}


# ------------------------------------------------------------------ from confirmed sizes to a script
def steps(v):
    """[(diameter, length), ...] of a turned part. One length may be missing when the overall length is known."""
    rows = [(v[f"d{i}"], v.get(f"l{i}")) for i in range(1, MAX_STEPS + 1) if v.get(f"d{i}")]
    total, known = v.get("overall_length"), sum(b or 0 for _, b in rows)
    missing = [i for i, (_, b) in enumerate(rows) if not b]
    if not rows:
        raise ValueError("a turned part needs at least one step with a diameter")
    if len(missing) > 1 or (missing and not total):
        raise ValueError(f"the length of step {missing[0] + 1} is missing")
    if missing:
        if total - known <= 0:
            raise ValueError(f"the steps are already {known:g} mm long, which leaves nothing of the {total:g} mm for step {missing[0] + 1}")
        rows[missing[0]] = (rows[missing[0]][0], round(total - known, 4))
    elif total and abs(total - known) > 0.01:
        raise ValueError(f"the steps add up to {known:g} mm but the overall length is {total:g} mm")
    return rows


def pattern(n, a, b, along, across, edge=None):
    """Centres of n holes on a face a x b, centred. along / across = spacing in those directions, edge = distance to the edges."""
    n = int(n)
    if n < 1:
        return []
    if n == 1:
        return [(0.0, 0.0)]
    if edge:
        if n % 2 == 0 and not across:
            across = b - 2 * edge
        if n % 2 == 0 and not along:
            along = (a - 2 * edge) / max(1, n // 2 - 1) if n > 2 else 0
    row = lambda k, d: [(i - (k - 1) / 2) * d for i in range(k)]
    if along and across:
        if n % 2:
            raise ValueError(f"{n} holes do not make two equal rows: write their positions under Anything else")
        if n == 2:
            raise ValueError("two holes need one spacing only: leave the other one empty")
        return [(x, y) for x in row(n // 2, along) for y in row(2, across)]
    if along or across:
        return [(x, 0.0) for x in row(n, along)] if along else [(0.0, y) for y in row(n, across)]
    raise ValueError("the spacing of the holes is missing")


def fits(points, a, b, d):
    for x, y in points:
        if abs(x) + d / 2 > a / 2 + 1e-6 or abs(y) + d / 2 > b / 2 + 1e-6:
            raise ValueError(f"a {d:g} mm hole at {x:g}, {y:g} from the middle does not fit on {a:g} x {b:g} mm")


def is_spec(spec):
    """Only plain sizes, choices and short texts get in: build() writes them into a script."""
    if not isinstance(spec, dict) or spec.get("part") not in KINDS or spec["part"] == "other" or not isinstance(spec.get("values"), dict):
        return False
    numbers_ = {k for k, _, _ in FIELDS[spec["part"]]} | {f"{a}{i}" for a in "dl" for i in range(1, MAX_STEPS + 1)}
    choices = {"shape": SHAPES, "datum": ["Inside", "Outside"], "hole_leg": ["Leg 1", "Leg 2", "Leg 3"]}
    for k, x in spec["values"].items():
        if x is None or k in choices and x in choices[k]:
            continue
        if k not in numbers_ or isinstance(x, bool) or not isinstance(x, (int, float)) or not math.isfinite(x):
            return False
    return all(isinstance(spec.get(k) or "", str) and len(spec.get(k) or "") <= 2000 for k in ("name", "extra")) and \
        bool(re.fullmatch(r"[\w-]{0,40}", spec.get("name") or "", re.A))


def build(spec):
    """(script, targets) of a confirmed part. ValueError says what is wrong with the sizes."""
    kind, v = spec["part"], {k: x for k, x in spec["values"].items() if x not in (None, "")}
    for k in NEED[kind]:
        if not v.get(k):
            raise ValueError(f"{next(label for key, label, _ in FIELDS[kind] if key == k).lower()} is missing")
    for k, x in v.items():
        if isinstance(x, (int, float)) and not 0 <= x <= 100000:
            raise ValueError(f"{k} = {x:g} is not a usable size")
    g = lambda k: float(v.get(k) or 0)
    n, d, bore = int(g("hole_count")), g("hole_d"), g("bore")
    if n and not d:
        raise ValueError("the hole diameter is missing")
    n = n if d else 0
    if n > 400:
        raise ValueError("that is too many holes")
    t, box, holes = g("thickness"), None, ([{"diameter": d, "count": n}] if n else [])
    head = "import cadquery as cq\nimport smlib\n"
    if bore and kind in ("disc", "turned", "plate", "block"):
        same = next((h for h in holes if h["diameter"] == bore), None)
        if same:
            same["count"] += 1
        else:
            holes.append({"diameter": bore, "count": 1})
    if kind == "disc":
        D, pcd = g("diameter"), g("pcd")
        if bore >= D:
            raise ValueError("the centre hole is as big as the disc")
        if n and not pcd:
            raise ValueError("the pitch circle diameter is missing")
        if n and (pcd + d >= D or pcd - d <= bore):
            raise ValueError(f"{d:g} mm holes on a {pcd:g} mm pitch circle do not fit between {bore:g} and {D:g} mm")
        code = f"result = smlib.round_plate({D!r}, {t!r}, bore={bore!r}, pcd={pcd!r}, n_holes={n}, hole_d={d!r}, chamfer={g('chamfer')!r})\n"
        box, process = [D, D, t], "machined"
    elif kind == "turned":
        rows = steps(v)
        if bore and bore >= min(a for a, _ in rows):
            raise ValueError(f"the {bore:g} mm hole is as big as the thinnest step")
        code = f"result = smlib.turned({[(float(a), float(b)) for a, b in rows]!r}, bore={bore!r}, chamfer={g('chamfer')!r})\n"
        box, process, t = [max(a for a, _ in rows)] * 2 + [sum(b for _, b in rows)], "turned", 0
    elif kind in ("plate", "block"):
        L, W, H = g("length"), g("width"), g("height") or t
        pts = pattern(n, L, W, g("pitch_l"), g("pitch_w"), g("edge")) if n else []
        fits(pts, L, W, d)
        if bore >= min(L, W):
            raise ValueError("the centre hole is as big as the part")
        if bore and any(math.hypot(x, y) < (bore + d) / 2 for x, y in pts):
            raise ValueError("a small hole runs into the centre hole")
        if kind == "plate":
            code = (f"holes = {[(round(x, 4), round(y, 4), d) for x, y in pts]!r}\n"
                    f"result = smlib.plate({L!r}, {W!r}, {t!r}, corner_radius={g('corner_radius')!r}, bore={bore!r}, holes=holes)\n")
            process = "machined"
        else:
            code, process, t = f"body = cq.Workplane('XY').box({L!r}, {W!r}, {H!r}, centered=(True, True, False))\n", "machined", 0
            pl, pw, pd = g("pocket_l"), g("pocket_w"), g("pocket_depth")
            if pl or pw or pd:
                if not (pl and pw and pd):
                    raise ValueError("the pocket needs a length, a width and a depth")
                if pl >= L or pw >= W or pd >= H:
                    raise ValueError("the pocket is as big as the block")
                code += f"body = smlib.pocket(body, {pl!r}, {pw!r}, {pd!r}, corner_radius={g('pocket_radius')!r})\n"
            if bore:
                code += f"body = smlib.drill(body, [(0, 0)], {bore!r}, seat_d={g('seat_d')!r}, seat_depth={g('seat_depth')!r})\n"
            if pts:
                code += f"body = smlib.drill(body, {[(round(x, 4), round(y, 4)) for x, y in pts]!r}, {d!r})\n"
            code += "result = body\n"
        box = [L, W, H]
    elif kind == "bent":
        shape, w = v.get("shape") or "L", g("width")
        legs = [g("leg_1"), g("leg_2")] + ([g("leg_3")] if shape != "L" else [])
        if not all(legs):
            raise ValueError(f"a {shape} profile needs three legs")
        ri = g("radius") or t
        if min(legs) <= ri + t:
            raise ValueError(f"a {min(legs):g} mm leg is too short for a bend with a {ri:g} mm radius in {t:g} mm sheet")
        holes_at = []
        if n:
            leg = int(re.sub(r"\D", "", str(v.get("hole_leg") or 1)) or 1) - 1
            if leg >= len(legs):
                raise ValueError(f"an {shape} profile has no leg {leg + 1}")
            size = legs[leg]
            across, middle = g("pitch_leg"), size / 2
            pts = pattern(n, w, size, g("pitch_width"), across)          # x along the bend, y across the leg
            if g("from_end"):
                span = max(y for _, y in pts) - min(y for _, y in pts)
                near = g("from_end") + span / 2
                middle = near if leg == 0 else size - near               # leg 1 starts at its free end, the last one ends there
            holes_at = [(leg, round(middle + y, 4), round(w / 2 + x, 4), d) for x, y in pts]
            for _, u, along, _ in holes_at:
                if not (d / 2 <= u <= size - d / 2 and d / 2 <= along <= w - d / 2):
                    raise ValueError(f"the holes do not fit on leg {leg + 1} ({size:g} x {w:g} mm). Check which leg has them")
        code = f"result = smlib.bent_bracket({legs!r}, {({'L': [90], 'U': [90, 90], 'Z': [90, -90]})[shape]!r}, {w!r}, {t!r}, inner_radius={ri!r}, holes={holes_at!r})\n"
        box = {"L": lambda: [legs[0], legs[1], w], "U": lambda: [max(legs[0], legs[2]), legs[1], w], "Z": lambda: [legs[0] + legs[2] - t, legs[1], w]}[shape]()
        process = "sheet metal"
    elif kind == "spun":
        rim, depth, wide, hole, bottom = g("rim_d"), g("depth"), g("flange_d"), g("bottom_hole"), g("bottom_d")
        if wide and wide <= rim:
            raise ValueError("the flange is not wider than the rim")
        if bottom > rim or (hole and bottom and hole > bottom):
            raise ValueError("the bottom, its hole and the rim do not fit together")
        flange, datum = (wide - rim) / 2 if wide else 0.0, "outer" if str(v.get("datum") or "").lower().startswith("out") else "inner"
        code = (f"shell = smlib.spun_cup({rim!r}, {depth!r}, {t!r}, bottom_diameter={bottom!r}, corner_radius={g('radius')!r}, datum={datum!r}, "
                f"flange={flange!r}, bottom_hole={hole!r})\n")
        if n:
            if not flange or d >= flange:
                raise ValueError("the small holes need a flange that is wider than they are")
            code += (f"cut = cq.Workplane('XY').workplane(offset={depth - 5 - t!r}).polarArray({(rim + flange) / 2!r}, 0, 360, {n}).circle({d / 2!r}).extrude({10 + 2 * t!r})\n"
                     "result = shell.cut(cut)\n")
        else:
            code += "result = shell\n"
        process = "spinning"
        if hole:
            holes.append({"diameter": hole, "count": 1})
        if wide:
            box = [wide, wide, depth + (t if datum == "inner" else 0)]
    else:
        raise ValueError(f"{kind} parts are built from words")
    if spec.get("extra") and re.search(r"boss|rib|stud|tab|hub|neck|handle|raised|weld|изпъкнал|ребро", str(spec["extra"]), re.I):
        box = None                                            # it may stick out
    return head + code, {"name": spec.get("name") or "part", "summary": KIND_NAMES[kind], "process": process, "thickness": t or None,
                         "bbox": box, "holes": holes, "assumptions": []}


if __name__ == "__main__":                               # try the reader by hand: python drawing.py folder-with-pictures [kind]
    import sys, tempfile
    d = tempfile.mkdtemp()
    r = run({"upload_dir": sys.argv[1], "part": sys.argv[2] if len(sys.argv) > 2 else ""}, d, lambda m: print("-", m, flush=True), cadforge.load_conf())
    print(r["summary"])
    for f in r["reading"]["fields"]:
        if f.get("default") not in (None, ""):
            print(f"  {f['label']}: {f['default']}" + (f"   <- {f['warn']}" if f.get("warn") else ""))
