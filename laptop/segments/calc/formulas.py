"""formulas - the sums of a metal shop: bends, spinning blanks, weight and cost. Plain Python, no model, no network. Sizes in mm.

Every function takes a dict of inputs and the tables, and returns a dict:
  title, main [label, value], facts [[label, value]], notes [text], warn [text], and the raw numbers for the chat and the cost page.
A problem the person can fix is a ValueError that says what to change.

Where the formulas come from
  bends     DIN 6935: neutral line at k/2 of the thickness, k = 0.65 + 0.5 lg(r/s) up to r/s = 5, then 1. K-factor = k/2.
  force     F = 1.42 Rm s2 L / V for air bending to 90 degrees; shortest leg about 0.7 V; V about 8 s. Workshop rules, not a press maker's chart.
  spinning  equal volume: the surface of the middle layer (Pappus), times the thickness, is the blank. Shear spinning: s1 = s0 sin(half cone angle).
"""
import math, re

# Density in kg/dm3; rm = upper end of the usual tensile strength in N/mm2 (for the press force); rv = inner radius of an air bend as a part of V.
# Textbook values. No prices: those are the owner's.
MATERIALS = [
    {"name": "Steel S235", "density": 7.85, "rm": 510, "rv": 0.16}, {"name": "Steel S355", "density": 7.85, "rm": 630, "rv": 0.16},
    {"name": "Steel DC01", "density": 7.85, "rm": 410, "rv": 0.16}, {"name": "Stainless 1.4301 (304)", "density": 7.9, "rm": 750, "rv": 0.2},
    {"name": "Stainless 1.4404 (316L)", "density": 8.0, "rm": 680, "rv": 0.2}, {"name": "Stainless 1.4016 (430)", "density": 7.7, "rm": 600, "rv": 0.2},
    {"name": "Aluminium 1050", "density": 2.71, "rm": 145, "rv": 0.16}, {"name": "Aluminium 5754", "density": 2.67, "rm": 240, "rv": 0.16},
    {"name": "Aluminium 5083", "density": 2.66, "rm": 350, "rv": 0.16}, {"name": "Aluminium 6082", "density": 2.7, "rm": 340, "rv": 0.16},
    {"name": "Brass CuZn37", "density": 8.44, "rm": 370, "rv": 0.16}, {"name": "Copper Cu-DHP", "density": 8.94, "rm": 300, "rv": 0.16},
    {"name": "Titanium grade 2", "density": 4.51, "rm": 550, "rv": 0.16}, {"name": "Zinc", "density": 7.14, "rm": 200, "rv": 0.16}]
METHODS = ("DIN 6935", "Fixed K-factor")
TABLES = {"materials": MATERIALS, "bends": [], "rates": [], "currency": "EUR", "method": METHODS[0], "k": 0.44, "overhead": None, "markup": None}
CAD_K = 0.44                       # what the CAD parts segment uses (desktop/cadforge/smlib.py)
DIES = (4, 6, 8, 10, 12, 16, 20, 25, 32, 40, 50, 63, 80, 100, 125, 160, 200, 250)
SHAPES = {"plate": "Plate", "disc": "Disc or ring", "round": "Round bar", "tube": "Tube", "square": "Square bar", "hex": "Hexagon bar",
          "box": "Box section", "angle": "Angle section", "volume": "From a volume"}


def num(p, key, label, low=0.0, high=1e6, default=None, need=False, zero=False):
    """A number from the form or the chat: 2.5, "2,5" or empty."""
    v = p.get(key)
    if v is None or str(v).strip() == "":
        if need:
            raise ValueError(f"{label} is missing")
        return default
    try:
        x = float(str(v).strip().replace(" ", "").replace(",", "."))
    except ValueError:
        raise ValueError(f"{label}: “{str(v)[:20]}” is not a number") from None
    if not math.isfinite(x) or x < low or x > high or (x == 0 and not zero):
        raise ValueError(f"{label}: {fig(x) if math.isfinite(x) else v} is not possible" + (f", at most {fig(high)}" if x > high else ""))
    return x


def fig(x, places=2):
    s = f"{x:.{places}f}"
    s = s.rstrip("0").rstrip(".") if "." in s else s
    return "0" if s in ("-0", "") else s


def money(x, cur):
    return f"{x:,.2f} {cur}".replace(",", " ")


def kg(x):
    return f"{fig(x, 4 if x < 0.01 else 3 if x < 10 else 2)} kg"


def times(*v):
    return " × ".join(fig(x) for x in v)


def material(tables, name):
    ms = tables["materials"]
    if not name:
        return ms[0] if ms else {"name": "Steel", "density": 7.85, "rm": 510, "rv": 0.16}
    m = next((m for m in ms if m["name"] == name), None)
    if not m:
        raise ValueError(f"{name} is not in your materials")
    return m


