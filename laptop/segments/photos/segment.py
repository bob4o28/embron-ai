r"""photos - edit photos in your style with the LightCraft AI editor on the desktop.

  photos                              edit what is in LightCraft-Auto\Inbox
  photos D:\Photos\June wedding      copy that folder's photos into the Inbox first (originals stay put)
  photos quick <folder>               style + Auto only, no AI review rounds (much faster)
Photos sent from the app come back full size; for a desktop folder the full-size results stay in LightCraft-Auto\Out.
"""
import re


def instant(text, ctx, source):
    if text.strip().lower() in ("photos", "photo"):          # no folder: just the Inbox
        jid = ctx.add_job("LightCraft Inbox", source, {"folder": ""})
        return f"Got it, photo job #{jid} queued (the LightCraft Inbox).", jid
    return None


def prepare(action, params, job, ctx):
    if action == "upload":
        return "Photos from this device", params
    return params.get("folder") or "LightCraft Inbox", {"folder": params.get("folder", ""), "quick": params.get("quick", False)}


def run(job, ctx):
    p = ctx.params(job)
    if "folder" in p or p.get("files"):
        folder, quick = p.get("folder", ""), bool(p.get("quick"))
    else:                                                     # from the chat or phone: "quick D:\..."
        t = job["text"].strip()
        quick = bool(re.match(r"(?i)quick\b", t))
        m = re.search(r"[A-Za-z]:\\.*$", t)
        if not m and not re.fullmatch(r"(?i)(quick\s*)?(the\s+)?(lightcraft\s+)?(inbox)?", t):
            raise RuntimeError("Say which folder on the desktop, for example: photos D:\\Photos\\June wedding")
        folder = m.group(0).strip() if m else ""
    ctx.desktop_task(job, {"type": "photos", "folder": folder, "no_ai": quick}, tags="camera")
