"""runner - execute one model-written CadQuery script in a separate process.

    python -I runner.py <script.py> <outdir>

The script is written by a language model, so it is treated as untrusted. Three layers:
  1. check_script   refuses the source before it runs: other imports, underscore names, file and
                    import/export calls, classes, match statements, changing attributes
  2. small modules  the script never gets the real cadquery, numpy, math or smlib module, only a
                    stand-in with the geometry names in it, and a short list of built-ins
  3. audit hook     while the script runs Python itself refuses files outside its own folders,
                    other programs, the network, ctypes and the registry
This keeps mistakes and simple tricks away. It is not a virtual machine: only let people you trust send jobs.

Then it writes into outdir:  part.step  part.stl  views.png  measure.json
On failure measure.json holds {"ok": false, "error": "..."} and the exit code is 1.
"""
import ast, builtins, json, math, os, sys, traceback, types

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

ALLOWED_IMPORTS = {"cadquery", "cadquery.selectors", "math", "numpy", "smlib"}
BUILTINS = ("abs all any bool dict divmod enumerate filter float frozenset hasattr int isinstance iter len list map max min next "
            "pow print range repr reversed round set slice sorted str sum tuple zip True False None "
            "ArithmeticError AssertionError AttributeError Exception IndexError KeyError NameError NotImplementedError "
            "RuntimeError StopIteration TypeError ValueError ZeroDivisionError").split()
CQ_NAMES = ("BoundBox CQ Compound DirectionMinMaxSelector DirectionSelector Edge Face Location Matrix NearestToPointSelector "
            "ParallelDirSelector PerpendicularDirSelector Plane Selector Shape Shell Sketch Solid StringSyntaxSelector "
            "TypeSelector Vector Vertex Wire Workplane sortWiresByBuildOrder").split()
NP_NAMES = ("abs absolute add allclose append arange arccos arcsin arctan arctan2 argmax argmin argsort array array_equal asarray "
            "ceil clip column_stack concatenate cos cosh cross cumsum deg2rad degrees diff divide dot e empty exp eye flip float64 "
            "floor full full_like hstack hypot inf int64 interp isclose isfinite isnan linspace log log10 log2 logspace matmul max "
            "maximum mean median meshgrid min minimum mod multiply nan ndarray ones ones_like outer pi polyfit polyval power prod "
            "rad2deg radians repeat reshape roll round sign sin sinh sort sqrt square stack std subtract sum tan tanh tile "
            "transpose unique vstack where zeros zeros_like").split()
BANNED_ATTRS = {"save", "load", "loads", "dump", "dumps", "tofile", "fromfile", "ctypes", "data", "base", "dtype", "strides", "view",
                "getfield", "setfield", "setflags", "wrapped", "toOCC", "toSvg", "toVtkPolyData", "format", "format_map", "with_traceback"}
BANNED_STARTS = ("_", "export", "import", "gi_", "cr_", "ag_", "f_", "tb_", "co_", "func_")
BANNED_KEYWORDS = {"fontPath"}


def check_script(src):
    if len(src) > 100_000:
        raise ValueError("the script is too long")
    for node in ast.walk(ast.parse(src)):
        if isinstance(node, ast.Import):
            for a in node.names:
                if a.name not in ALLOWED_IMPORTS:
                    raise ValueError(f"import of '{a.name}' is not allowed (use cadquery, math, numpy, smlib)")
        elif isinstance(node, ast.ImportFrom):
            if (node.module or "") not in ALLOWED_IMPORTS or node.level or any(a.name.startswith(("_", "*")) for a in node.names):
                raise ValueError(f"import from '{node.module}' is not allowed")
        elif isinstance(node, ast.Name):
            if node.id.startswith("__"):
                raise ValueError(f"'{node.id}' is not allowed")
        elif isinstance(node, ast.Attribute):
            if node.attr in BANNED_ATTRS or node.attr.startswith(BANNED_STARTS):
                hint = ": just assign the part to `result`; CadForge exports it" if "xport" in node.attr or node.attr == "save" else \
                       ": use an f-string" if node.attr == "format" else ""
                raise ValueError(f"'.{node.attr}' is not allowed{hint}")
            if not isinstance(node.ctx, ast.Load):
                raise ValueError(f"changing the attribute '.{node.attr}' is not allowed")
        elif isinstance(node, ast.keyword):
            if node.arg in BANNED_KEYWORDS:
                raise ValueError(f"'{node.arg}=' is not allowed")
        elif isinstance(node, (ast.Global, ast.Nonlocal, ast.AsyncFunctionDef, ast.Await, ast.ClassDef, ast.Match)):
            raise ValueError("global, nonlocal, async, class and match are not allowed: write plain steps and functions")