# ------------------------------------------------------------------ bends
def din_k(r, t):
    """K-factor from DIN 6935 (its k counts half thicknesses, so K = k/2)."""
    if r <= 0:
        return 0.0
    return max(0.0, min(1.0, 0.65 + 0.5 * math.log10(r / t))) / 2


def setback(angle, r):
    """From the end of the straight part to where the leg is measured: the corner up to 90 degrees, the outermost edge above (DIN 6935)."""
    return r * math.tan(math.radians(angle) / 2) if angle <= 90 else r


def allowance(angle, r, t, k):
    return math.radians(angle) * (r + k * t)


def deduction(angle, r, t, k):
    """What one bend takes off the sum of the two outside legs."""
    return 2 * setback(angle, r + t) - allowance(angle, r, t, k)


def k_from_deduction(ded, angle, r, t):
    return ((2 * setback(angle, r + t) - ded) / math.radians(angle) - r) / t


def test_bend(p, tables=None):
    """A strip of known length was bent once and both legs were measured: the deduction and the K-factor of this press, die and sheet."""
    t = num(p, "thickness", "Sheet thickness", need=True, high=100)
    r = num(p, "radius", "Inner radius", need=True, high=1000)
    ang = num(p, "angle", "Bend angle", high=179, default=90.0)
    a, b, flat = (num(p, k, n, need=True) for k, n in (("a", "First leg"), ("b", "Second leg"), ("flat", "Strip length")))
    ded = a + b - flat
    k = k_from_deduction(ded, ang, r, t)
    if not 0 < k < 0.7:
        raise ValueError(f"These sizes can't belong to one bend (the K-factor would be {fig(k, 3)}). Measure the legs on the outside, and the strip before bending")
    warn = [] if 0.2 <= k <= 0.52 else [f"A K-factor of {fig(k, 3)} is unusual. Measure the radius and the legs once more."]
    return {"title": f"Test bend, {fig(t)} mm", "main": ["Bend deduction", f"{fig(ded)} mm"], "facts": [["K-factor", fig(k, 3)], ["DIN 6935 would say", f"{fig(deduction(ang, r, t, din_k(r, t)))} mm"]],
            "notes": [], "warn": warn, "deduction": round(ded, 3), "k": round(k, 4)}


def own_row(tables, mat, t, v, r, angle):
    """The row of the owner's bend table that fits: same material and thickness, same die and radius if they were given, nearest angle."""
    fit = [b for b in tables["bends"] if b.get("material") in ("", None, mat) and abs(b["thickness"] - t) < 0.051
           and (not v or not b.get("v") or abs(b["v"] - v) < 0.01) and (r is None or abs(b["radius"] - r) <= 0.1 * max(b["radius"], r))]
    # a row for this very material goes before one for all of them, then the nearest angle, then the row that was added last
    return min(reversed(fit), key=lambda b: (b.get("material") != mat, abs(b["angle"] - angle)), default=None)


def pick_die(t):
    want = t * (8 if t <= 8 else 10 if t <= 10 else 12)
    return min(DIES, key=lambda d: abs(math.log(d / want)))


