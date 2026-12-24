"""template - what this segment does, in one line.

Every function here is optional; delete what you don't need. ctx is explained in segments/README.md.
"""


def run(job, ctx):
    """The queued work. Lines you log show up live; "2/5" in a line moves the progress bar."""
    ctx.job_log(job["id"], ["Working on it 1/2"])
    mode = ctx.params(job).get("mode", "short")
    # answer = ctx.llm([{"role": "user", "content": job["text"]}])       # needs "needs": ["desktop"]
    with open(f"{ctx.job_dir(job['id'])}/result.txt", "w", encoding="utf-8") as f:
        f.write(job["text"])
    ctx.update_job(job["id"], status="done", result=f"Done in {mode} mode.", files=["result.txt"], facts=[["Letters", str(len(job["text"]))]])
    ctx.tell_phone(job["id"])


# def instant(text, ctx, source):
#     """Answer a chat or phone message at once, or return None to let others look at it."""


# def prepare(action, params, job, ctx):
#     """Turn a form into (request text, params) before it is queued. job = the old job for "Run again" and the like."""


# def follow_up(prev, text, ctx):
#     """In a chat: turn "make it bigger" after one of your jobs into a full new request."""


# def api(method, path, body, ctx):
#     """Data for your own screen (ui.js): /api/s/<id>/x/<path>."""


# def card(ctx):
#     """A small card on the home screen: {"title": "...", "lines": [["left", "right"], ...]} or None."""


# def background(ctx):
#     """Runs in its own thread from the start (watchers, timers)."""