def stand_in(module, names):
    """An object that has only these names of a module, so a script can't walk from cadquery or numpy to os."""
    return types.SimpleNamespace(**{n: getattr(module, n) for n in names if hasattr(module, n)
                                    and not isinstance(getattr(module, n), types.ModuleType)})


def stand_ins():
    import cadquery as cq
    import numpy as np
    import smlib
    cqs = stand_in(cq, CQ_NAMES)
    cqs.selectors = stand_in(cq.selectors, [n for n in dir(cq.selectors) if n.endswith("Selector")])
    nps = stand_in(np, NP_NAMES)
    nps.linalg = types.SimpleNamespace(norm=np.linalg.norm, inv=np.linalg.inv, solve=np.linalg.solve, det=np.linalg.det)
    return {"cadquery": cqs, "cadquery.selectors": cqs.selectors, "numpy": nps,
            "math": stand_in(math, [n for n in dir(math) if not n.startswith("_")]),
            "smlib": stand_in(smlib, [n for n in dir(smlib) if not n.startswith("_") and
                                      getattr(getattr(smlib, n), "__module__", None) == "smlib"])}


def no_font_files():
    """Text may use installed fonts by name. A path could point at another computer (\\\\server\\share)."""
    import cadquery as cq
    make = cq.Compound.makeText.__func__

    def make_text(cls, text, size, height, font="Arial", fontPath=None, *a, **k):
        return make(cls, text, size, height, font, None, *a, **k)
    cq.Compound.makeText = classmethod(make_text)


class Guard:
    """While on, Python refuses what a geometry script never needs. An audit hook can't be taken off again."""
    BLOCK = {"subprocess", "socket", "ctypes", "winreg", "shutil", "urllib", "http", "ftplib", "smtplib", "imaplib", "poplib", "telnetlib",
             "webbrowser", "pty", "sqlite3", "tempfile", "mmap", "signal", "syslog", "_winapi", "msvcrt", "fcntl", "resource", "gc",
             "code", "pdb", "setopencodehook", "cpython"}
    LOOK = {"os.listdir", "os.scandir"}                # Python itself does this when it loads a module late

    def __init__(self):
        self.on = False
        roots = {sys.prefix, sys.base_prefix, sys.exec_prefix, HERE}
        self.roots = [os.path.normcase(os.path.realpath(r)) + os.sep for r in roots]
        sys.addaudithook(self.hook)

    def ours(self, path):
        if isinstance(path, bytes):
            path = os.fsdecode(path)
        if not isinstance(path, str) or path.startswith(("\\\\", "//")):
            return False
        full = os.path.normcase(os.path.abspath(path)) + os.sep
        return any(full.startswith(r) for r in self.roots)

    def hook(self, event, args):
        if not self.on:
            return
        ok = True
        if event == "open":
            path, mode, flags = args
            writes = (flags or 0) & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND)
            ok = self.ours(path) and not writes and not set(mode or "r") & set("wax+")
        elif event in self.LOOK:
            ok = self.ours(args[0])
        elif event.split(".")[0] in self.BLOCK or event.startswith("os."):
            ok = False
        if not ok:
            raise PermissionError(f"a part script may not do this ({event})")


GUARD = None


def run_script(src):
    global GUARD
    import cadquery as cq
    import smlib
    mods = stand_ins()
    no_font_files()
    smlib.PART_INFO.clear()
    safe = {k: getattr(builtins, k) for k in BUILTINS}

    def safe_import(name, globals=None, locals=None, fromlist=(), level=0):
        if name not in mods or level:
            raise ImportError(f"import of '{name}' is not allowed")
        return mods[name] if fromlist else mods[name.split(".")[0]]
    safe["__import__"] = safe_import
    g = {"__builtins__": safe, "__name__": "part", "cq": mods["cadquery"], "smlib": mods["smlib"], "math": mods["math"]}
    code = compile(src, "part.py", "exec")
    GUARD = GUARD or Guard()
    GUARD.on = True
    try:
        exec(code, g)
    finally:
        GUARD.on = False
    if "result" not in g:
        raise ValueError("the script must assign the final part to a variable named `result`")
    res = g["result"]
    if isinstance(res, cq.Workplane):
        vals = [v for v in res.vals() if isinstance(v, cq.Shape)]
        if not vals:
            raise ValueError("`result` is a Workplane with no solid on the stack")
        shape = vals[0] if len(vals) == 1 else cq.Compound.makeCompound(vals)
    elif isinstance(res, cq.Shape):
        shape = res
    else:
        raise ValueError(f"`result` must be a cq.Workplane or cq.Shape, got {type(res).__name__}")
    return shape, dict(smlib.PART_INFO)