def bend(p, tables):
    mat = material(tables, p.get("material"))
    t = num(p, "thickness", "Sheet thickness", need=True, high=100)
    legs = [num({"x": x}, "x", f"Leg {i + 1}", need=True) for i, x in enumerate(p.get("legs") or [])]
    if not 2 <= len(legs) <= 20:
        raise ValueError("Two or more legs are needed")
    given = p.get("angles") or []
    angles = [num({"x": given[i] if i < len(given) else None}, "x", f"Bend {i + 1}", high=180, default=90.0) for i in range(len(legs) - 1)]
    turns = [(-1 if i < len(p.get("turns") or []) and str(p["turns"][i]) in ("-1", "down") else 1) for i in range(len(angles))]
    width = num(p, "width", "Width")
    v = num(p, "v", "Die opening V", high=1000)
    r = num(p, "radius", "Inner radius", high=1000)
    fixed_k = num(p, "k", "K-factor", high=0.7)
    dims = p.get("dims") or "outside"
    if dims not in ("outside", "corner", "inside"):
        raise ValueError("Legs are measured outside, to the corner point or inside")
    if dims == "corner" and max(angles) > 170:
        raise ValueError("A bend this sharp has no corner point. Measure to the outside edge")
    notes, warn, assumed = [], [], []
    rows = [None if fixed_k else own_row(tables, mat["name"], t, v, r, a) for a in angles]
    if r is None:
        first = next((b for b in rows if b), None)
        if first:
            r = first["radius"]
            rows = [own_row(tables, mat["name"], t, v, r, a) for a in angles]
            why = "from your bend table"
        elif v:
            r, why = round(mat["rv"] * v, 2), f"{fig(mat['rv'] * 100)}% of the die opening"
        else:
            r, why = t, "the same as the sheet thickness"
        assumed.append(["radius", r, why])
        notes.append(f"Inner radius taken as {fig(r)} mm, {why}.")
    base_k = fixed_k or (din_k(r, t) if tables["method"] == METHODS[0] else tables["k"])
    ks = [k_from_deduction(b["deduction"], b["angle"], b["radius"], t) if b else base_k for b in rows]
    if all(rows):
        how = "your bend table"
    elif any(rows):
        how = "your bend table and " + tables["method"]
    else:
        how = "your K-factor" if fixed_k else "DIN 6935" if tables["method"] == METHODS[0] else "a fixed K-factor"
    for i, b in enumerate(rows):
        if b and abs(b["angle"] - angles[i]) > 0.01:
            notes.append(f"Bend {i + 1}: worked out from your {fig(b['angle'])}° test, because the table has no row for {fig(angles[i])}°.")

    def cut(a):                    # what the bend takes from a leg, seen from the way the leg was measured
        return (r + t) * math.tan(math.radians(a) / 2) if dims == "corner" else setback(a, r if dims == "inside" else r + t)
    straight = []
    for i, leg in enumerate(legs):
        s = leg - (cut(angles[i - 1]) if i else 0) - (cut(angles[i]) if i < len(angles) else 0)
        if s < -1e-6:
            raise ValueError(f"Leg {i + 1} is too short: {fig(leg)} mm, and its bend radius alone needs {fig(leg - s)} mm")
        straight.append(max(0.0, s))
    arcs = [allowance(a, r, t, k) for a, k in zip(angles, ks)]
    flat = sum(straight) + sum(arcs)
    lines, x = [], 0.0
    for s, a in zip(straight, arcs):
        lines.append(x + s + a / 2)
        x += s + a
    outer = [s + (setback(angles[i - 1], r + t) if i else 0) + (setback(angles[i], r + t) if i < len(angles) else 0) for i, s in enumerate(straight)]

    die = v or pick_die(t)
    shortest = 0.7 * die
    if not v:
        notes.append(f"Die opening taken as V {fig(die)}, about {fig(die / t, 1)} times the thickness.")
    for i, o in enumerate(outer):
        if o < shortest:
            warn.append(f"Leg {i + 1} is {fig(o)} mm outside. Over a V {fig(die)} die a leg needs about {fig(shortest, 1)} mm.")
    if any(a > 145 for a in angles):
        warn.append("A bend this far round needs an acute die or a hemming step. The force and the shortest leg here are for a normal 90° bend.")
    out = {"flat": round(flat, 2), "lines": [round(x, 2) for x in lines], "deductions": [round(deduction(a, r, t, k), 2) for a, k in zip(angles, ks)], "ks": [round(k, 3) for k in ks],
           "radius": r, "thickness": t, "width": width, "legs": legs, "angles": angles, "dims": dims, "die": die, "material": mat["name"], "method": how, "assumed": assumed, "notes": notes, "warn": warn}
    once = lambda v, n=2: ", ".join(fig(x, n) for x in (v[:1] if len(set(v)) == 1 else v))
    facts = [["Bend lines from the edge", ", ".join(fig(x) for x in lines) + " mm"],
             ["Deduction per bend", once(out["deductions"]) + " mm"],
             ["K-factor", once(out["ks"], 3)], ["Worked out with", how]]
    if dims != "outside":
        facts.append(["Legs outside", times(*outer) + " mm"])
    per_m = 1.42 * mat["rm"] * t * t / die                   # N per mm = kN per m
    if width:
        out["kg"] = flat * width * t * mat["density"] * 1e-6
        out["force"] = per_m * width / 1000
        facts += [["Weight", kg(out["kg"])], ["Press force", f"about {fig(out['force'], 0 if out['force'] >= 10 else 1)} kN ({fig(out['force'] / 9.81, 1)} t)"]]
    else:
        facts.append(["Press force", f"about {fig(per_m, 0)} kN per metre"])
    facts.append(["Shortest leg", f"about {fig(shortest, 1)} mm on V {fig(die)}"])
    if not any(rows):
        other_k, name = (CAD_K, "K 0.44, as CAD parts uses,") if how == "DIN 6935" else (din_k(r, t), "DIN 6935")
        other = sum(straight) + sum(allowance(a, r, t, other_k) for a in angles)
        if abs(other - flat) >= 0.05:
            notes.append(f"{name} would give {fig(other)} mm. A test bend on your own press settles it: put it in My tables.")
        out["other"] = [name.rstrip(","), round(other, 2)]
    size = times(flat, width) if width else fig(flat)
    out.update(title=f"{times(*legs)}, {fig(t)} mm {mat['name']}", main=["Flat blank" if width else "Flat length", f"{size} mm"], facts=facts,
               sketch=bend_sketch(straight, angles, turns, r + t / 2, t))
    return out


