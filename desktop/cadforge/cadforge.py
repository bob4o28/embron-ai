"""cadforge - local text-to-CAD loop.

    request -> plan (LLM, JSON targets) -> CadQuery code (LLM) -> run + measure + render
            -> dimension checks -> vision review of the render -> fix (LLM) -> ...
    output:  part.step (for SolidWorks), part.stl, views.png, part.py, report.json/.md

CLI:  python cadforge.py "L bracket 50x40x30, 2 mm steel, four 6 mm holes in the base"
      python cadforge.py --file request.txt --out C:\\CadForge\\jobs\\test
Uses LM Studio's OpenAI-compatible API (cadforge.json: lmstudio_url, model, vision_model).
"""
import argparse, base64, ctypes, datetime, json, os, re, shutil, subprocess, sys, time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULTS = {
    "lmstudio_url": "http://127.0.0.1:1234/v1",
    "model": "qwen/qwen3.5-9b",          # writes the code
    "vision_model": "qwen/qwen3.5-9b",   # reviews the render; same model = no VRAM swap
    "max_iters": 8,                      # code attempts
    "max_vision_rounds": 1,              # vision-requested fixes (the 9B reviewer is advisory)
    "vision": True,
    "temperature": 0.2,
    "max_tokens": 3000,
    "no_think": True,                    # ask Qwen3.x to skip its thinking phase
    "run_timeout_s": 120,
    "ttl_s": 900,                        # LM Studio unloads a JIT-loaded model after this idle time (frees VRAM)
    "jobs_dir": os.path.join(os.path.expanduser("~"), "CadForge", "jobs"),
    "port": 6710,
    "token": "",
    "allow_sleep": True,
    "inbox_dir": os.path.join(os.path.expanduser("~"), "Documents", "CadForge Inbox"),  # finished STEP files land here ("" = off)
    "translate": True,                   # requests in Bulgarian (or any non-Latin script) are translated to English first
    "min_free_vram_mb": 7000,            # before loading the model, wait while ComfyUI / another model holds the GPU
    "gpu_wait_min": 30,                  # ... for at most this long, then try anyway
}


def load_conf():
    conf = dict(DEFAULTS)
    p = os.path.join(HERE, "cadforge.json")
    if os.path.exists(p):
        conf.update(json.load(open(p, encoding="utf-8-sig")))   # -sig: Windows PowerShell and Notepad add a BOM
    # Windows tries "localhost" over IPv6 first, which costs 2 seconds on every call
    return {k: v.replace("://localhost:", "://127.0.0.1:") if isinstance(v, str) else v for k, v in conf.items()}


# ------------------------------------------------------------------ LLM
PLAN_SCHEMA = {"type": "object", "properties": {
    "name": {"type": "string"}, "summary": {"type": "string"}, "process": {"type": "string"},
    "thickness": {"type": ["number", "null"]},
    "bbox": {"anyOf": [{"type": "array", "items": {"type": "number"}, "minItems": 3, "maxItems": 3}, {"type": "null"}]},
    "holes": {"type": "array", "items": {"type": "object", "properties": {
        "diameter": {"type": "number"}, "count": {"type": "integer"}}, "required": ["diameter", "count"]}},
    "assumptions": {"type": "array", "items": {"type": "string"}}},
    "required": ["name", "summary", "process", "thickness", "bbox", "holes", "assumptions"]}
VISION_SCHEMA = {"type": "object", "properties": {
    "matches": {"type": "boolean"}, "issues": {"type": "array", "items": {"type": "string"}}},
    "required": ["matches", "issues"]}


def chat(conf, messages, model=None, max_tokens=None, temperature=None, schema=None):
    body = {
        "model": model or conf["model"],
        "messages": messages,
        "temperature": conf["temperature"] if temperature is None else temperature,
        "max_tokens": max_tokens or conf["max_tokens"],
        "stream": False,
    }
    if conf.get("ttl_s"):
        body["ttl"] = int(conf["ttl_s"])
    if conf.get("no_think"):
        body["chat_template_kwargs"] = {"enable_thinking": False}
    if schema:
        body["response_format"] = {"type": "json_schema", "json_schema": {"name": "reply", "strict": True, "schema": schema}}
    req = urllib.request.Request(conf["lmstudio_url"].rstrip("/") + "/chat/completions",
                                 data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=900) as r:
        out = json.load(r)
    text = out["choices"][0]["message"].get("content") or ""
    return re.sub(r"<think>.*?</think>", "", text, flags=re.S).strip()


def nvml_free_mb(known={}):
    """Free VRAM from the driver itself: takes no time, so it can be asked every few seconds. None when that is not possible."""
    class Mem(ctypes.Structure):
        _fields_ = [("total", ctypes.c_ulonglong), ("free", ctypes.c_ulonglong), ("used", ctypes.c_ulonglong)]
    try:
        if "lib" not in known:
            known["lib"] = None
            lib = ctypes.CDLL(os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "nvml.dll") if os.name == "nt" else "libnvidia-ml.so.1")
            card = ctypes.c_void_p()
            if lib.nvmlInit_v2() == 0 and lib.nvmlDeviceGetHandleByIndex_v2(0, ctypes.byref(card)) == 0:
                known.update(lib=lib, card=card)
        m = Mem()
        if known["lib"] and known["lib"].nvmlDeviceGetMemoryInfo(known["card"], ctypes.byref(m)) == 0:
            return m.free >> 20
    except (OSError, AttributeError):
        pass
    return None