# ------------------------------------------------------------------ measuring
def find_holes(shape):
    """Round holes = concave cylindrical faces grouped by axis, 360 deg around."""
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.BRepGProp import BRepGProp_Face
    from OCP.BRepTools import BRepTools
    from OCP.gp import gp_Pnt, gp_Vec
    groups = {}
    for f in shape.Faces():
        if f.geomType() != "CYLINDER":
            continue
        surf = BRepAdaptor_Surface(f.wrapped)
        cyl = surf.Cylinder()
        r = cyl.Radius()
        ax = cyl.Axis()
        loc, d = ax.Location(), ax.Direction()
        umin, umax, vmin, vmax = BRepTools.UVBounds_s(f.wrapped)
        u, v = (umin + umax) / 2, (vmin + vmax) / 2
        p, n = gp_Pnt(), gp_Vec()
        BRepGProp_Face(f.wrapped).Normal(u, v, p, n)
        # vector from axis to the point, perpendicular to the axis
        w = gp_Vec(loc, p)
        w = w - gp_Vec(d) * w.Dot(gp_Vec(d))
        concave = n.Dot(w) < 0
        if not concave:
            continue
        # canonical axis key: direction (sign-free) and the axis point closest to origin
        dv = (d.X(), d.Y(), d.Z())
        if max(dv, key=abs) < 0:
            dv = tuple(-c for c in dv)
        o = gp_Vec(loc.X(), loc.Y(), loc.Z())
        o = o - gp_Vec(*dv) * o.Dot(gp_Vec(*dv))
        c = f.Center()
        along = round(c.x * dv[0] + c.y * dv[1] + c.z * dv[2], 0)     # coaxial holes in different walls
        key = (round(r, 2),) + tuple(round(x, 2) for x in dv) + tuple(round(x, 1) for x in (o.X(), o.Y(), o.Z())) + (along,)
        g = groups.setdefault(key, [0.0, (round(c.x, 1), round(c.y, 1), round(c.z, 1)), r, (loc, d, vmin, vmax)])
        g[0] += abs(umax - umin)
    def stops_inside(r, geo):
        """True for blind holes and counterbores: just past one end there is material all around."""
        import cadquery as cq
        loc, d, v0, v1 = geo
        ax = cq.Vector(d.X(), d.Y(), d.Z())
        side = ax.cross(cq.Vector(1, 0, 0) if abs(d.X()) < 0.9 else cq.Vector(0, 1, 0)).normalized()
        up = ax.cross(side)
        solids = shape.Solids()
        for v in (min(v0, v1) - 0.1, max(v0, v1) + 0.1):
            pts = [cq.Vector(loc.X(), loc.Y(), loc.Z()) + ax * v + (side * math.cos(a) + up * math.sin(a)) * (0.95 * r) for a in (0.3, 1.9, 3.4, 5.0)]
            if all(any(s.isInside(p) for s in solids) for p in pts):
                return True
        return False

    holes, blind = {}, {}
    for key, (span, centre, r, geo) in groups.items():
        if span >= 2 * math.pi * 0.85:              # a keyway may cut a piece out of a bore
            dia = round(2 * key[0], 2)
            holes.setdefault(dia, []).append(centre)
            blind[dia] = blind.get(dia, 0) + stops_inside(r, geo)
    return [{"diameter": d, "count": len(c), "blind": blind[d], "at": sorted(c)[:24]} for d, c in sorted(holes.items())]


def centre_open(shape, bb):
    """True when a thin wire along the Z axis passes through the part without touching it (an outlet, a bore)."""
    import cadquery as cq
    wire = cq.Workplane("XY").workplane(offset=bb.zmin - 1).circle(0.05).extrude(bb.zlen + 2).val()
    try:
        return shape.intersect(wire).Volume() < 1e-6
    except Exception:
        return None


def measure(shape, info):
    bb = shape.BoundingBox()
    solids = shape.Solids()
    return {
        "ok": True,
        "valid": bool(shape.isValid()),
        "solids": len(solids),
        "bbox_mm": [round(bb.xlen, 2), round(bb.ylen, 2), round(bb.zlen, 2)],
        "bbox_min": [round(bb.xmin, 2), round(bb.ymin, 2), round(bb.zmin, 2)],
        "volume_mm3": round(shape.Volume(), 1),
        "area_mm2": round(shape.Area(), 1),
        "faces": len(shape.Faces()),
        "holes": find_holes(shape),
        "centre_open": centre_open(shape, bb),
        "info": info,
    }