def bend_sketch(straight, angles, turns, rm, t):
    """The bent profile as an SVG path along the middle of the sheet."""
    x = y = h = 0.0
    d, pts = "M0 0", [(0.0, 0.0)]
    for i, s in enumerate(straight):
        x, y = x + s * math.cos(h), y + s * math.sin(h)
        d += f"L{x:.2f} {-y:.2f}"
        pts.append((x, y))
        if i < len(angles):
            a, side = math.radians(angles[i]), turns[i]
            cx, cy = x - side * rm * math.sin(h), y + side * rm * math.cos(h)
            mid, h = h + side * a / 2, h + side * a
            pts.append((cx + side * rm * math.sin(mid), cy - side * rm * math.cos(mid)))
            x, y = cx + side * rm * math.sin(h), cy - side * rm * math.cos(h)
            d += f"A{rm:.2f} {rm:.2f} 0 0 {0 if side > 0 else 1} {x:.2f} {-y:.2f}"
            pts.append((x, y))
    return {"d": d, "w": t, "box": box(pts, t)}


def box(pts, t):
    xs, ys = [p[0] for p in pts], [-p[1] for p in pts]
    pad = t + 0.04 * max(max(xs) - min(xs), max(ys) - min(ys), 1)
    return " ".join(f"{v:.2f}" for v in (min(xs) - pad, min(ys) - pad, max(xs) - min(xs) + 2 * pad, max(ys) - min(ys) + 2 * pad))


# ------------------------------------------------------------------ spinning
def _dir(a, b):
    n = math.hypot(b[0] - a[0], b[1] - a[1])
    if n < 1e-9:
        raise ValueError("Two points of the shape are in the same place")
    return (b[0] - a[0]) / n, (b[1] - a[1]) / n


def middle(points, t, datum):
    """The given line (radius, height, inner corner radius) moved by half a thickness to the middle of the sheet."""
    side = 1 if datum == "inner" else -1                    # the inside is on the left when you go from the axis to the rim
    ds = [_dir(a, b) for a, b in zip(points, points[1:])]
    out = []
    for i, p in enumerate(points):
        d1, d2 = ds[max(0, i - 1)], ds[min(i, len(ds) - 1)]
        n1, n2 = (d1[1], -d1[0]), (d2[1], -d2[0])
        s = 1 + n1[0] * n2[0] + n1[1] * n2[1]
        if s < 0.05:
            raise ValueError("The shape turns back on itself")
        out.append((max(0.0, p[0] + side * t / 2 * (n1[0] + n2[0]) / s), p[1] + side * t / 2 * (n1[1] + n2[1]) / s, p[2]))
    return out


def surface(points, t):
    """[(area, is the flat bottom)], the SVG path and the points of a turned line with rounded corners. Each piece: length x path of its centre."""
    parts, at, d, seen = [], points[0][:2], f"M{points[0][0]:.2f} {-points[0][1]:.2f}", [points[0][:2]]
    n = len(points)
    room = [math.dist(a[:2], b[:2]) for a, b in zip(points, points[1:])]
    used = [0.0] * n
    for i in range(1, n):
        p, end = points[i], points[i][:2]
        if i < n - 1:
            d1, d2 = _dir(points[i - 1], p), _dir(p, points[i + 1])
            turn = math.atan2(d1[0] * d2[1] - d1[1] * d2[0], d1[0] * d2[0] + d1[1] * d2[1])
            if abs(turn) > 1e-6 and p[2] is not None:
                rad = p[2] + t / 2
                used[i] = rad * math.tan(abs(turn) / 2)
        if used[i - 1] + used[i] > room[i - 1] + 1e-6:
            raise ValueError("A corner radius is too big for this shape")
        if used[i]:
            end = (p[0] - d1[0] * used[i], p[1] - d1[1] * used[i])
        parts.append((math.pi * (at[0] + end[0]) * math.dist(at, end), i == 1 and abs(points[0][1] - p[1]) < 1e-6))
        d += f"L{end[0]:.2f} {-end[1]:.2f}"
        seen.append(end)
        at = end
        if used[i]:
            s = 1 if turn > 0 else -1
            c = (end[0] - s * d1[1] * rad, end[1] + s * d1[0] * rad)
            a0 = math.atan2(end[1] - c[1], end[0] - c[0])
            a1 = a0 + turn
            parts.append((2 * math.pi * rad * abs(c[0] * turn + rad * (math.sin(a1) - math.sin(a0))) if s > 0 else
                          2 * math.pi * rad * abs(c[0] * -turn - rad * (math.sin(a1) - math.sin(a0))), False))
            at = (p[0] + d2[0] * used[i], p[1] + d2[1] * used[i])
            d += f"A{rad:.2f} {rad:.2f} 0 0 {0 if s > 0 else 1} {at[0]:.2f} {-at[1]:.2f}"
            seen += [(c[0] + rad * math.cos(a0 + turn / 2), c[1] + rad * math.sin(a0 + turn / 2)), at]
    return parts, d, seen


