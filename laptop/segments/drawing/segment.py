"""drawing - a photo of a drawing or a sketch becomes a STEP file, in two steps.

  1. The desktop reads the picture (drawing.py in CadForge) and sends back the sizes it found.
  2. The app shows them as a form next to the picture. Only when the person confirms them, a CAD job is made.

The confirmed sizes go to CadForge as numbers, not as a sentence, so nothing can misread them on the way.
"""
import os, re, secrets, shutil

KINDS = {"Disc or flange": "disc", "Turned part": "turned", "Flat plate": "plate", "Block or housing": "block",
         "Bent sheet metal": "bent", "Spun part": "spun", "Something else": "other"}


def prepare(action, params, job, ctx):
    if action == "build":
        return build(params, job, ctx)
    out = {"files": params.get("files"), "part": KINDS.get(params.get("part"), ""), "hint": params.get("hint", "")}
    if action == "again":
        out["files"] = same_pictures(job, ctx)
        return job["text"], out
    return "Drawing" + (f": {params['hint'][:80]}" if params.get("hint") else ""), out


def same_pictures(job, ctx):
    """The pictures of an earlier reading, as a new upload."""
    old, batch = ctx.job_dir(job["id"]), secrets.token_hex(8)
    pics = sorted(f for f in os.listdir(old) if re.fullmatch(r"drawing-\d\.jpg", f))
    if not pics:
        raise ValueError("The pictures of this job were deleted. Send the drawing again.")
    new = os.path.join(ctx.conf["DATA_DIR"], "uploads", batch)
    os.makedirs(new)
    for f in pics:
        shutil.copy(os.path.join(old, f), new)
    return batch


def run(job, ctx):
    p = ctx.params(job)
    rep = ctx.desktop_task(job, {"type": "drawing", "part": p.get("part"), "hint": p.get("hint")}, tell=False)
    r = rep.get("reading")
    if not r:
        return ctx.tell_phone(job["id"])
    ctx.ask(job["id"], {"id": "build", "label": "The sizes are right, build it", "title": "Check the sizes", "fields": r["fields"]},
            {"reading": {k: r.get(k) for k in ("part", "name", "material")}})
    ctx.update_job(job["id"], status="partial", text=(p.get("hint") or r["about"] or job["text"])[:200])
    ctx.tell_phone(job["id"], title="Check the sizes of", extra="\n\nOpen the job to confirm the sizes. Nothing is built before that.")


# ------------------------------------------------------------------ confirmed: make the CAD job
def build(params, job, ctx):
    p = ctx.params(job)
    r, act = p["reading"], p["ask"]
    values = {k: v for k, v in params.items() if k not in ("text", "extra")}
    if r["part"] == "other":
        text, extra = params["text"], {}
    else:
        text = words(r["part"], values)
        if params.get("extra"):
            text += f". {params['extra']}"
        extra = {"spec": {"part": r["part"], "name": r["name"], "values": values, "extra": params.get("extra", "")}}
    if r.get("material"):
        text += f". Material: {r['material']}"
    for f in act["fields"]:                       # opening this job again shows the sizes as they were confirmed
        f["default"] = params.get(f["name"], "" if f.get("type") in ("text", "long") else None)
        f.pop("warn", None)
    ctx.ask(job["id"], {**act, "label": "Build it again"}, {})
    jid = ctx.add_job(text, "web", {**extra, "drawing": job["id"]}, kind="cad")
    ctx.update_job(job["id"], status="done", result=f"Confirmed. The part is being built in job {jid}. You can change a size here and build it again.")
    return {"job": jid}


def n(x):
    return f"{x:g}"


def words(kind, v):
    """The confirmed sizes as one sentence: the title of the CAD job, and what "Change this part" works from."""
    g = v.get
    def opt(key, before="", after=""):
        return f", {before}{n(g(key))}{after}" if g(key) else ""
    holes = f", {int(g('hole_count'))} holes of {n(g('hole_d'))} mm" if g("hole_count") and g("hole_d") else ""
    if kind == "disc":
        return (f"Round flange plate {n(g('diameter'))} mm diameter, {n(g('thickness'))} mm thick" + opt("bore", after=" mm centre bore") + holes +
                (f" on a {n(g('pcd'))} mm pitch circle" if holes and g("pcd") else "") + opt("chamfer", after=" mm chamfer on the outer top edge"))
    if kind == "turned":
        rows = [(g(f"d{i}"), g(f"l{i}")) for i in range(1, 7) if g(f"d{i}")]
        return ("Turned part: " + ", then ".join(f"{n(d)} mm diameter" + (f" for {n(length)} mm" if length else " for the rest") for d, length in rows) +
                opt("overall_length", after=" mm overall length") + opt("bore", after=" mm hole through the centre") + opt("chamfer", after=" mm chamfer on both ends"))
    if kind in ("plate", "block"):
        size = [g("length"), g("width"), g("height") if kind == "block" else g("thickness")]
        at = [f"{n(g(k))} mm apart along the {side}" for k, side in (("pitch_l", "length"), ("pitch_w", "width")) if g(k)]
        if g("edge"):
            at.append(f"{n(g('edge'))} mm from the edges")
        return (("Block " if kind == "block" else "Rectangular plate ") + " x ".join(n(x or 0) for x in size) + " mm" + opt("corner_radius", after=" mm corner radius") +
                (f", pocket {n(g('pocket_l'))} x {n(g('pocket_w') or 0)} mm and {n(g('pocket_depth') or 0)} mm deep in the top" if g("pocket_l") else "") +
                opt("pocket_radius", after=" mm radius in the pocket corners") + opt("bore", after=" mm centre bore") +
                (f" with a {n(g('seat_d'))} mm seat {n(g('seat_depth') or 0)} mm deep from the top" if g("seat_d") else "") +
                holes + (" through, " + " and ".join(at) if holes and at else ""))
    if kind == "bent":
        shape = g("shape") or "L"
        legs = [g("leg_1"), g("leg_2")] + ([g("leg_3")] if shape != "L" else [])
        at = [f"{n(g(k))} mm apart {way}" for k, way in (("pitch_leg", "across the leg"), ("pitch_width", "along the bend")) if g(k)]
        if g("from_end"):
            at.append(f"the first one {n(g('from_end'))} mm from the free end")
        return (f"{shape} bracket {n(g('thickness'))} mm sheet: legs {', '.join(n(x or 0) for x in legs)} mm outside, {n(g('width'))} mm wide" +
                opt("radius", "inner bend radius ", " mm") + (holes + f" in {str(g('hole_leg') or 'Leg 1').lower()}" + (", " + ", ".join(at) if at else "") if holes else ""))
    side = "outer" if g("datum") == "Outside" else "inner"
    return (f"Spun part {n(g('thickness'))} mm wall, {side} diameter {n(g('rim_d'))} mm at the rim, {n(g('depth'))} mm deep" + opt("bottom_d", "flat bottom ", " mm diameter") +
            opt("radius", after=" mm corner radius") + opt("flange_d", "flat flange ", " mm outside diameter") + opt("bottom_hole", after=" mm hole in the bottom") + (holes + " in the flange" if holes else ""))