# ------------------------------------------------------------------ rendering
def render(shape, path, title="", bbox=None):
    import numpy as np
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from mpl_toolkits.mplot3d.art3d import Poly3DCollection

    bb = shape.BoundingBox()
    tol = max(0.05, 0.002 * max(bb.xlen, bb.ylen, bb.zlen))
    verts, tris = shape.tessellate(tol, 0.3)
    V = np.array([(v.x, v.y, v.z) for v in verts])
    T = np.array(tris)
    P = V[T]
    nrm = np.cross(P[:, 1] - P[:, 0], P[:, 2] - P[:, 0])
    nrm /= np.linalg.norm(nrm, axis=1, keepdims=True) + 1e-12
    edges = []
    for e in shape.Edges():
        pts = e.positions([i / 24 for i in range(25)]) if e.geomType() != "LINE" else [e.startPoint(), e.endPoint()]
        edges.append(np.array([(p.x, p.y, p.z) for p in pts]))

    views = [("Isometric", 28, -55), ("Front (looking +Y)", 0, -90),
             ("Top (looking -Z)", 90, -90), ("Right (looking -X)", 0, 0)]
    fig = plt.figure(figsize=(8, 8), dpi=96)
    lo, hi = V.min(axis=0), V.max(axis=0)
    c, half = (lo + hi) / 2, max(hi - lo) / 2 * 1.05 + 1e-6
    for i, (name, elev, azim) in enumerate(views):
        ax = fig.add_subplot(2, 2, i + 1, projection="3d")
        ax.view_init(elev=elev, azim=azim)
        if hasattr(ax, "set_proj_type"):
            ax.set_proj_type("ortho")
        e, a = math.radians(elev), math.radians(azim)
        cam = np.array([math.cos(e) * math.cos(a), math.cos(e) * math.sin(a), math.sin(e)])
        light = cam + np.array([0.3, -0.2, 0.6])
        light /= np.linalg.norm(light)
        shade = 0.35 + 0.65 * np.abs(nrm @ light)
        col = np.stack([0.55 * shade, 0.65 * shade, 0.78 * shade, np.ones_like(shade)], axis=1)
        pc = Poly3DCollection(P, facecolors=col, edgecolors="none")
        ax.add_collection3d(pc)
        for ed in edges:
            ax.plot(ed[:, 0], ed[:, 1], ed[:, 2], color="black", linewidth=0.5)
        ax.set_xlim(c[0] - half, c[0] + half)
        ax.set_ylim(c[1] - half, c[1] + half)
        ax.set_zlim(c[2] - half, c[2] + half)
        ax.set_box_aspect((1, 1, 1))
        ax.set_xlabel("X"); ax.set_ylabel("Y"); ax.set_zlabel("Z")
        ax.tick_params(labelsize=6)
        ax.set_title(name, fontsize=9)
    bx = bbox or [bb.xlen, bb.ylen, bb.zlen]
    fig.suptitle(f"{title}\nbounding box X {bx[0]:.1f} x Y {bx[1]:.1f} x Z {bx[2]:.1f} mm", fontsize=10)
    fig.tight_layout()
    fig.savefig(path)
    plt.close(fig)


def main():
    script, outdir = sys.argv[1], sys.argv[2]
    os.makedirs(outdir, exist_ok=True)
    mpath = os.path.join(outdir, "measure.json")
    try:
        src = open(script, encoding="utf-8").read()
        check_script(src)
        shape, info = run_script(src)
        m = measure(shape, info)
        import cadquery as cq
        cq.exporters.export(shape, os.path.join(outdir, "part.step"))
        cq.exporters.export(shape, os.path.join(outdir, "part.stl"), tolerance=0.05, angularTolerance=0.2)
        render(shape, os.path.join(outdir, "views.png"), title=os.environ.get("CADFORGE_TITLE", "")[:80], bbox=m["bbox_mm"])
        json.dump(m, open(mpath, "w"), indent=1)
        print(json.dumps(m))
    except Exception as e:
        tb = traceback.format_exc()
        # keep only the frames from the model's own script plus the error itself
        lines = [l for l in tb.splitlines() if 'File "part.py"' in l or not l.startswith("  File")]
        err = f"{type(e).__name__}: {e}"
        json.dump({"ok": False, "error": err, "trace": "\n".join(lines[-12:])}, open(mpath, "w"), indent=1)
        print(err, file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