def steps(text):
    """'diameter height radius' on each line -> points, from the bottom up."""
    out = []
    for i, line in enumerate(x for x in str(text or "").split("\n") if x.strip()):
        v = re.findall(r"\d+(?:[.,]\d+)?", line)
        if not 2 <= len(v) <= 3 or re.search(r"[^\d.,;:/\s]", line):
            raise ValueError(f"Line {i + 1}: write diameter, height and, if there is one, the corner radius, like 120 0 8")
        d, z, r = (float(x.replace(",", ".")) for x in (v + ["0"])[:3])
        out.append((d / 2, z, r))
    if not 2 <= len(out) <= 40:
        raise ValueError("The shape needs two lines or more, from the bottom to the rim")
    return ([(0.0, out[0][1], 0.0)] if out[0][0] > 0 else []) + out


def spin(p, tables):
    mat = material(tables, p.get("material"))
    t = num(p, "thickness", "Sheet thickness", need=True, high=50)
    shape = p.get("shape") or "cup"
    datum = p.get("datum") or "inner"
    if shape not in ("cup", "cone", "dome", "steps") or datum not in ("inner", "outer"):
        raise ValueError("Pick a shape, measured inside or outside")
    trim = num(p, "trim", "Trim allowance", zero=True, high=1000, default=0.0)
    wall = num(p, "wall", "Wall after spinning", high=50, default=t)
    hole = num(p, "hole", "Hole in the bottom", zero=True, default=0.0)
    flange = num(p, "flange", "Flange diameter")
    if wall > t:
        raise ValueError("The wall can't be thicker than the sheet")
    notes, warn, assumed = [], [], []
    sign = 1 if datum == "inner" else -1
    out = {"shape": shape, "thickness": t, "datum": datum, "material": mat["name"], "trim": trim}
    if shape == "steps":
        pts = steps(p.get("steps"))
        rim, depth = 2 * pts[-1][0], pts[-1][1] - pts[0][1]
        words = f"Turned shape Ø{fig(rim)} × {fig(depth)}"
    else:
        rim = num(p, "rim", "Diameter at the rim" if shape == "cone" else "Diameter", need=True)
        depth = num(p, "depth", "Depth", need=True, default=None) if shape != "dome" else num(p, "depth", "Depth", default=rim / 2)
        words = f"{shape.capitalize()} Ø{fig(rim)} × {fig(depth)}"
    a = rim / 2
    if flange and flange / 2 <= a + (t if datum == "inner" else 0):
        raise ValueError("The flange must be wider than the rim")
    if shape == "dome":
        if depth > a + 1e-6:
            raise ValueError("A dome is at most half as deep as it is wide. For a deeper shape use Cup")
        R = (a * a + depth * depth) / (2 * depth)
        Rm, th = R + sign * t / 2, math.acos(max(-1.0, 1 - depth / R))
        if Rm <= 0:
            raise ValueError("The sheet is too thick for this shape")
        flat, walls, am = 0.0, 2 * math.pi * Rm * Rm * (1 - math.cos(th)), Rm * math.sin(th)
        path, seen = f"M0 0A{Rm:.2f} {Rm:.2f} 0 0 0 {am:.2f} {-Rm * (1 - math.cos(th)):.2f}", [(0, 0), (am, Rm * (1 - math.cos(th)))]
        if flange:
            walls += math.pi * (flange * flange / 4 - am * am)
            path += f"L{flange / 2:.2f} {-seen[-1][1]:.2f}"
            seen.append((flange / 2, seen[-1][1]))
        bottom = 0.0
    else:
        if shape != "steps":
            r = num(p, "radius", "Corner radius", zero=True, high=1e4)
            bottom = num(p, "bottom", "Diameter at the bottom", zero=True, default=0.0) if shape == "cone" else rim
            if bottom > rim:
                raise ValueError("The rim is the wide end of a cone")
            if shape == "cone" and bottom == rim:
                raise ValueError("With the same diameter at both ends it is a cup")
            if r is None:
                r = t if bottom else 0.0
                if bottom:
                    assumed.append(["radius", r, "the same as the sheet thickness"])
                    notes.append(f"Corner radius at the bottom taken as {fig(r)} mm.")
            pts = [(0.0, 0.0, 0.0)] + ([(bottom / 2, 0.0, r)] if bottom else []) + [(a, depth, 0.0)]
        else:
            bottom = 2 * pts[1][0] if abs(pts[1][1] - pts[0][1]) < 1e-9 else 0.0
        if flange:
            fr = num(p, "flange_radius", "Flange corner radius", zero=True, default=t)
            pts = pts[:-1] + [(pts[-1][0], pts[-1][1], fr), (flange / 2, pts[-1][1], 0.0)]
        parts, path, seen = surface(middle(pts, t, datum), t)
        flat, walls = sum(x for x, f in parts if f), sum(x for x, f in parts if not f)
    if hole and hole > max(bottom, 0):
        raise ValueError("The hole must fit in the flat bottom")
    volume = flat * t + walls * wall
    blank = math.sqrt(4 * volume / (math.pi * t))
    cutd = blank + 2 * trim
    cut_kg = math.pi / 4 * cutd * cutd * t * mat["density"] * 1e-6
    part_kg = (volume - math.pi / 4 * hole * hole * t) * mat["density"] * 1e-6
    ratio = depth / rim
    facts = [["Without trim", f"Ø{fig(blank, 1)} mm"]] if trim else []
    facts += [["Blank to part diameter", f"{fig(blank / rim)} : 1"],
              ["Depth to diameter", f"{fig(ratio)} : 1, {'shallow' if ratio < 0.25 else 'moderate' if ratio <= 0.75 else 'deep'}"], ["Blank weight", kg(cut_kg)], ["Finished weight", kg(part_kg)]]
    if shape == "cone":
        half = math.atan((rim - bottom) / 2 / depth)
        sheet, across = t / math.sin(half), (flange or (rim + (2 * t * math.cos(half) if datum == "inner" else 0))) + 2 * trim
        out["shear"] = {"sheet": round(sheet, 2), "blank": round(across, 1), "half": round(math.degrees(half), 1)}
        facts.append(["Half cone angle", f"{fig(math.degrees(half), 1)}°"])
        notes.append(f"Shear spinning instead (sine law): start from Ø{fig(across, 1)} mm in {fig(sheet)} mm sheet, and the wall comes out at {fig(t)} mm. "
                     "The flat bottom and a flange keep the starting thickness.")
        if math.sin(half) < 0.5:
            notes.append(f"That thins the wall by {fig(100 * (1 - math.sin(half)), 0)}%, more than many metals take in one pass.")
    if wall == t:
        notes.append("Counted with a wall as thick as the sheet. If the wall gets thinner, the blank can be smaller: fill in the wall after spinning.")
    if hole:
        notes.append("The blank is a full disc: the hole is cut after spinning.")
    if not trim:
        notes.append("Nothing is added for trimming the rim.")
    out.update(blank=round(blank, 1), cut=round(cutd, 1), kg=part_kg, blank_kg=cut_kg, rim=rim, depth=depth, bottom=bottom if shape != "dome" else 0.0, assumed=assumed, notes=notes, warn=warn, facts=facts,
               title=f"{words}, {fig(t)} mm {mat['name']}", main=["Blank", f"Ø{fig(cutd, 1)} mm"],
               sketch={"d": path, "w": t, "mirror": True, "box": box(seen + [(-x, y) for x, y in seen], t)})
    return out


