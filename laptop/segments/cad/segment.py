"""cad - text to CAD on the desktop (CadForge): STEP for SolidWorks, 3D view, sizes, and the blank for bent or spun parts.

  cad <description>        make a part
  edit <job#> <change>     remake a part with a change (changes stack up)
  again <job#>             run the same request again
"""
import json, os, re, shutil


def changed(job, change):
    return f"{job['text']}\nChange: {change.strip()}"


def expand_edit(text, ctx):
    """'edit 12 holes 8 mm' / 'again 12' -> the full request for a new CAD job, or None."""
    m = re.match(r"\s*(edit|change|again|retry)\s+#?(\d+)\s*[:,-]?\s*(.*)$", text, re.I | re.S)
    if not m:
        return None
    old = ctx.get_job(int(m.group(2)))
    if not old or old["kind"] != "cad":
        raise ValueError(f"job #{m.group(2)} is not a CAD job")
    if m.group(1).lower() in ("edit", "change") and not m.group(3).strip():
        raise ValueError("say what to change, e.g. edit 12 holes 8 mm instead of 6")
    return changed(old, m.group(3)) if m.group(3).strip() else old["text"]


def instant(text, ctx, source):
    try:
        req = expand_edit(text, ctx)
    except ValueError as e:
        return f"Can't do that: {e}"
    if not req:
        return None
    old = re.match(r"\s*(?:again|retry)\s+#?(\d+)\s*$", text, re.I)      # the same request, with the sizes confirmed from a drawing
    jid = ctx.add_job(req, source, ctx.params(ctx.get_job(int(old.group(1)))) if old else None)
    return f"Got it, CAD parts job #{jid} queued.", jid


def expand(kind, text, ctx):
    """POST /api/jobs: lets Open WebUI send 'edit 12 ...' too."""
    if kind in ("cad", "auto"):
        req = expand_edit(text, ctx)
        if req:
            return "cad", req
    return None


def follow_up(prev, text, ctx):
    """In a chat: 'make the holes 8 mm' after a part was made."""
    return changed(prev, text)


def prepare(action, params, job, ctx):
    """The form in the app -> (request text, params)."""
    if action == "edit":
        return changed(job, params["text"]), {}
    if action == "again":
        return job["text"], ctx.params(job)
    text = params["text"]
    if params.get("thickness"):
        text += f", {params['thickness']:g} mm thick"
    if params.get("material"):
        text += f", {params['material'].lower()}"
    return text, {}


def facts(rep):
    """The numbers worth seeing at a glance, from CadForge's report."""
    m = rep.get("measured")
    if not m:
        return []
    out = [["Size", " × ".join(f"{v:g}" for v in m["bbox_mm"]) + " mm"]]
    th = (rep.get("plan") or {}).get("thickness")
    if th:
        out.append(["Thickness", f"{th:g} mm"])
    info = m.get("info") or {}
    if info.get("flat_blank_mm"):
        out.append(["Flat blank", " × ".join(f"{v:g}" for v in info["flat_blank_mm"][:2]) + " mm"])
    if info.get("blank_diameter_mm"):
        out.append(["Spinning blank", f"Ø{info['blank_diameter_mm']:g} mm"])
    holes = []
    for h in m["holes"]:
        b = h.get("blind", 0)                  # blind holes and counterbores
        holes += [f"{n} × Ø{h['diameter']:g}{what}" for n, what in ((h["count"] - b, ""), (b, " not through")) if n]
    out.append(["Holes", ", ".join(holes) or "none"])
    v = m["volume_mm3"]
    out.append(["Weight", f"steel {v * 7.85e-6:.2f} kg, aluminium {v * 2.7e-6:.2f} kg, plastic about {v * 1.2e-6:.2f} kg"])
    return out


def notes_for(rep):
    """What to check before using the part."""
    out = [f"Open problem: {p}" for p in rep.get("open_problems") or []]
    out += [f"Check in the 3D view (the picture check is often wrong): {p}" for p in rep.get("reviewer_notes") or []]
    out += [f"Assumed: {a}" for a in (rep.get("plan") or {}).get("assumptions") or []]
    if (rep.get("measured") or {}).get("info"):
        out.append("Blank sizes are estimates. Check them against your own tables.")
    if rep.get("inbox"):
        out.append(f"Also saved on the desktop: {rep['inbox']}")
    return out


def beside(jid, drawing, ctx):
    """Put the pictures of the drawing next to the views of the part, to compare them."""
    src, made = ctx.job_dir(drawing), json.loads(ctx.get_job(jid)["files"] or "[]")
    pics = sorted(f for f in os.listdir(src) if re.fullmatch(r"drawing-\d\.jpg", f))
    for f in pics:
        shutil.copy(os.path.join(src, f), ctx.job_dir(jid))
    ctx.update_job(jid, files=made + pics)


def run(job, ctx):
    p = ctx.params(job)                        # "spec" and "drawing": this part comes from the drawing segment
    rep = ctx.desktop_task(job, {"request": job["text"], **({"spec": p["spec"]} if p.get("spec") else {})}, path="/jobs", tell=False)
    if rep.get("measured"):
        ctx.update_job(job["id"], facts=facts(rep), result="\n".join(f"- {n}" for n in notes_for(rep)))
        if p.get("drawing"):
            beside(job["id"], p["drawing"], ctx)
    elif rep.get("error") and p.get("spec"):
        ctx.update_job(job["id"], result=f"{rep['error']} Correct them in job {p['drawing']} and build it again.")
    elif rep.get("error"):
        ctx.update_job(job["id"], result="No version of this part worked. Try simpler wording, or split it into two features at a time.")
    ctx.tell_phone(job["id"], extra=f"\n\nChange it: edit {job['id']} <what to change>")
