"""_example - copy this file (without the _) to teach the desktop a new kind of job.

Restart the worker afterwards:  Stop-ScheduledTask "CadForge worker"; Start-ScheduledTask "CadForge worker"
A segment on the laptop then runs it with:  "worker_task": "slow-hello"  in its segment.json
"""
import os, time

TYPE = "slow-hello"                       # the name the laptop asks for


def run(params, outdir, log, conf):
    """params: what the form sent. outdir: put result files here. log(text): a line the app shows live
    (write "2/5" in it and the app draws a progress bar). conf: cadforge.json."""
    for i in range(1, 4):
        log(f"Step {i}/3")
        time.sleep(1)
    with open(os.path.join(outdir, "hello.txt"), "w", encoding="utf-8") as f:
        f.write(f"Hello {params.get('text', '')}\n")
    return {"status": "done",             # done | partial | failed
            "summary": "Said hello.",     # the text shown with the result
            "files": ["hello.txt"],       # pictures, .stl and text files get their own viewer
            "facts": [["Steps", "3"]]}    # optional label / value pairs