# ------------------------------------------------------------------ weight
def weigh(p, tables):
    mat = material(tables, p.get("material"))
    shape = p.get("shape") or "plate"
    if shape not in SHAPES:
        raise ValueError("Pick a shape")
    g = lambda k, label, **kw: num(p, k, label, need=kw.pop("need", True), **kw)
    words, area = "", None
    if shape == "volume":
        cm3 = g("volume", "Volume", high=1e9)
        vol, words = cm3 * 1000, f"{fig(cm3)} cm³"
    elif shape == "plate":
        a, b, t = g("a", "Length"), g("b", "Width"), g("t", "Thickness")
        area, vol, words = a * b, a * b * t, f"Plate {times(a, b, t)}"
    elif shape == "disc":
        d, t, bore = g("d", "Diameter"), g("t", "Thickness"), g("bore", "Hole in the middle", need=False, zero=True, default=0.0)
        if bore >= d:
            raise ValueError("The hole is bigger than the disc")
        area = math.pi / 4 * (d * d - bore * bore)
        vol, words = area * t, f"{'Ring' if bore else 'Disc'} Ø{fig(d)}{f' / Ø{fig(bore)}' if bore else ''} × {fig(t)}"
    else:
        size = {"round": ("d", "Diameter"), "tube": ("d", "Outside diameter"), "square": ("a", "Side"), "hex": ("a", "Across flats"), "box": ("a", "Height"), "angle": ("a", "First leg")}[shape]
        x, length = g(*size), g("l", "Length")
        b = g("b", "Width" if shape == "box" else "Second leg", need=False, default=x) if shape in ("box", "angle") else 0
        w = g("t", "Wall") if shape in ("tube", "box", "angle") else 0
        if w and (w >= min(x, b or x) if shape == "angle" else 2 * w >= min(x, b or x)):
            raise ValueError("The wall is too thick for this size")
        section = {"round": math.pi / 4 * x * x, "tube": math.pi * (x - w) * w, "square": x * x, "hex": math.sqrt(3) / 2 * x * x,
                   "box": x * b - (x - 2 * w) * (b - 2 * w), "angle": (x + b - w) * w}[shape]
        vol = section * length
        words = SHAPES[shape] + " " + ("Ø" if shape in ("round", "tube") else "") + times(*[x] + ([b] if b else []) + ([w] if w else [])) + f", length {fig(length)}"
    notes, warn = [], []
    n, hd = num(p, "holes", "Number of holes", zero=True, high=1e5, default=0.0), num(p, "hole_d", "Hole diameter", zero=True, default=0.0)
    if n and hd and area:
        off = n * math.pi / 4 * hd * hd
        if off >= area:
            raise ValueError("The holes take away more than there is")
        vol *= 1 - off / area
        words += f", {fig(n)} × Ø{fig(hd)} holes"
    if shape in ("box", "angle"):
        notes.append("Counted with sharp corners. A real rolled section with round corners differs by a few percent.")
    count = num(p, "count", "Pieces", high=1e7, default=1.0)
    each = vol * mat["density"] * 1e-6
    facts = [["Volume", f"{fig(vol / 1000, 2)} cm³"], ["Density", f"{fig(mat['density'])} kg/dm³"]]
    if count != 1:
        facts.insert(0, [f"{fig(count)} pieces", kg(each * count)])
    if mat.get("price"):
        facts.append(["Material at your price", money(each * count * mat["price"], tables["currency"])])
    return {"title": f"{words}, {mat['name']}", "main": ["Weight", kg(each)], "facts": facts, "notes": notes, "warn": warn, "kg": each, "count": count, "total": each * count,
            "words": words, "material": mat["name"], "density": mat["density"], "assumed": []}


