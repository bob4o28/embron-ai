"""
title: Embron (home brain: CAD, images, photos, books, notes, reminders)
author: Embron contributors
license: MIT
version: 0.3
description: Talk to Embron on the laptop: CAD parts (STEP), pictures, photo edits, book questions, notes, reminders, home status.
"""
# Open WebUI → Workspace → Tools → + → paste this file → Save.
# Then in the tool's Valves set EMBRON_URL to the laptop, e.g. http://my-laptop:8095
# and enable the tool on a model that supports tool calling (qwen3.5-9b works).

import json
import re
import time
import urllib.request

from pydantic import BaseModel, Field


class Tools:
    class Valves(BaseModel):
        EMBRON_URL: str = Field(default="http://my-laptop:8095", description="Embron on the laptop (Tailscale)")
        WAIT_SECONDS: int = Field(default=150, description="How long make_cad_part waits for the result before returning")

    def __init__(self):
        self.valves = self.Valves()

    def _call(self, path, data=None, timeout=15):
        body = json.dumps(data).encode() if data is not None else None
        req = urllib.request.Request(self.valves.EMBRON_URL.rstrip("/") + path, data=body,
                                     headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.load(r)

    def _links(self, job):
        base = self.valves.EMBRON_URL.rstrip("/")
        out = []
        for u in job.get("file_urls") or []:
            name = u.rsplit("/", 1)[-1]
            out.append(f"![{name}]({base}{u})" if re.search(r"\.(png|jpe?g|webp)$", name, re.I) else f"[{name}]({base}{u})")
        return "\n".join(out)

    def make_cad_part(self, description: str) -> str:
        """
        Make a 3D CAD part (STEP file for SolidWorks) from a description: sheet-metal brackets,
        channels, spun cups, cones, flanges, plates with holes. Give all dimensions in mm.
        :param description: the part, with every dimension, e.g. "L bracket 2 mm steel, legs 50 and 40, 30 wide, four 6 mm holes in the 50 leg on a 20x15 pattern"
        """
        return self._run_cad(description)

    def change_cad_part(self, job_id: int, change: str) -> str:
        """
        Remake an earlier CAD part with a change, e.g. bigger holes or a longer leg.
        Use this when the user wants to modify a part Embron already made.
        :param job_id: the number of the earlier CAD job
        :param change: what to change, with dimensions in mm, e.g. "holes 8 mm instead of 6"
        """
        return self._run_cad(f"edit {int(job_id)} {change}")

    def _run_cad(self, text):
        r = self._call("/api/jobs", {"kind": "cad", "text": text, "source": "openwebui"})
        return self._wait(r["id"])

    def _wait(self, jid):
        t0 = time.time()
        j = {"status": "queued"}
        while time.time() - t0 < self.valves.WAIT_SECONDS:
            time.sleep(5)
            j = self._call(f"/api/jobs/{jid}")
            if j["status"] in ("done", "partial", "failed"):
                return f"Job #{jid} ({j['kind']}) {j['status']}.\n\n{j.get('result') or ''}\n\n{self._links(j)}"
        return f"Job #{jid} is still running (status {j['status']}). Ask me to check job {jid} in a minute."

    def ask_embron(self, message: str) -> str:
        """
        Send any message to Embron, the home assistant: "remember ...", "notes", "remind me at 18:30 ...",
        "every day at 07:30 home", "home" (status of the home lab), "photos <desktop folder>",
        "book <question about the loaded books>", "image <description>", "wake", "sleep", "jobs", "help".
        Use this for anything about the owner's home lab, notes, reminders, photos or books.
        :param message: the message, as the owner would send it to Embron
        """
        reply = self._call("/api/command", {"text": message, "source": "openwebui"})["reply"]
        m = re.search(r"job #(\d+) queued", reply)
        return self._wait(int(m.group(1))) if m else reply

    def make_image(self, description: str) -> str:
        """
        Make a picture with ComfyUI on the desktop (FLUX.2 Klein). Words like wide, tall or portrait set the shape.
        :param description: what the picture should show
        """
        r = self._call("/api/jobs", {"kind": "image", "text": description, "source": "openwebui"})
        return self._wait(r["id"])

    def check_job(self, job_id: int) -> str:
        """
        Get the status and result files of an Embron job.
        :param job_id: the job number
        """
        j = self._call(f"/api/jobs/{int(job_id)}")
        return f"Job #{j['id']} ({j['kind']}) {j['status']}.\n\n{j.get('result') or ''}\n\n{self._links(j)}"

    def list_jobs(self) -> str:
        """
        List the latest Embron jobs and their status.
        """
        rows = self._call("/api/jobs")[:10]
        return "\n".join(f"#{j['id']} {j['kind']} {j['status']}: {j['text'][:80]}" for j in rows) or "No jobs."
