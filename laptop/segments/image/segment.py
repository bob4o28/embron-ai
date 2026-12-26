"""image - make and edit pictures with ComfyUI on the desktop (FLUX.2 Klein 4B, about 10-30 s each).

  image <description>                 one square picture
  image wide 3 <description>          size: square, wide, landscape, tall, portrait; up to 4 pictures

Editing starts from a picture: one sent in the app, or one an earlier job made ("make the sky darker" in the same chat).
"""
import os, re, secrets, shutil

SHAPES = "square|wide|landscape|tall|portrait"


def parse(text):
    """Words like 'wide' and '3 pictures' in a chat or phone message -> (prompt, size, count)."""
    m = re.match(rf"(?i)\s*({SHAPES})\b(?!\s+of\b)", text) or re.search(rf"(?i)\b({SHAPES})\s+(?:picture|image)", text)
    size = m.group(1).lower() if m else "square"
    m = re.match(rf"(?i)\s*(?:(?:{SHAPES})\s+)?([1-4])\b", text) or \
        re.search(r"(?i)\b([1-4]|two|three|four)\s+(?:pictures|images|versions|variants)\b", text)
    words = {"two": 2, "three": 3, "four": 4}
    count = (int(m.group(1)) if m.group(1).isdigit() else words[m.group(1).lower()]) if m else 1
    prompt = re.sub(rf"(?i)^\s*(?:(?:{SHAPES})\s+(?!of\b))?(?:[1-4]\s+)?", "", text)
    prompt = re.sub(rf"(?i)^(me\s+)?(an?\s+)?((?:{SHAPES})\s+)?(pictures?|images?)\s+(of\s+)?", "", prompt)
    return re.sub(r"(?i)^me\s+", "", prompt).strip() or text, size, count


def prepare(action, params, job, ctx):
    if action == "edit":
        return params["text"], {"edit": True, "files": params["files"], "count": int(params.get("count") or 1), "size": params.get("size") or "normal"}
    if action == "change":
        old = ctx.params(job)
        return params["text"], {"edit": True, "files": start_from(job, ctx, int(params.get("which") or 1)), "count": int(params.get("count") or 1),
                                "size": old.get("size") if old.get("edit") else "normal"}
    if action == "again":
        return job["text"], once_more(job, ctx)
    return params["text"], {"size": params.get("size") or "square", "count": int(params.get("count") or 1), "form": True}


def upload(paths, ctx):
    """Pictures that are already on the laptop, as a new upload."""
    batch = secrets.token_hex(8)
    new = os.path.join(ctx.conf["DATA_DIR"], "uploads", batch)
    os.makedirs(new)
    for p in paths:
        shutil.copy(p, new)
    return batch


def pictures(job, ctx, kind):
    d = ctx.job_dir(job["id"])
    return [os.path.join(d, f) for f in sorted(os.listdir(d), key=lambda f: (len(f), f)) if re.fullmatch(kind + r"-\d+\.(png|jpg)", f)]


def start_from(job, ctx, which):
    made = pictures(job, ctx, "image")
    if not made:
        raise ValueError("This job has no picture to edit.")
    if not 1 <= which <= len(made):
        raise ValueError(f"This job made {len(made)} picture{'s' if len(made) > 1 else ''}. Pick a number from 1 to {len(made)}.")
    return upload([made[which - 1]], ctx)


def once_more(job, ctx):
    """The params to run a job again. An edit needs the pictures it started from: the files that were sent, or the job's own copy."""
    p = ctx.params(job)
    if p.get("edit"):
        batch = re.sub(r"[^\w-]", "", str(p.get("files") or ""))         # only ever a folder inside uploads
        sent = os.path.join(ctx.conf["DATA_DIR"], "uploads", batch)
        old = [os.path.join(sent, f) for f in sorted(os.listdir(sent))] if batch and os.path.isdir(sent) else pictures(job, ctx, "before")
        if not old:
            raise ValueError("The picture of this job was deleted. Send it again.")
        p["files"] = upload(old, ctx)
    return p


NTH = [r"\b(second|2nd)\b|\bвтор(ата|ия|ото)\b", r"\b(third|3rd)\b|\bтрет(ата|ия|ото)\b", r"\b(fourth|4th)\b|\bчетвърт(ата|ия|ото)\b"]


def follow_up(prev, text, ctx):
    """In a chat: "make the background darker" after a picture edits that picture, "another one" runs the job again."""
    if prev["status"] != "done":
        return None
    if re.fullmatch(r"(?i)\W*(please )?((make|do|try|give me|show me) )?(it )?(again|another( one)?|one more)( please)?\W*|\W*(направи |дай |покажи )?(ми )?(пак|отново|още (една|един|едно))\W*", text):
        return prev["text"], once_more(prev, ctx)
    made = pictures(prev, ctx, "image")
    if not made:
        return None
    which = next((i for i, words in enumerate(NTH, 2) if re.search(words, text, re.I)), 1)
    return text, {"edit": True, "files": start_from(prev, ctx, min(which, len(made))), "count": 1}


def run(job, ctx):
    p = ctx.params(job)
    if p.get("edit"):
        return ctx.desktop_task(job, {"type": "edit", "prompt": job["text"], "count": p.get("count"), "size": p.get("size")}, tags="frame_with_picture")
    prompt, size, count = (job["text"], p["size"], p["count"]) if p.get("form") else parse(job["text"])
    ctx.desktop_task(job, {"type": "image", "prompt": prompt, "size": size, "count": count}, tags="frame_with_picture")
    ctx.update_job(job["id"], result=f"{count} {'picture' if count == 1 else 'pictures'}, {size}")