def gpu_free_mb():
    """Free VRAM on the NVIDIA card, or None if there is none."""
    free = nvml_free_mb()
    if free is not None:
        return free
    try:
        out = subprocess.run(["nvidia-smi", "--query-gpu=memory.free", "--format=csv,noheader,nounits"],
                             capture_output=True, text=True, timeout=10,
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
        return int(out.split()[0])
    except Exception:
        return None


def gpu_info():
    """The graphics card's readings for the app, or None if nvidia-smi isn't there."""
    try:
        out = subprocess.run(["nvidia-smi", "--query-gpu=memory.free,memory.total,utilization.gpu,temperature.gpu", "--format=csv,noheader,nounits"],
                             capture_output=True, text=True, timeout=10, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
        free, total, load, temp = (int(x) if x.strip().isdigit() else None for x in out.splitlines()[0].split(","))
        return {"free_mb": free, "used_mb": total - free, "total_mb": total, "load": load, "temp_c": temp}
    except Exception:
        return None


def model_loaded(conf):
    """True if LM Studio already has our model in VRAM (then no extra memory is needed)."""
    base = re.sub(r"/v1/?$", "", conf["lmstudio_url"].rstrip("/"))
    try:
        with urllib.request.urlopen(base + "/api/v0/models", timeout=5) as r:
            for m in json.load(r).get("data", []):
                if m.get("id") == conf["model"]:
                    return m.get("state") == "loaded"
    except Exception:
        pass
    return False


def extract_json(text):
    try:
        return json.loads(text)
    except ValueError:
        pass
    m = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.S) or re.search(r"(\{.*\})", text, re.S)
    if not m:
        raise ValueError("no JSON in reply")
    return json.loads(m.group(1))


def extract_code(text):
    blocks = re.findall(r"```(?:python|py)?[ \t]*\n(.*?)```", text, re.S)
    if blocks:
        return max(blocks, key=len).strip() + "\n"
    m = re.search(r"```(?:python|py)?[ \t]*\n(.*)", text, re.S)     # unclosed block
    if m:
        text = m.group(1)
    if "result" in text and "import" in text:
        return text.replace("```", "").strip() + "\n"
    raise ValueError("no ```python code block in the reply")


# ------------------------------------------------------------------ prompts
TRANSLATE_PROMPT = """Translate this request for a mechanical part into plain English.
Keep every number and unit exactly as written. Use engineering terms (shaft, shoulder, bore, pocket,
slot, boss, rib, counterbore, chamfer, fillet, flange, bracket, bend, pitch circle, wall thickness, spun cup, rim).
Don't add a manufacturing method that the request doesn't name. Reply with the English text only."""

MERGE_PROMPT = """The text is a request for a part followed by one or more "Change:" lines, oldest first.
Rewrite it as ONE request for the part as it should be now: apply every change (a later change wins),
keep everything that was not changed, and keep numbers and units exactly. Reply with the request only."""

PLAN_PROMPT = """You turn a request for a mechanical part into measurable targets. Units: mm.
"bbox" is the overall envelope of the FINISHED part (after bending / spinning), three sizes:
an L bracket with legs 50 and 40, 30 wide -> [50, 40, 30]; a spun cup 100 dia at the rim, 60 deep,
1.5 wall -> [103, 103, 61.5] or null if the datum is unclear. Never put the sheet thickness in bbox
for a bent or spun part. A flat plate D 150, 12 thick -> [150, 150, 12]. Use null when you cannot work it out exactly.
Reply with ONLY a JSON object:
{"name": "short-file-name", "summary": "one sentence", "process": "machined|turned|printed|sheet metal|spinning|other",
 "thickness": number or null, "bbox": [x, y, z] overall size or null if unclear,
 "holes": [{"diameter": d, "count": n}], "assumptions": ["anything you had to guess"]}
Only list values the request states or clearly implies. Through-holes only in "holes": leave out blind holes,
pockets and counterbore diameters, but DO list a bore or inner diameter that goes right through (count 1). "thickness" is for plates, sheet and walls; null for shafts, blocks and other solids.
"process" is "sheet metal" or "spinning" only when the request says bent, folded, sheet or spun, or names a
bracket or channel with one sheet thickness. Do not assume it."""

# Two prompts, picked after planning: a small model mixes the two kinds up when it reads about both.
SOLID_PROMPT = """You write CadQuery 2.x Python that builds ONE solid part. Units mm. Rules:
- import cadquery as cq (and math, numpy, smlib if needed). No other imports, no files, no export calls.
- Assign the final part to `result` (a cq.Workplane). Base it at the origin, Z up.
- Keep it simple and parametric: dimensions as named variables at the top.
- Reply with ONE ```python block and nothing else. Decide quickly; short comments only (one line
  each), never reason or deliberate inside comments. If something is ambiguous, pick the usual
  engineering interpretation and move on.

CadQuery cheat sheet:
cq.Workplane("XY").box(L, W, H)            # centred on origin; centered=(False,False,False) to start at 0
.rect(w, h).extrude(d)   .circle(r).extrude(d)   .polyline(pts).close().extrude(d)
.faces(">Z").workplane()  then .hole(d) / .cboreHole(d, cbd, cbdepth) / .cskHole(d, cskd, 90)
.rarray(xs, ys, nx, ny).hole(d)   .polarArray(R, 0, 360, n).hole(d)   .pushPoints([(x,y),...]).hole(d)
.edges("|Z").fillet(r)   .edges(">Z").chamfer(c)   .shell(-t)  (after .faces(">Z") to open the top)
.revolve(360, (0,0,0), (0,1,0)) on Workplane("XZ") revolves a profile drawn in (r, z) about Z
.cut(other)  .union(other)  .translate((x,y,z))  .rotate((0,0,0),(0,0,1),deg)  .mirror("YZ")
Selectors: ">Z" top, "<Z" bottom, ">X", "<Y", "|Z" parallel to Z, "#Z" perpendicular to Z.
Round parts have no "|Z" edges. Outer top edge of a disc/ring: .faces(">Z").edges(cq.selectors.RadiusNthSelector(-1))
(-1 = largest circle, 0 = smallest). Do fillets/chamfers LAST, after all holes.
Holes and pockets from the top of any solid, use these helpers:
smlib.drill(body, [(x, y), ...], d, depth=None, seat_d=0, seat_depth=0)   no depth = right through; seat = counterbore
smlib.pocket(body, length, width, depth, x=0, y=0, corner_radius=0)
smlib.grid(nx, ny, dx, dy, 0, 0) -> points of a centred hole pattern;  smlib.corner_holes(L, W, edge_distance) -> 4 points
Slot: .faces(">Z").workplane().slot2D(length, width, angle).cutThruAll()
Hexagon bar, nut, standoff: smlib.hex_bar(across_flats, length, bore=0)
Threads: a plain hole or cylinder (tapped hole = tap drill size: M3 2.5, M4 3.3, M5 4.2, M6 5, M8 6.8, M10 8.5).
An overall length includes flanges, heads and shoulders unless the request says otherwise.
A bore, inner diameter or cavity in the request must really be cut: never leave the part solid.

Shafts, pins, bushings, spacers, stepped round parts, ALWAYS use this helper:
smlib.turned([(diameter, length), ...], bore=0, chamfer=0, keyway=None)   sections stacked along Z from z=0, bore goes
  right through, chamfer = both ends (only if asked for), keyway=(width, depth) in the bore, only if asked for.
  Then add flats, grooves and cross holes with normal CadQuery.
Flat plates and discs, optional helpers:
smlib.plate(length, width, t, corner_radius=0, holes=[(x, y, d), ...], bore=0)   RECTANGLE, CENTRED on origin
  (bore = centre hole diameter; bottom at z=0)
  (x, y measured from the plate centre: a row of 3 holes 80 apart -> x in smlib.spaced(3, 80, 0))
  Rows along both long sides, e from the edge: [(x, y, d) for y in (W/2 - e, -(W/2 - e)) for x in smlib.spaced(n, pitch, 0)]
  One hole in the middle of each short side, e from the edge: [(L/2 - e, 0, d), (-(L/2 - e), 0, d)]
  smlib.corner_holes(length, width, edge_distance) -> 4 (x, y) points for corner holes
  Plate 120x80x6, R5 corners, 4x 9 mm holes 10 from the edges:
  result = smlib.plate(120, 80, 6, corner_radius=5, holes=[(x, y, 9) for x, y in smlib.corner_holes(120, 80, 10)])
smlib.round_plate(diameter, t, bore=0, pcd=0, n_holes=0, hole_d=0, start_angle=0, chamfer=0)   DISC only
  Extra features: cut/union normal CadQuery solids onto the helper result.

Example 1, stepped shaft with a hole through the centre and chamfered ends:
```python
import cadquery as cq
import smlib
result = smlib.turned([(36, 25), (24, 70)], bore=10, chamfer=1.5)
```
Example 2, flanged bushing, 60 long over all, 8 thick flange:
```python
import cadquery as cq
import smlib
od, bore, length, flange_d, flange_t = 45, 30, 60, 70, 8
result = smlib.turned([(flange_d, flange_t), (od, length - flange_t)], bore=bore)
```
Example 3, box open at the top, outside sizes, same wall and bottom (round the corners first, then shell INWARDS with -t):
```python
import cadquery as cq
L, W, H, t, r = 120, 80, 35, 2, 6
body = cq.Workplane("XY").box(L, W, H, centered=(True, True, False)).edges("|Z").fillet(r)
result = body.faces(">Z").shell(-t)
```
Example 4, block with a pocket in the middle of the top and holes near the corners:
```python
import cadquery as cq
import smlib
L, W, H = 140, 70, 35
body = cq.Workplane("XY").box(L, W, H, centered=(True, True, False))
body = smlib.pocket(body, 90, 30, 12)
result = smlib.drill(body, smlib.corner_holes(L, W, 9), 9)
```
Block with a bearing seat from the top, then 4 holes on a 100 x 50 pattern:
```python
import cadquery as cq
import smlib
body = cq.Workplane("XY").box(130, 80, 45, centered=(True, True, False))
body = smlib.drill(body, [(0, 0)], 20, seat_d=37, seat_depth=10)
result = smlib.drill(body, smlib.grid(2, 2, 100, 50, 0, 0), 9)
```
Example 5, square plate with rounded corners, a centre bore and 4 holes on a 47 x 47 pattern:
```python
import cadquery as cq
import smlib
holes = [(x, y, 5) for x, y in smlib.grid(2, 2, 47, 47, 0, 0)]
result = smlib.plate(80, 80, 8, corner_radius=6, bore=38, holes=holes)
```"""


SHEET_PROMPT = """You write CadQuery 2.x Python that builds ONE solid part. Units mm. Rules:
- import cadquery as cq (and math, numpy, smlib if needed). No other imports, no files, no export calls.
- Assign the final part to `result` (a cq.Workplane). Base it at the origin, Z up.
- Keep it simple and parametric: dimensions as named variables at the top.
- Reply with ONE ```python block and nothing else. Decide quickly; short comments only (one line
  each), never reason or deliberate inside comments. If something is ambiguous, pick the usual
  workshop interpretation and move on.

CadQuery cheat sheet:
cq.Workplane("XY").box(L, W, H)            # centred on origin; centered=(False,False,False) to start at 0
.rect(w, h).extrude(d)   .circle(r).extrude(d)   .polyline(pts).close().extrude(d)
.faces(">Z").workplane()  then .hole(d) / .cboreHole(d, cbd, cbdepth) / .cskHole(d, cskd, 90)
.rarray(xs, ys, nx, ny).hole(d)   .polarArray(R, 0, 360, n).hole(d)   .pushPoints([(x,y),...]).hole(d)
.edges("|Z").fillet(r)   .edges(">Z").chamfer(c)   .shell(-t)  (after .faces(">Z") to open the top)
.revolve(360, (0,0,0), (0,1,0)) on Workplane("XZ") revolves a profile drawn in (r, z) about Z
.cut(other)  .union(other)  .translate((x,y,z))  .rotate((0,0,0),(0,0,1),deg)  .mirror("YZ")
Selectors: ">Z" top, "<Z" bottom, ">X", "<Y", "|Z" parallel to Z, "#Z" perpendicular to Z.
Round parts have no "|Z" edges. Outer top edge of a disc/ring: .faces(">Z").edges(cq.selectors.RadiusNthSelector(-1))
(-1 = largest circle, 0 = smallest). Do fillets/chamfers LAST, after all holes.

Sheet metal and metal spinning: USE THESE HELPERS (correct bends and constant wall):
Flat parts, use these helpers:
smlib.plate(length, width, t, corner_radius=0, holes=[(x, y, d), ...], bore=0)   RECTANGLE, CENTRED on origin
  (bore = centre hole diameter; bottom at z=0)
  (x, y measured from the plate centre: a row of 3 holes 80 apart -> x in smlib.spaced(3, 80, 0))
  Rows along both long sides, e from the edge: [(x, y, d) for y in (W/2 - e, -(W/2 - e)) for x in smlib.spaced(n, pitch, 0)]
  One hole in the middle of each short side, e from the edge: [(L/2 - e, 0, d), (-(L/2 - e), 0, d)]
  smlib.corner_holes(length, width, edge_distance) -> 4 (x, y) points for corner holes
  Plate 120x80x6, R5 corners, 4x 9 mm holes 10 from the edges:
  result = smlib.plate(120, 80, 6, corner_radius=5, holes=[(x, y, 9) for x, y in smlib.corner_holes(120, 80, 10)])
smlib.round_plate(diameter, t, bore=0, pcd=0, n_holes=0, hole_d=0, start_angle=0, chamfer=0)   DISC only
  Extra features: cut/union normal CadQuery solids onto the helper result.
Bent parts, use the NAMED helpers (all lengths are outside dimensions, width/length along Z):
smlib.l_bracket(leg_a, leg_b, width, t, inner_radius=None, holes=None)       legs: 0=leg_a, 1=leg_b
smlib.z_bracket(bottom_flange, web, top_flange, width, t, ..., holes=None)   legs: 0=bottom, 1=web, 2=top
smlib.u_channel(side_a, base, side_b, length, t, ..., holes=None)            legs: 0=side, 1=base, 2=side
smlib.hat_channel(flange, side, top, side, flange, length, t, ..., holes=None) legs 0..4
smlib.bent_bracket(legs, angles, width, t, inner_radius=None, holes=None)  any other profile;
  +90 bends towards +Y, -90 towards -Y. inner_radius default = t.
  The legs are the CROSS-SECTION; width/length is the part's length along Z. For a channel or angle
  "100 long" means length=100, and positions along the length are v.
  HOLES: always use holes=[(leg, u, v, d), ...]: leg index, u = distance along the leg from its start
  (leg 0 starts at its free end, others at their bend), v = across the width (0..width), d = diameter.
  smlib.spaced(n, pitch, centre) -> n positions pitch apart centred on centre (holes in a row).
  smlib.grid(nu, nv, du, dv, cu, cv) gives grid points centred on (cu, cv):
  holes=[(0, u, v, 6) for u, v in smlib.grid(2, 2, 20, 15, 25, 15)]  # 2x2 holes, 20x15 pitch, centred
  A hole "in the middle" of a leg: u = leg_length / 2, v = width / 2.
smlib.spun_cup(rim_diameter, depth, thickness, bottom_diameter=0, corner_radius=0, datum="inner",
               flange=0, bottom_hole=0)        # USE THIS for cups, shades, cones, cans
  bottom_diameter = diameter of the FLAT bottom; corner_radius = bottom-to-wall radius; depth and
  diameters are measured on the datum surface ("inner" = mandrel side). Bottom at z=0, axis Z.
  Lamp shade: smlib.spun_cup(220, 90, 1.2, bottom_diameter=80, corner_radius=15, flange=10, bottom_hole=28)
  Cone: smlib.spun_cup(150, 100, 1.0).  Hopper / funnel with an outlet that keeps the full depth:
  smlib.spun_cup(300, 250, 1.0, bottom_diameter=40, bottom_hole=40, flange=20)  Straight can: smlib.spun_cup(100, 120, 1.0, bottom_diameter=90, corner_radius=5)
smlib.spun_shell(profile, thickness, datum="inner", flange=0)   # only for unusual profiles
  Revolved about Z. profile = [(r, z) or (r, z, corner_radius), ...] from the bottom centre (r=0) out to
  the rim. Cup: [(0,0),(40,0,8),(50,60)]. Cone: [(0,0),(60,80)]. Open ring/funnel: start at r>0.
  datum "inner" = profile is the mandrel (inside) surface. flange = flat rim width outward.
  Holes in a spun bottom: result = shell.faces("<Z").workplane(centerOption="CenterOfBoundBox").pushPoints(pts).hole(d)
  Holes in a spun flange (rim at height z): cut cylinders: cq.Workplane("XY").workplane(offset=z-5)
  .polarArray(pcd/2, 0, 360, n).circle(d/2).extrude(10+t) then result = shell.cut(those)

Example 1, flange with a raised hub (helper + CadQuery):
```python
import cadquery as cq
import smlib
D, t, hub_d, hub_h = 160, 10, 70, 15
base = smlib.round_plate(D, t, bore=40, pcd=130, n_holes=6, hole_d=11)
hub = cq.Workplane("XY").workplane(offset=t).circle(hub_d / 2).circle(20).extrude(hub_h)
result = base.union(hub)
```
Example 2, U channel 40 base, 25 sides, 3 mm, 100 long, two 8 mm holes in the base 60 apart
(holes go in the helper call, NOT with .hole()):
```python
import cadquery as cq
import smlib
t, base, side, length = 3, 40, 25, 100
holes = [(1, base / 2, v, 8) for v in smlib.spaced(2, 60, length / 2)]
result = smlib.u_channel(side, base, side, length, t, inner_radius=3, holes=holes)
```
Example 3, spun bowl with 6 flange holes:
```python
import cadquery as cq
import smlib
t, rim_d, depth, flange = 1.5, 180, 70, 15
shell = smlib.spun_cup(rim_d, depth, t, bottom_diameter=100, corner_radius=20, flange=flange)
pcd = rim_d + flange
holes = cq.Workplane("XY").workplane(offset=depth - 5).polarArray(pcd / 2, 0, 360, 6).circle(3).extrude(10 + t)
result = shell.cut(holes)
```"""

FIX_PROMPT = """Your previous CadQuery script for this part has problems. Fix them and reply with the
complete corrected script in ONE ```python block. Change only what is needed.

Request: {request}
Targets: {plan}

Previous script:
```python
{code}
```

Problems found:
{problems}

If a problem is only a wrong target and your script really matches the request, reply with
TARGET_WRONG: <one-line reason> instead of a script."""

VISION_PROMPT = """You check a CAD model against what was asked. The image shows 4 views of the model
(isometric, front, top, right) with the measured bounding box in the title.

Request: {request}
Measured: {measured}

The measurements are exact and already confirmed (sizes, hole count, diameters, wall). Your job is
only what numbers cannot show: is each requested feature on the right face / leg / side, and is
the overall shape the right kind of part? Read the request carefully (which leg, which face).
Report an issue only if you are certain from the image; when in doubt, matches is true.
Orientation does NOT matter (which axis it lies along, which way it opens, up or down): judge the
shape only. Ignore colour, shading and tessellation lines. Each issue: one short sentence.
Reply with ONLY JSON: {{"matches": true or false, "issues": ["specific, fixable problem", ...]}}"""


# ------------------------------------------------------------------ checks
NUMWORDS = {w: i for i, w in enumerate("zero one two three four five six seven eight nine ten eleven twelve".split())}
TAP_DRILL = {"2": 1.6, "2.5": 2.05, "3": 2.5, "4": 3.3, "5": 4.2, "6": 5.0, "8": 6.8, "10": 8.5, "12": 10.2, "16": 14.0}
NUM = r"(\d+|" + "|".join(NUMWORDS) + r")"


def stated_holes(text):
    """(count, diameter) pairs written plainly in the request: 'ten 6.5 mm holes', '8 holes of 11 mm'."""
    t = text.lower().replace("ø", "").replace("dia ", "")
    pairs = []
    for m in re.finditer(NUM + r"\s*(?:x\s*)?(?:[a-z-]+\s+){0,2}?(\d+(?:\.\d+)?)\s*mm\s+(?:[a-z-]+\s+)?holes", t):
        pairs.append((m.group(1), m.group(2)))
    for m in re.finditer(NUM + r"\s+(?:[a-z-]+\s+)?holes\s+(?:of|at|with)?\s*(?:dia(?:meter)?\s*)?(\d+(?:\.\d+)?)\s*mm", t):
        pairs.append((m.group(1), m.group(2)))
    out = {}
    for n, d in pairs:
        n = NUMWORDS.get(n, n)
        out[float(d)] = int(n)
    return out


def stated_bores(text):
    """'25 mm bore', 'inner diameter 25', 'bore 60': a hole right through, unless the request calls it blind."""
    if re.search(r"\bblind\b|\bdeep bore\b|\bbore\b[^,.;]*\bdeep\b", text, re.I):
        return {}
    n, out = r"(\d+(?:\.\d+)?)", {}
    for rx in (n + r"\s*(?:mm\s*)?(?:cent(?:re|er|ral)\s+)?bore\b", r"\bbore(?:\s+(?:diameter|of|is))*\s*:?\s*" + n,
               r"\b(?:inner|inside|internal)\s+diameter(?:\s+(?:of|is))?\s*:?\s*" + n, n + r"\s*(?:mm\s*)?(?:inner|inside|internal)\s+diameter"):
        for m in re.finditer(rx, text, re.I):
            out[float(m.group(1))] = 1
    return out


def missing_features(request, code):
    """Shapes the request names that the script has no step for."""
    code = re.sub(r"#.*", "", code)
    out = []
    if re.search(r"\bhexagon|\bhex\b", request, re.I) and not re.search(r"hex_bar|polygon", code):
        out.append("The request asks for a hexagon but the script makes none: use smlib.hex_bar(across_flats, length, bore=d).")
    if re.search(r"chamfer", request, re.I) and "chamfer" not in code:
        out.append("The chamfer is missing. smlib.round_plate(..., chamfer=c) and smlib.turned(..., chamfer=c) make it for round parts; "
                   "on others use .faces('>Z').edges().chamfer(c) before drilling the holes.")
    return out


def turned_sections(text):
    """[(diameter, length), ...] of a stepped shaft written as '30 diameter x 40, then 20 diameter x 60'."""
    if not re.search(r"\b(stepped|then)\b", text, re.I):
        return []
    n = r"(\d+(?:\.\d+)?)\s*(?:mm)?"
    dia = r"(?:" + n + r"\s*(?:dia(?:meter)?|ø)\b\.?|(?:ø|dia(?:meter)?)\s*" + n + r")"
    out = [(float(a or b), float(c)) for a, b, c in
           re.findall(dia + r"\s*(?:,|x|×|by|for)?\s*" + n + r"\s*(?:long|length)?(?!\s*(?:mm\s*)?(?:dia|hole|bore|chamfer|deep))", text, re.I)]
    return out if len(out) > 1 else []


def unused_numbers(request, code):
    """Sizes in the request that the script never mentions (as they are, or halved for a radius)."""
    have = {float(x) for x in re.findall(r"\d+(?:\.\d+)?", re.sub(r"#.*", "", code))}
    request = re.sub(r"\b[A-Z]{2,}[ -]?\d+", "", request)              # NEMA 17, DIN 912: names, not sizes
    said = [float(x) for x in re.findall(r"(?<![\w.])\d+(?:\.\d+)?(?!\.?\d|\s?[°%]|[DdHhBb]\b)", request)]
    return [f"{x:g}" for x in dict.fromkeys(said) if x not in have and x / 2 not in have]


def close(a, b, tol_abs=0.5, tol_rel=0.02):
    return abs(a - b) <= max(tol_abs, tol_rel * abs(b))


def check(plan, m, request=""):
    problems = []
    if not m.get("valid"):
        problems.append("The solid is not valid (self-intersecting or broken geometry).")
    if m.get("solids", 1) != 1:
        problems.append(f"The result has {m.get('solids')} separate solids; it must be one connected solid (union the pieces or make them touch).")
    want = plan.get("bbox")
    if want and all(isinstance(v, (int, float)) and v > 0 for v in want):
        got = sorted(m["bbox_mm"])
        exp = sorted(float(v) for v in want)
        if not all(close(g, e) for g, e in zip(got, exp)):
            problems.append(f"Overall size is X {m['bbox_mm'][0]} x Y {m['bbox_mm'][1]} x Z {m['bbox_mm'][2]} mm, "
                            f"but it should be {' x '.join(str(v) for v in want)} mm (in some orientation).")
    for h in plan.get("holes") or []:
        try:
            d, n = float(h["diameter"]), int(h["count"])
        except (KeyError, TypeError, ValueError):
            continue
        same = [x for x in m["holes"] if abs(x["diameter"] - d) <= 0.15]
        got, short = sum(x["count"] for x in same), sum(x.get("blind", 0) for x in same)
        said = re.search(rf"(?<![\d.]){d:g}(?![\d.])[^,;]*", request, re.I)
        if got == n and short and said and re.search(r"hole|bore|through", said.group(0), re.I) \
                and not re.search(r"deep|depth|blind|counter|seat|recess", said.group(0), re.I):
            problems.append(f"{short} of the {n} holes of diameter {d:g} mm stop inside the material, but they must go right through. "
                            "Use smlib.drill(body, points, d) without a depth; a wider seat or counterbore goes in the same call: "
                            "smlib.drill(body, points, d, seat_d=..., seat_depth=...).")
        if got != n:
            found = "; ".join(f"{x['count']} x {x['diameter']} at {x.get('at')}" for x in m["holes"]) or "none"
            problems.append(f"Expected {n} through-hole(s) of diameter {d} mm, found {got} (round holes found, centres "
                            f"x,y,z: {found}). Holes at the same position merge into one: check your position "
                            f"arithmetic, smlib.spaced(n, pitch, centre) gives n evenly spaced positions.")
    for seat in re.findall(r"(\d+(?:\.\d+)?)\s*(?:mm\s*)?(?:dia(?:meter)?\s*)?(?:bearing\s+)?(?:seat|counterbore|spot ?face)\b", request, re.I):
        if not any(abs(x["diameter"] - float(seat)) <= 0.15 for x in m["holes"]):
            problems.append(f"The {seat} mm seat (counterbore) is missing. Make it together with its hole: "
                            f"smlib.drill(body, points, hole_d, seat_d={seat}, seat_depth=...).")
    if str(plan.get("process", "")).lower().startswith("spin") and m.get("centre_open") is False and \
            re.search(r"outlet|funnel|open (?:at the )?bottom|hole (?:in|at|through) the (?:(?:centre|center|middle) of the )?bottom", request, re.I):
        problems.append("The bottom is closed, but the request asks for an opening there. Pass bottom_hole=<its diameter> to "
                        "smlib.spun_cup (hopper or funnel: bottom_diameter and bottom_hole both the outlet diameter).")
    if str(plan.get("process", "")).lower().startswith("spin"):
        deep = re.search(r"(\d+(?:\.\d+)?)\s*(?:mm\s*)?(?:deep|depth|high|tall)\b", request, re.I)
        if deep and m["bbox_mm"][2] < float(deep.group(1)) - 0.5:
            problems.append(f"The part is {m['bbox_mm'][2]} mm high but should be {deep.group(1)} mm deep. A cone with an outlet needs "
                            "bottom_diameter AND bottom_hole equal to the outlet diameter in smlib.spun_cup, else the tip is cut off.")
    t = plan.get("thickness")
    ti = (m.get("info") or {}).get("thickness_mm")
    if t and not ti and m.get("area_mm2") and float(m["volume_mm3"]) > 2 * float(t) * m["area_mm2"] / 2:
        problems.append(f"The part is much too solid: with {t} mm walls it should be hollow or thin, but it holds "
                        f"{round(m['volume_mm3'])} mm3 of material. Cut the inside out (box: .faces('>Z').shell(-{t})).")
    if t and ti and not close(float(ti), float(t), 0.05, 0.01):
        problems.append(f"Material thickness is {ti} mm but should be {t} mm.")
    return problems


HINTS = [
    ("'fV'", "pushPoints()/rarray points must be (x, y) pairs. For holes in smlib.bent_bracket pass "
             "holes=[(leg, u, v, d), ...] to bent_bracket itself and do not call .hole()."),
    ("BRep_API: command not done", "A fillet/chamfer/shell failed: use a smaller radius, fewer edges, or drop it."),
    ("requires that edges be selected", "The edge selector matched nothing. For the outer top edge of a round part use "
     ".faces('>Z').edges(cq.selectors.RadiusNthSelector(-1)).chamfer(c). If it still fails, leave the chamfer out."),
    ("no suitable edges for chamfer", "The edge selector matched nothing. Round parts have no '|Z' edges: for the outer "
     "top edge use .faces('>Z').edges(cq.selectors.RadiusNthSelector(-1)).chamfer(c), as a separate step at the end."),
    ("No pending wires", "Draw a closed sketch (e.g. .rect/.circle or .polyline(...).close()) before extrude/revolve."),
    ("Cannot find a solid on the stack", "The operation needs a solid first: create the base body before cutting or selecting faces."),
    ("to vector", "Wrong argument type: .move()/.center() take numbers, not shapes. To cut holes use "
                  ".pushPoints([(x, y), ...]).hole(d), or the smlib.plate / round_plate helpers."),
    ("round_plate() got an unexpected", "round_plate makes a round disc. For a rectangular or square plate use "
     "smlib.plate(length, width, t, corner_radius=r, bore=centre_hole_d, holes=[(x, y, d), ...])."),
    ("object has no attribute 'holes'", "There is no .holes(). Use body = smlib.drill(body, [(x, y), ...], d)."),
    ("round_plate() got multiple values", "round_plate makes a round disc: round_plate(diameter, t, bore=...). For a "
     "rectangular plate use smlib.plate(length, width, t, holes=[...], bore=centre_hole_d)."),
    ("comprehension target", "Wrap tuples in a list comprehension in parentheses: [(x, y, d) for x in xs]."),
    ("is not allowed", "Only cadquery, math, numpy and smlib can be imported; assign the part to `result` and do not export."),
]


def hint(m):
    text = (m.get("error") or "") + (m.get("trace") or "")
    tips = [h for k, h in HINTS if k in text]
    return ("\nHint: " + " ".join(tips)) if tips else ""


def holes_text(holes, x="× Ø"):
    out = []
    for h in holes:
        b = h.get("blind", 0)
        for k, what in ((h["count"] - b, ""), (b, " (blind or counterbore)")):
            if k:
                out.append(f"{k} {x}{h['diameter']:g}{what}")
    return ", ".join(out) or "none"


def measured_text(m):
    holes = holes_text(m["holes"], "x dia ")
    s = f"bbox X {m['bbox_mm'][0]} x Y {m['bbox_mm'][1]} x Z {m['bbox_mm'][2]} mm, holes: {holes}"
    info = m.get("info") or {}
    if info.get("thickness_mm"):
        s += f", wall {info['thickness_mm']} mm"
    return s


def wait_for_gpu(conf, log):
    """Before the model loads: wait while another program holds the graphics card."""
    need = int(conf.get("min_free_vram_mb") or 0)
    if not need or model_loaded(conf):
        return
    deadline = time.time() + 60 * float(conf.get("gpu_wait_min") or 0)
    told = False
    while True:
        free = gpu_free_mb()
        if free is None or free >= need:
            if told:
                log(f"GPU free again ({free} MB)")
            return
        if time.time() > deadline:
            log(f"Still only {free} MB VRAM free after {conf['gpu_wait_min']} min, trying anyway")
            return
        if not told:
            log(f"Waiting for GPU: {free} MB VRAM free, the model needs about {need} MB "
                     "(close ComfyUI or unload the other model in LM Studio)")
            told = True
        time.sleep(30)


# ------------------------------------------------------------------ the loop
class Job:
    def __init__(self, request, outdir, conf=None, log=None, spec=None):
        """spec = sizes confirmed from a drawing (see drawing.py). With them the part is built without the model,
        unless spec["extra"] names something that only the model can add."""
        self.request = request.strip()
        self.spec = spec
        self.outdir = outdir
        self.conf = conf or load_conf()
        self.log_cb = log
        self.lines = []
        os.makedirs(outdir, exist_ok=True)

    def log(self, msg):
        line = f"{datetime.datetime.now():%H:%M:%S} {msg}"
        self.lines.append(line)
        with open(os.path.join(self.outdir, "log.txt"), "a", encoding="utf-8") as f:
            f.write(line + "\n")
        if self.log_cb:
            self.log_cb(line)
        else:
            print(line, flush=True)

    def code_targets(self):
        """What the code model is told will be checked (the bbox guess stays with the checker)."""
        return {k: self.plan.get(k) for k in ("thickness", "holes") if self.plan.get(k)}

    def is_sheet(self):
        """Folded or spun from sheet? Then the bend and spinning helpers are needed."""
        return (str(self.plan.get("process", "")).lower().startswith(("sheet", "spin")) or
                bool(re.search(r"\b(bent|bends?|folded|spun|spinning|sheet[- ]?metal|[LZU][- ]?(bracket|channel|profile)|hat channel)\b", self.request, re.I)))

    def code_prompt(self):
        return SHEET_PROMPT if self.is_sheet() else SOLID_PROMPT

    def run_code(self, code, attempt_dir):
        os.makedirs(attempt_dir, exist_ok=True)
        script = os.path.join(attempt_dir, "part.py")
        open(script, "w", encoding="utf-8").write(code)
        env = dict(os.environ, CADFORGE_TITLE=self.plan.get("name", "part"))
        try:
            subprocess.run([sys.executable, "-I", os.path.join(HERE, "runner.py"), script, attempt_dir], cwd=attempt_dir, stdin=subprocess.DEVNULL,
                           capture_output=True, text=True, timeout=self.conf["run_timeout_s"], env=env)
        except subprocess.TimeoutExpired:
            return {"ok": False, "error": f"the script took longer than {self.conf['run_timeout_s']} s (too complex? avoid huge patterns or tiny fillets)"}
        try:
            return json.load(open(os.path.join(attempt_dir, "measure.json")))
        except Exception:
            return {"ok": False, "error": "runner crashed without a result"}

    def vision_review(self, png):
        img = base64.b64encode(open(png, "rb").read()).decode()
        prompt = VISION_PROMPT.format(request=self.request, measured=measured_text(self.m))
        msgs = [{"role": "user", "content": [
            {"type": "text", "text": prompt},
            {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{img}"}}]}]
        text = chat(self.conf, msgs, model=self.conf["vision_model"], max_tokens=600, temperature=0.1, schema=VISION_SCHEMA)
        return extract_json(text)

    def wait_for_gpu(self):
        wait_for_gpu(self.conf, self.log)

    def to_inbox(self, name, files):
        d = self.conf.get("inbox_dir")
        if not d:
            return None
        try:
            os.makedirs(d, exist_ok=True)
            stem = f"{datetime.datetime.now():%Y-%m-%d %H%M} {name}"
            for src, ext in ((f"{name}.step", ".step"), ("views.png", ".png"), ("report.md", ".md")):
                shutil.copy(os.path.join(self.outdir, src), os.path.join(d, stem + ext))
            return os.path.join(d, stem + ".step")
        except Exception as e:
            self.log(f"Could not copy to the inbox folder ({e})")
            return None

    def make_plan(self, turned, legs):
        """Step 1: what the finished part is measured against."""
        c = self.conf
        total = sum(b for _, b in turned)
        self.plan = None
        for attempt in range(3):
            try:
                self.plan = extract_json(chat(c, [{"role": "system", "content": PLAN_PROMPT},
                                                  {"role": "user", "content": self.request}],
                                              max_tokens=900, schema=PLAN_SCHEMA, temperature=0.0 if attempt else None))
                break
            except Exception as e:
                self.log(f"Plan step try {attempt + 1} failed ({e})")
        if self.plan is None:
            self.log("Continuing without targets")
            self.plan = {"name": "part", "summary": self.request[:80]}
        self.plan["name"] = re.sub(r"[^A-Za-z0-9_-]+", "-", str(self.plan.get("name") or "part")).strip("-")[:40] or "part"
        if str(self.plan.get("process", "")).lower().startswith("spin"):
            self.plan["bbox"] = None      # datum / flange / wall make the envelope guess unreliable
        nums = {float(x) for x in re.findall(r"\d+(?:\.\d+)?", self.request)}
        if self.plan.get("bbox") and not all(isinstance(v, (int, float)) and float(v) in nums for v in self.plan["bbox"]):
            self.plan["bbox"] = None      # a derived envelope from a small model is too often wrong
        if self.plan.get("bbox"):         # "60 x 60 x 40" when 60 was said once is a guess too (round parts aside)
            say = [float(x) for x in re.findall(r"\d+(?:\.\d+)?", self.request)]
            if "sheet" in str(self.plan.get("process", "")).lower() and any(self.plan["bbox"].count(v) > say.count(float(v)) for v in self.plan["bbox"]):
                self.plan["bbox"] = None
        said = stated_holes(self.request)
        if not self.is_sheet():
            said = {**stated_bores(self.request), **said}
        if said:
            holes = [h for h in (self.plan.get("holes") or []) if isinstance(h, dict) and "diameter" in h]
            for h in holes:
                try:
                    d = float(h["diameter"])
                except (TypeError, ValueError):
                    continue
                if d in said and said[d] != h.get("count"):
                    h["count"] = said[d]          # the request's own words beat the model's reading
            for d, n in said.items():
                if not any(abs(float(h.get("diameter", -1)) - d) < 1e-6 for h in holes):
                    holes.append({"diameter": d, "count": n})
            self.plan["holes"] = holes
        th = self.plan.get("thickness")
        if self.plan.get("bbox") and th and "sheet" in str(self.plan.get("process", "")).lower() \
                and any(abs(float(v) - float(th)) < 1e-6 for v in self.plan["bbox"]):
            self.plan["bbox"] = None      # sheet thickness is never an envelope size of a bent part
        if legs and th:                   # a Z is as deep as both flanges less one thickness
            wide = re.search(r"(\d+(?:\.\d+)?)\s*(?:mm\s*)?(?:wide|width)|(?:wide|width)\s*:?\s*(\d+(?:\.\d+)?)", self.request, re.I)
            if wide:
                self.plan["bbox"] = [round(float(legs[1]) + float(legs[3]) - float(th), 3), float(legs[2]), float(wide.group(1) or wide.group(2))]
        if self.plan.get("bbox") and len(set(self.plan["bbox"])) == 3 and not self.is_sheet() and \
                re.search(r"\b(outer|outside|external) diameter|\b(shaft|bushing|sleeve|spacer|pin|ring)\b", self.request, re.I):
            self.plan["bbox"] = None      # a round part has two equal sizes, so this guess is wrong
        if re.search(r"\bhex|across (the )?flats|\bA/F\b", self.request, re.I):
            self.plan["bbox"] = None      # a hexagon is wider across its corners than the size he gives
        if re.search(r"thread|tapped|\btap\b", self.request, re.I):
            for h in self.plan.get("holes") or []:       # a threaded hole is drawn at its tap drill size
                size = f"{h.get('diameter', 0):g}"
                for m_size, drill in TAP_DRILL.items():
                    if re.search(rf"\bM{m_size}\b", self.request) and float(m_size) <= float(size) <= 1.25 * float(m_size):
                        h["diameter"] = drill
        if turned and not self.is_sheet():
            self.plan["bbox"] = [max(a for a, _ in turned)] * 2 + [total]
        self.plan["assumptions"] = [str(a) for a in self.plan.get("assumptions") or [] if len(str(a)) <= 220]   # longer ones are the model thinking aloud

    def run(self):
        c = self.conf
        t0 = time.time()
        open(os.path.join(self.outdir, "request.txt"), "w", encoding="utf-8").write(self.request)
        self.log(f"Request: {self.request}")
        start = None
        if self.spec:
            import drawing
            try:
                start, self.plan = drawing.build(self.spec)
            except ValueError as e:
                self.original_request, self.plan = self.request, {"name": "part", "summary": self.request[:80]}
                self.log(f"These sizes do not work: {e}")
                return self.publish("failed", None, t0, why=f"These sizes do not work: {e}.")
            if not str(self.spec.get("extra") or "").strip():
                return self.exact(start, t0)
        self.wait_for_gpu()
        self.original_request = self.request
        if c.get("translate") and re.search(r"[\u0400-\u04FF]", self.request):
            try:
                en = chat(c, [{"role": "system", "content": TRANSLATE_PROMPT}, {"role": "user", "content": self.request}],
                          max_tokens=600, temperature=0.0)
                if en and len(re.findall(r"\d+(?:\.\d+)?", en)) >= len(re.findall(r"\d+(?:\.\d+)?", self.request)):
                    self.request = en.strip()
                    self.log(f"In English: {self.request}")
                else:
                    self.log("Translation lost some numbers, using the original text")
            except Exception as e:
                self.log(f"Translation failed ({e}), using the original text")
        if "\nChange:" in self.request:
            try:
                merged = chat(c, [{"role": "system", "content": MERGE_PROMPT}, {"role": "user", "content": self.request}],
                              max_tokens=600, temperature=0.0).strip()
                if merged and "Change:" not in merged:
                    self.request = merged
                    self.log(f"With the changes: {self.request}")
            except Exception as e:
                self.log(f"Could not merge the changes ({e}), using the text as it is")
        # "Z bracket 3 mm, 25/60/25": the short form drawings use, spelled out so it can't be misread
        zed = re.search(r"\bZ[- ]?(?:bracket|profile|section|bar)\b", self.request, re.I)
        legs = re.search(r"(?<![\d./])(\d+(?:\.\d+)?)\s*[/x×]\s*(\d+(?:\.\d+)?)\s*[/x×]\s*(\d+(?:\.\d+)?)(?![\d./])", self.request) if zed else None
        if legs:
            a, b, top = legs.groups()
            self.request = (self.request[:legs.start()] + f"{a} mm bottom flange, {b} mm web, {top} mm top flange (outside sizes)"
                            + self.request[legs.end():])
            self.request = re.sub(r"(?i)\b(?:an?|one) (\d+(?:\.\d+)?) mm hole in each flange", r"one \1 mm hole in the middle of each flange", self.request)
            self.log(f"Read as: {self.request}")
        self.stated = self.request            # what is added below is ours, not a size he gave
        turned = turned_sections(self.request)
        if turned:
            total = sum(b for _, b in turned)
            self.request += f" (Overall length {total:g} mm: each section starts where the one before it ends.)"
            self.log(f"Read as: {self.request}")
        if not start:
            self.make_plan(turned, legs)
        self.log("Targets: " + json.dumps({k: self.plan.get(k) for k in ("bbox", "thickness", "holes")}))

        best = None           # (score, attempt_dir, code, m, problems)
        self.seen_codes = set()
        self.fails, self.history = 0, []
        code, feedback = None, None
        vision_rounds, asked_unused, looked = 0, False, []
        status = "failed"
        for it in range(1, c["max_iters"] + 1):
            # 2. write or fix the code
            try:
                fresh = code is None or self.fails >= 2
                if fresh:
                    note = ("" if not start else "\n\nThis script already builds the part with the confirmed sizes. Keep it as it is and only add "
                            f"what is missing: {self.spec['extra']}\n```python\n{start}```")
                    if code is not None:
                        self.log(f"Attempt {it}: starting over with a fresh script")
                        self.fails = 0
                        note += ("\n\nEarlier attempts failed with: " + " | ".join(self.history[-3:])[:900] +
                                "\nAvoid those mistakes. Use simpler steps, or an smlib helper if one fits this kind of part.")
                        c = dict(c, temperature=min(0.7, c["temperature"] + 0.2))
                    reply = chat(c, [{"role": "system", "content": self.code_prompt()},
                                     {"role": "user", "content": self.request + "\n\nChecked afterwards: " +
                                      json.dumps(self.code_targets()) + note}])
                else:
                    reply = chat(c, [{"role": "system", "content": self.code_prompt()},
                                     {"role": "user", "content": FIX_PROMPT.format(
                                         request=self.request, plan=json.dumps(self.code_targets()), code=code,
                                         problems="\n".join("- " + p for p in feedback))}])
                if not fresh and "TARGET_WRONG" in reply and "```" not in reply:
                    why = reply.split("TARGET_WRONG", 1)[1].strip(" :\n")[:200]
                    joined = " ".join(feedback or [])
                    dropped = []
                    for key, marker in (("bbox", "Overall size"), ("holes", "through-hole"), ("thickness", "thickness")):
                        if marker in joined and self.plan.get(key):
                            self.plan[key] = None
                            dropped.append(key)
                    self.log(f"Attempt {it}: model says the target is wrong ({why}); dropped {dropped or 'nothing'}")
                    if dropped and self.m.get("ok"):
                        problems = check(self.plan, self.m, self.request)
                        if not problems:
                            best = (0, self.last_adir, code, self.m, [])
                            status = "done"
                            break
                        feedback = problems
                    continue
                try:
                    code = extract_code(reply)
                except ValueError:
                    os.makedirs(os.path.join(self.outdir, "attempts"), exist_ok=True)
                    open(os.path.join(self.outdir, "attempts", f"{it:02d}-reply.txt"), "w", encoding="utf-8").write(reply)
                    raise
            except Exception as e:
                self.log(f"Attempt {it}: model reply unusable ({e})")
                feedback = [f"Your reply could not be used: {e}. Reply with one ```python block."]
                if code is None:
                    continue
                continue
            if code in self.seen_codes and looked and best and best[2] == code:
                self.log(f"Attempt {it}: the model stands by its script; the reviewer's remark goes in the report")
                self.review_notes = looked
                best, status = (0, *best[1:]), "done"
                break
            looked = []
            if code in self.seen_codes:
                self.log(f"Attempt {it}: same script as before, asking for a different approach")
                self.fails += 1
                feedback = (feedback or []) + ["You sent exactly the same script again. It does not work. Take a DIFFERENT "
                                               "approach: rebuild the part with simpler CadQuery steps, or an smlib helper if one fits."]
                c = dict(c, temperature=min(0.8, c["temperature"] + 0.3))
                continue
            self.seen_codes.add(code)
            adir = os.path.join(self.outdir, "attempts", f"{it:02d}")
            self.m = m = self.run_code(code, adir)
            self.last_adir = adir
            # 3. run errors
            if not m.get("ok"):
                self.fails += 1
                self.history.append(str(m.get("error"))[:200])
                feedback = [f"Running the script failed: {m.get('error')}\n{m.get('trace', '')}" + hint(m)]
                self.log(f"Attempt {it}: error: {m.get('error')}")
                continue
            # 4. dimension checks
            problems = check(self.plan, m, self.request) + ([] if self.is_sheet() else missing_features(self.request, code))
            score = len(problems)
            if best is None or score <= best[0]:
                best = (score, adir, code, m, problems)
            if problems:
                self.fails += 1
                self.history.append(problems[0][:200])
                self.log(f"Attempt {it}: {len(problems)} check(s) failed: " + " | ".join(problems))
                feedback = problems
                continue
            self.log(f"Attempt {it}: dimension checks pass ({measured_text(m)})")
            unused = [] if self.is_sheet() or self.spec else unused_numbers(self.stated, code)
            if unused and not asked_unused:
                asked_unused = True               # asked once; after that it becomes a note for the person
                self.log(f"Attempt {it}: the script never uses {', '.join(unused)} from the request")
                best = (0.5, adir, code, m, [])
                feedback = [f"The request gives the size(s) {', '.join(unused)} but your script never uses them. Go through the "
                            "request size by size, put each one in a named variable and build that feature with it."]
                continue
            # 5. vision review
            self.review_notes = []
            if c.get("vision"):
                try:
                    rv = self.vision_review(os.path.join(adir, "views.png"))
                    issues = [str(x) for x in rv.get("issues") or [] if str(x).strip()]
                    if rv.get("matches") is False and issues:
                        self.log(f"Attempt {it}: vision review: " + " | ".join(issues))
                        # on solid parts the reviewer is wrong more often than right, and the numbers say more: only report it
                        if vision_rounds < c["max_vision_rounds"] and self.is_sheet():
                            vision_rounds += 1
                            looked = issues
                            feedback = ["(from looking at the rendered views) " + x for x in issues]
                            best = (0.5, adir, code, m, [])      # checks passed, keep as fallback
                            continue
                        self.review_notes = issues                # out of fix rounds: report them
                    else:
                        self.log(f"Attempt {it}: vision review OK")
                except Exception as e:
                    self.log(f"Vision review skipped ({e})")
            best = (0, adir, code, m, [])
            status = "done"
            break
        else:
            if best is not None and best[0] < 1:
                status = "done"   # checks passed; only the vision reviewer still had remarks

        return self.publish(status, best, t0)

    def exact(self, code, t0):
        """Confirmed sizes: one script, made by drawing.py, run and measured like any other."""
        self.original_request = self.stated = self.request
        self.log("Building from the confirmed sizes")
        adir = os.path.join(self.outdir, "attempts", "01")
        m = self.run_code(code, adir)
        if not m.get("ok"):
            self.log(f"These sizes do not make a solid: {m.get('error')}")
            return self.publish("failed", None, t0, why=f"These sizes do not make a solid: {str(m.get('error'))[:300]}")
        problems = check(self.plan, m)
        self.log("Measured: " + measured_text(m) + (". Not as confirmed: " + " | ".join(problems) if problems else ". Everything matches the confirmed sizes"))
        return self.publish("partial" if problems else "done", (len(problems), adir, code, m, problems), t0)

    def publish(self, status, best, t0, why=None):
        """Step 6: put the best attempt and its report in the job folder."""
        c = self.conf
        report = {"request": self.request, "plan": self.plan,
                  "original_request": self.original_request if self.original_request != self.request else None, "status": status,
                  "seconds": round(time.time() - t0), "model": c["model"]}
        if best is None:
            report["error"] = why or "no attempt produced a solid"
            if not why:
                self.log("No attempt produced a solid.")
        else:
            score, adir, code, m, problems = best
            left = [] if self.is_sheet() or self.spec else unused_numbers(self.stated, code)
            unused_notes = [f"these sizes are not used in the script: {', '.join(left)}"] if left else []
            name = self.plan["name"]
            for src, dst in (("part.step", f"{name}.step"), ("part.stl", f"{name}.stl"), ("views.png", "views.png")):
                shutil.copy(os.path.join(adir, src), os.path.join(self.outdir, dst))
            open(os.path.join(self.outdir, f"{name}.py"), "w", encoding="utf-8").write(code)
            report.update({"files": [f"{name}.step", f"{name}.stl", "views.png", f"{name}.py"],
                           "measured": m, "open_problems": problems, "attempt": os.path.basename(adir),
                           "reviewer_notes": getattr(self, "review_notes", []) + unused_notes})
            if status != "done":
                report["status"] = "partial"
        json.dump(report, open(os.path.join(self.outdir, "report.json"), "w", encoding="utf-8"), indent=1)
        open(os.path.join(self.outdir, "report.md"), "w", encoding="utf-8").write(report_md(report))
        if best is not None:
            report["inbox"] = self.to_inbox(self.plan["name"], report["files"])
            if report["inbox"]:
                self.log(f"Copied to {report['inbox']}")
                json.dump(report, open(os.path.join(self.outdir, "report.json"), "w", encoding="utf-8"), indent=1)
        self.log(f"Finished: {report['status']} in {report['seconds']} s")
        return report


def report_md(r):
    out = [f"# {r['plan'].get('name', 'part')}", "", f"**Request:** {r['request']}", ""] + (
           [f"**Original:** {r['original_request']}", ""] if r.get("original_request") else []) + [
           f"**Status:** {r['status']} ({r['seconds']} s)", ""]
    m = r.get("measured")
    if m:
        out += [f"- Size: {m['bbox_mm'][0]} x {m['bbox_mm'][1]} x {m['bbox_mm'][2]} mm",
                f"- Volume: {m['volume_mm3']} mm³ (steel ≈ {m['volume_mm3'] * 7.85e-6:.3f} kg, aluminium ≈ {m['volume_mm3'] * 2.7e-6:.3f} kg, plastic ≈ {m['volume_mm3'] * 1.2e-6:.3f} kg)",
                f"- Holes: {holes_text(m['holes'])}"]
        info = m.get("info") or {}
        if info.get("blank_diameter_mm"):
            out.append(f"- Spinning blank: Ø{info['blank_diameter_mm']} mm ({info['blank_note']})")
        if info.get("flat_blank_mm"):
            fb = info["flat_blank_mm"]
            out.append(f"- Flat blank: {fb[0]} × {fb[1]} mm, K={info['k_factor']}, inner radius {info['inner_bend_radius_mm']} mm ({info['flat_note']})")
    for a in r["plan"].get("assumptions") or []:
        out.append(f"- Assumed: {a}")
    for p in r.get("open_problems") or []:
        out.append(f"- Open problem: {p}")
    for p in r.get("reviewer_notes") or []:
        out.append(f"- Vision reviewer says (check it): {p}")
    if r.get("files"):
        out += ["", "Files: " + ", ".join(r["files"])]
    return "\n".join(out) + "\n"


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("request", nargs="?")
    ap.add_argument("--file")
    ap.add_argument("--out")
    ap.add_argument("--no-vision", action="store_true")
    a = ap.parse_args()
    text = open(a.file, encoding="utf-8").read() if a.file else a.request
    if not text:
        ap.error("give a request or --file")
    conf = load_conf()
    if a.no_vision:
        conf["vision"] = False
    out = a.out or os.path.join(conf["jobs_dir"], datetime.datetime.now().strftime("%Y%m%d-%H%M%S"))
    r = Job(text, out, conf).run()
    print(json.dumps({k: r.get(k) for k in ("status", "files", "open_problems")}, indent=1))
    print("Output:", out)


if __name__ == "__main__":
    main()