# ------------------------------------------------------------------ cost
def per_sheet(p):
    """How many parts a sheet gives with a plain grid (and staggered rows for discs)."""
    W, L = num(p, "sheet_w", "Sheet width", need=True), num(p, "sheet_l", "Sheet length", need=True)
    gap, edge = num(p, "gap", "Gap between parts", zero=True, default=0.0), num(p, "edge", "Edge of the sheet", zero=True, default=0.0)
    W, L = W - 2 * edge, L - 2 * edge
    fit = lambda room, size: max(0, math.floor((room + gap) / (size + gap) + 1e-9))
    if p.get("cut") == "disc":
        d = num(p, "d", "Blank diameter", need=True)
        best = fit(W, d) * fit(L, d)
        pitch = (d + gap) * math.sqrt(3) / 2
        for w, l in ((W, L), (L, W)):
            rows = math.floor((l - d) / pitch + 1e-9) + 1 if l >= d else 0
            best = max(best, sum(fit(w - (i % 2) * (d + gap) / 2, d) for i in range(min(rows, 10000))))
        area = math.pi / 4 * d * d
    else:
        a, b = num(p, "a", "Blank length", need=True), num(p, "b", "Blank width", need=True)
        best, area = max(fit(W, a) * fit(L, b), fit(W, b) * fit(L, a)), a * b
    if not best:
        raise ValueError("The blank does not fit on this sheet")
    return best, area


