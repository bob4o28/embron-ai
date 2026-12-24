"""image - pictures with ComfyUI on the desktop (FLUX.2 Klein 4B, about 10-30 s each).

  image <description>                 one square picture
  image wide 3 <description>          size: square, wide, landscape, tall, portrait; up to 4 pictures
"""
import re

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
    if action == "again":
        return job["text"], ctx.params(job)
    return params["text"], {"size": params.get("size") or "square", "count": int(params.get("count") or 1), "form": True}


def run(job, ctx):
    p = ctx.params(job)
    prompt, size, count = (job["text"], p["size"], p["count"]) if p.get("form") else parse(job["text"])
    ctx.desktop_task(job, {"type": "image", "prompt": prompt, "size": size, "count": count}, tags="frame_with_picture")
    ctx.update_job(job["id"], result=f"{count} {'picture' if count == 1 else 'pictures'}, {size}")
