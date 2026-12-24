"""remember - Embron's shared memory. Notes you save here are used by every segment (the chat reads them).

  remember <text>      save a note     (also: note <text>, запомни <text>)
  notes [words]        list notes, or the ones that match the words
  forget <note#>       delete a note
"""
import re


def instant(text, ctx, source):
    m = re.match(r"(?is)\s*(remember|note|запомни)\s*[:,-]?\s+(.+)", text)
    if m:
        return f"Saved as note {ctx.note_add(m.group(2), source)}."
    m = re.match(r"(?i)\s*notes\b\s*(.{0,60})$", text)
    if m:
        rows = ctx.note_find(m.group(1).strip(), 15)
        return "\n".join(f"{r['id']}. {r['text']}" for r in rows) or "No notes yet. Send: remember <text>"
    m = re.match(r"(?i)\s*forget\s+#?(\d+)\s*$", text)
    if m:
        n = ctx.sql("SELECT * FROM notes WHERE id=?", (int(m.group(1)),), one=True)
        if not n:
            return f"There is no note {m.group(1)}."
        ctx.sql("DELETE FROM notes WHERE id=?", (n["id"],))
        return f"Forgot note {n['id']}: {n['text'][:80]}"
    return None


def api(method, path, body, ctx):
    """The Notes screen (ui.js) calls this: /api/s/remember/x/notes."""
    if path == "notes" and method == "POST":
        text = str(body.get("text") or "").strip()[:4000]
        if not text:
            raise ValueError("Write the note first.")
        if body.get("id"):
            ctx.sql("UPDATE notes SET text=? WHERE id=?", (text, int(body["id"])))
        else:
            ctx.note_add(text, "web")
    elif path == "notes" and method == "DELETE":
        ctx.sql("DELETE FROM notes WHERE id=?", (int(body["id"]),))
    elif path != "notes":
        return None
    return ctx.sql("SELECT * FROM notes ORDER BY id DESC")