def cost(p, tables):
    cur = tables["currency"]
    mat = material(tables, p.get("material"))
    notes, warn = [], []
    price = num(p, "price", "Price per kg", zero=True, default=mat.get("price"))
    facts, sheets = [], None
    if p.get("cut") == "weight":
        gross = num(p, "gross", "Material per part", need=True)
        need = f"{kg(gross)} per part"
    elif p.get("cut") == "none":
        gross, need, price = 0.0, "", 0.0
    else:
        t = num(p, "thickness", "Sheet thickness", need=True, high=100)
        sheets, area = per_sheet(p)
        W, L = num(p, "sheet_w", "Sheet width"), num(p, "sheet_l", "Sheet length")
        gross = W * L * t * mat["density"] * 1e-6 / sheets
        facts += [["Parts per sheet", str(sheets)], ["Sheet used", f"{fig(100 * sheets * area / (W * L), 0)}%"], ["Material per part", kg(gross)]]
        need = f"{sheets} per sheet"
        notes.append("Each part pays its share of a whole sheet, off-cuts included. The count is a plain grid; nesting software may fit more.")
    if price is None:
        raise ValueError(f"There is no price for {mat['name']} yet. Fill in the price per kg here, or once in My tables")
    material_each = gross * price
    ops = []
    for i, o in enumerate(p.get("ops") or []):
        name = str(o.get("name") or f"Step {i + 1}")[:60]
        setup, run = num(o, "setup", f"{name}, set-up", zero=True, default=0.0), num(o, "run", f"{name}, minutes per part", zero=True, default=0.0)
        if not setup and not run:
            continue
        own = next((r.get("rate") for r in tables["rates"] if r["name"] == name), None)
        rate = num(o, "rate", f"{name}, rate per hour", zero=True, default=own)
        if rate is None:
            raise ValueError(f"{name} has no hourly rate yet. Fill it in here, or once in My tables")
        ops.append((name, setup * rate / 60, run * rate / 60))
    each, once = num(p, "each", "Bought-in per part", zero=True, default=0.0), num(p, "once", "One-time cost", zero=True, default=0.0)
    over = num(p, "overhead", "Overhead", zero=True, high=1000, default=tables.get("overhead") or 0.0)
    mark = num(p, "markup", "Markup", zero=True, high=1000, default=tables.get("markup") or 0.0)
    qs = [float(x) for x in re.findall(r"\d+", str(p.get("qty") or "1"))]
    if not qs or len(qs) > 8 or any(not 1 <= q <= 1e7 for q in qs):
        raise ValueError("Quantities: up to eight whole numbers, like 1, 10, 100")
    rows = []
    for q in dict.fromkeys(qs):
        lines = {"Material": material_each, "Work": sum(r for _, _, r in ops), "Set-up": sum(s for _, s, _ in ops) / q, "Other": each + once / q}
        lines["Overhead"] = sum(lines.values()) * over / 100
        own = sum(lines.values())
        sell = round(own * (1 + mark / 100) + 1e-9, 2)
        rows.append({"qty": int(q), **{k: round(v, 2) for k, v in lines.items()}, "Cost each": round(own, 2), "Price each": sell, "Total": round(sell * q, 2), "sheets": math.ceil(q / sheets) if sheets else None})
    if not mark:
        notes.append("No markup is added, so the price is your cost.")
    if sheets:
        facts.append(["Sheets to buy", ", ".join(f"{r['sheets']} for {r['qty']}" for r in rows)])
    r = rows[0]
    return {"title": (str(p.get("name") or "").strip()[:100] or "Cost") + f", {mat['name']}" + (f", {need}" if need else ""), "main": [f"Price each for {r['qty']}", money(r["Price each"], cur)],
            "facts": facts, "notes": notes, "warn": warn, "rows": rows, "currency": cur, "ops": [{"name": n, "setup": round(s, 2), "run": round(x, 2)} for n, s, x in ops],
            "overhead": over, "markup": mark, "assumed": []}


CALCS = {"bend": bend, "spin": spin, "weight": weigh, "cost": cost, "test": test_bend}


# ------------------------------------------------------------------ the owner's tables
def clean_tables(new):
    """Tables as they came from the app, checked. Raises ValueError with the row that is wrong."""
    def rows(key):
        v = new.get(key) or []
        if not isinstance(v, list) or len(v) > 300 or any(not isinstance(x, dict) for x in v):
            raise ValueError(f"Too many rows in {key}")
        return v

    def names(items, what):
        seen = set()
        for x in items:
            if x["name"] in seen:
                raise ValueError(f"{what} {x['name']} is there twice")
            seen.add(x["name"])
        return items
    mats, bends, rates = [], [], []
    for m in rows("materials"):
        n = str(m.get("name") or "").strip()[:60]
        if n:
            mats.append({"name": n, "density": num(m, "density", f"{n}, density", need=True, high=25), "rm": num(m, "rm", f"{n}, strength", high=3000, default=510.0),
                         "rv": num(m, "rv", f"{n}, radius", high=1, default=0.16), "price": num(m, "price", f"{n}, price", zero=True)})
    if not mats:
        raise ValueError("Keep at least one material")
    for i, b in enumerate(rows("bends")):
        w = f"Bend table, row {i + 1}"
        row = {"material": str(b.get("material") or "")[:60], "thickness": num(b, "thickness", f"{w}, thickness", need=True, high=100), "v": num(b, "v", f"{w}, V", high=1000),
               "radius": num(b, "radius", f"{w}, inner radius", need=True, high=1000), "angle": num(b, "angle", f"{w}, angle", high=179, default=90.0),
               "deduction": num(b, "deduction", f"{w}, deduction", need=True, high=1000)}
        k = k_from_deduction(row["deduction"], row["angle"], row["radius"], row["thickness"])
        if not 0 < k < 0.7:
            raise ValueError(f"{w}: this deduction does not fit the radius and thickness (K-factor {fig(k, 2)})")
        bends.append(row)
    for r in rows("rates"):
        n = str(r.get("name") or "").strip()[:60]
        if n:
            rates.append({"name": n, "rate": num(r, "rate", f"{n}, rate", zero=True)})
    if new.get("method") not in METHODS:
        raise ValueError("Pick DIN 6935 or a fixed K-factor")
    return {"materials": names(mats, "Material"), "bends": bends, "rates": names(rates, "Rate"), "currency": (str(new.get("currency") or "").strip() or "EUR")[:6], "method": new["method"],
            "k": num(new, "k", "K-factor", high=0.7, default=0.44), "overhead": num(new, "overhead", "Overhead", zero=True, high=1000), "markup": num(new, "markup", "Markup", zero=True, high=1000)}
