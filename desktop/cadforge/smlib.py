"""smlib - sheet-metal and metal-spinning helpers for CadForge.

The model calls these from its CadQuery code, so the hard geometry (bends with real
radii, constant-thickness spun shells) is done once, correctly, here.  All sizes in mm.

    spun_shell(profile, thickness, datum="inner", flange=0)  -> cq.Workplane
    bent_bracket(legs, angles, width, thickness, inner_radius=None, dims="outside")
                                                             -> cq.Workplane
    PART_INFO  dict the helpers fill (blank diameter, flat length...) for the report.
"""
import math
import cadquery as cq

PART_INFO = {}


# ---------------------------------------------------------------- 2D helpers
def _unit(v):
    n = math.hypot(*v)
    return (v[0] / n, v[1] / n)


def _corner(p_prev, p, p_next, radius):
    """Tangent points and arc midpoint for rounding corner p with radius."""
    d1 = _unit((p[0] - p_prev[0], p[1] - p_prev[1]))
    d2 = _unit((p_next[0] - p[0], p_next[1] - p[1]))
    cos_t = max(-1.0, min(1.0, d1[0] * d2[0] + d1[1] * d2[1]))
    turn = math.acos(cos_t)                     # deflection angle
    if turn < 1e-6 or radius <= 0:
        return None
    t = radius * math.tan(turn / 2)
    a = (p[0] - d1[0] * t, p[1] - d1[1] * t)
    b = (p[0] + d2[0] * t, p[1] + d2[1] * t)
    bis = _unit((d2[0] - d1[0], d2[1] - d1[1]))  # points to the arc centre side
    h = radius / math.cos(turn / 2)
    c = (p[0] + bis[0] * h, p[1] + bis[1] * h)
    m = (c[0] - bis[0] * radius, c[1] - bis[1] * radius)
    return a, m, b


def _rounded_path(wp, pts, radii):
    """Draw pts (already started at pts[0]) with lines and tangent arcs; open path."""
    for i in range(1, len(pts)):
        if i < len(pts) - 1 and radii[i] > 0:
            arc = _corner(pts[i - 1], pts[i], pts[i + 1], radii[i])
            if arc:
                a, m, b = arc
                wp = wp.lineTo(*a).threePointArc(m, b)
                continue
        wp = wp.lineTo(*pts[i])
    return wp


# ---------------------------------------------------------------- spinning
def spun_shell(profile, thickness, datum="inner", flange=0.0, flange_up=False):
    """Constant-wall spun part, revolved about the Z axis.

    profile : list of (r, z) or (r, z, corner_radius) points along the surface named by
              `datum`, from the bottom centre (r=0) out to the rim.  Example cup:
              [(0, 0), (40, 0, 8), (50, 60)]  -> 80 dia bottom, 8 mm corner, 100 dia rim.
              Start at r>0 for an open bottom (a ring / funnel).
    datum   : "inner" (mandrel side, the usual spinning datum) or "outer".
    flange  : width of a flat flange added outward at the rim (0 = none).
    """
    PART_INFO.clear()
    t = float(thickness)
    pts = [(float(p[0]), float(p[1])) for p in profile]
    radii = [float(p[2]) if len(p) > 2 else 0.0 for p in profile]
    if flange:
        r_rim, z_rim = pts[-1]
        radii[-1] = max(radii[-1], 0.0)
        pts.append((r_rim + float(flange), z_rim))
        radii.append(0.0)
    closed_bottom = pts[0][0] <= 1e-9

    # Offset the datum polyline by t to the other side, with miter joints.  The inside
    # of the part is to the LEFT of the bottom->rim direction.
    side = -1.0 if datum == "inner" else 1.0     # inner datum: material is to the right
    def offset(points):
        out = []
        n = len(points)
        for i in range(n):
            if i == 0:
                d = _unit((points[1][0] - points[0][0], points[1][1] - points[0][1]))
                nrm = (-d[1], d[0])
                k = 1.0
            elif i == n - 1:
                d = _unit((points[i][0] - points[i - 1][0], points[i][1] - points[i - 1][1]))
                nrm = (-d[1], d[0])
                k = 1.0
            else:
                d1 = _unit((points[i][0] - points[i - 1][0], points[i][1] - points[i - 1][1]))
                d2 = _unit((points[i + 1][0] - points[i][0], points[i + 1][1] - points[i][1]))
                n1, n2 = (-d1[1], d1[0]), (-d2[1], d2[0])
                nrm = _unit((n1[0] + n2[0], n1[1] + n2[1]))
                k = 1.0 / max(0.2, nrm[0] * n1[0] + nrm[1] * n1[1])
            out.append((points[i][0] + side * nrm[0] * t * k, points[i][1] + side * nrm[1] * t * k))
        return out

    other = offset(pts)
    if closed_bottom:
        other[0] = (0.0, other[0][1])
    # Corner radii on the other surface: concentric, so the sheet keeps its thickness (r + t on the outside of the bend, r - t inside).
    other_r = []
    for i in range(len(pts)):
        if radii[i] <= 0 or i == 0 or i == len(pts) - 1:
            other_r.append(0.0)
            continue
        a = _unit((pts[i][0] - pts[i - 1][0], pts[i][1] - pts[i - 1][1]))
        b = _unit((pts[i + 1][0] - pts[i][0], pts[i + 1][1] - pts[i][1]))
        cross = a[0] * b[1] - a[1] * b[0]          # >0: turns left (toward inside)
        convex_on_other = (cross > 0) == (side < 0)   # the arc centre is on the far side from "other"
        other_r.append(radii[i] + t if convex_on_other else max(radii[i] - t, 0.0))

    wp = cq.Workplane("XZ").moveTo(*pts[0])
    wp = _rounded_path(wp, pts, radii)
    wp = wp.lineTo(*other[-1])
    rev = list(reversed(other))
    wp = _rounded_path(wp, rev, list(reversed(other_r)))
    solid = wp.close().revolve(360, (0, 0, 0), (0, 1, 0))

    vol = solid.val().Volume()
    blank = math.sqrt(4 * vol / (math.pi * t))
    PART_INFO.update({
        "kind": "spun shell",
        "thickness_mm": t,
        "blank_diameter_mm": round(blank, 1),
        "blank_note": "equal-volume estimate (no thinning); add trim allowance",
    })
    return solid


def spun_cup(rim_diameter, depth, thickness, bottom_diameter=0.0, corner_radius=0.0,
             datum="inner", flange=0.0, bottom_hole=0.0):
    """The usual spun shape in workshop terms: cup, bowl-ish shade, cone, straight can.

    rim_diameter    : diameter at the rim (on the datum surface)
    depth           : bottom to rim, on the datum surface (inside depth for datum="inner")
    bottom_diameter : diameter of the FLAT part of the bottom (0 = pointed cone / round bottom)
    corner_radius   : radius between the flat bottom and the wall
    flange          : flat rim width outward;  bottom_hole: centre hole diameter (0 = none)
    Bottom at z=0, rim at z=depth, axis = Z.
    """
    R = float(corner_radius)
    a = float(bottom_diameter) / 2          # where the flat bottom ends (tangent point)
    rim = (float(rim_diameter) / 2, float(depth))
    # find the corner vertex v on z=0 so that the tangent point lies at r=a
    v = a
    for _ in range(50):
        turn = math.atan2(rim[1], rim[0] - v)                 # wall angle from horizontal
        v_new = a + (R * math.tan(turn / 2) if R > 0 else 0.0)
        if abs(v_new - v) < 1e-9:
            break
        v = v_new
    if v >= rim[0]:            # flat bottom + radius as wide as the rim: straight vertical wall
        v = rim[0]
    prof = [(0.0, 0.0)]
    if v > 1e-6:
        prof.append((v, 0.0, R) if R > 0 else (v, 0.0))
    prof.append(rim)
    part = spun_shell(prof, thickness, datum=datum, flange=flange)
    if bottom_hole:
        # full height: on a cone the wall at the outlet radius sits well above z=0; a cylinder of the hole
        # radius only removes material inside that radius, so a tall cutter is right for cups and cones
        h = float(depth) + 10 * float(thickness)
        cutter = cq.Workplane("XY").workplane(offset=-5 * float(thickness)).circle(float(bottom_hole) / 2).extrude(h)
        part = part.cut(cutter)
    PART_INFO["blank_diameter_mm"] = round(math.sqrt(4 * part.val().Volume() / (math.pi * float(thickness))), 1)
    return part


# ---------------------------------------------------------------- sheet metal
def grid(nu, nv, du, dv, cu=0.0, cv=0.0):
    """Points of an nu x nv grid with pitch du x dv, centred on (cu, cv)."""
    return [(cu + (i - (nu - 1) / 2) * du, cv + (j - (nv - 1) / 2) * dv)
            for i in range(nu) for j in range(nv)]


def spaced(n, pitch, centre=0.0):
    """n positions `pitch` apart, centred on `centre`:  spaced(3, 50, 75) -> [25, 75, 125]."""
    return [centre + (i - (n - 1) / 2) * pitch for i in range(n)]


def _centred_fix(holes, legs, width):
    """Small models often give hole positions centred on the leg (u, v around 0) instead of
    measured from the leg start / width edge. If a leg's holes have negative values on an axis
    and all of them fit once shifted by half the length, take them as centred."""
    out = list(holes)
    for leg in {int(h[0]) for h in out}:
        if not 0 <= leg < len(legs):
            continue
        idx = [i for i, h in enumerate(out) if int(h[0]) == leg]
        for axis, size in ((1, float(legs[leg])), (2, float(width))):
            vals = [float(out[i][axis]) for i in idx]
            if min(vals) < 0 and all(float(out[i][3]) / 2 <= v + size / 2 <= size - float(out[i][3]) / 2
                                     for i, v in zip(idx, vals)):
                for i in idx:
                    h = list(out[i]); h[axis] = float(h[axis]) + size / 2; out[i] = tuple(h)
                PART_INFO.setdefault("notes", []).append(
                    f"hole {'u' if axis == 1 else 'v'} values on leg {leg} read as centred and shifted by {size / 2}")
    return out


def bent_bracket(legs, angles, width, thickness, inner_radius=None, dims="outside",
                 k_factor=0.44, holes=None):
    """Bent sheet-metal profile (L, Z, U, hat...) in the XY plane, extruded +Z by width.

    legs   : flange lengths, e.g. [50, 40] for an L.  First leg starts at the origin
             along +X.
    angles : bend angles between legs in degrees, len(legs)-1 values.  +90 bends left
             (towards +Y), -90 bends right.  An L is angles=[90]; a Z is [90, -90];
             a U is [90, 90].
    dims   : "outside" (lengths to the outside virtual sharp, the usual drawing
             dimension) or "inside" or "mid".
    inner_radius : bend radius on the inside, default = thickness.
    holes  : list of (leg, u, v, diameter) through-holes.  u = distance along that leg from
             its start (leg 0 starts at its free end, later legs at the bend before them,
             same dimension style as legs); v = position across the width (0..width).
             Example, 4 holes in leg 0: [(0, u, v, 6) for u, v in smlib.grid(2, 2, 20, 15, 30, 15)]
    """
    PART_INFO.clear()
    t = float(thickness)
    ri = t if inner_radius is None else float(inner_radius)
    rm = ri + t / 2
    n = len(legs)
    if len(angles) != n - 1:
        raise ValueError("angles needs len(legs)-1 values")

    # Convert to mid-line virtual-sharp lengths.
    mid = [float(L) for L in legs]
    for i, a in enumerate(angles):
        th = math.radians(abs(a))
        corr = (t / 2) * math.tan(th / 2)
        sgn = {"outside": -1, "inside": 1, "mid": 0}[dims]
        mid[i] += sgn * corr
        mid[i + 1] += sgn * corr

    # Mid-line polyline.
    pts = [(0.0, 0.0)]
    heading = 0.0
    for i, L in enumerate(mid):
        x, y = pts[-1]
        pts.append((x + L * math.cos(heading), y + L * math.sin(heading)))
        if i < len(angles):
            heading += math.radians(angles[i])

    # Heading of each leg; the side contours offset lines by t/2 and bend arcs to rm -/+ t/2.
    hs = [0.0]
    for a in angles:
        hs.append(hs[-1] + math.radians(a))

    def contour(sign):
        """Point/arc list along one side (sign +1 = left of travel)."""
        pts_out = []
        radii = []
        for i, p in enumerate(pts):
            if i == 0:
                h = hs[0]
            elif i == len(pts) - 1:
                h = hs[-1]
            else:
                h = None
            if h is not None:
                nx, ny = -math.sin(h), math.cos(h)
                pts_out.append((p[0] + sign * nx * t / 2, p[1] + sign * ny * t / 2))
                radii.append(0.0)
            else:
                h1, h2 = hs[i - 1], hs[i]
                n1 = (-math.sin(h1), math.cos(h1))
                n2 = (-math.sin(h2), math.cos(h2))
                bis = _unit((n1[0] + n2[0], n1[1] + n2[1]))
                k = 1.0 / (bis[0] * n1[0] + bis[1] * n1[1])
                pts_out.append((p[0] + sign * bis[0] * t / 2 * k, p[1] + sign * bis[1] * t / 2 * k))
                a = angles[i - 1]
                inside_left = a > 0          # left turn: the left side is the inside
                if (sign > 0) == inside_left:
                    radii.append(rm - t / 2)
                else:
                    radii.append(rm + t / 2)
        return pts_out, radii

    lp, lr = contour(1)
    rp, rr = contour(-1)
    wp = cq.Workplane("XY").moveTo(*lp[0])
    wp = _rounded_path(wp, lp, lr)
    wp = wp.lineTo(*rp[-1])
    wp = _rounded_path(wp, list(reversed(rp)), list(reversed(rr)))
    solid = wp.close().extrude(float(width))

    holes = _centred_fix([tuple(h) for h in holes or []], legs, width)
    for (leg, u, v, d) in holes:
        leg = int(leg)
        if not 0 <= leg < n:
            raise ValueError(f"hole leg index {leg} does not exist (legs are 0..{n - 1})")
        r = float(d) / 2
        if not (r <= float(u) <= float(legs[leg]) - r):
            raise ValueError(f"hole at u={u} does not fit on leg {leg}: u must be between {r} and "
                             f"{float(legs[leg]) - r} (leg length {legs[leg]}; u is measured from the leg's start, "
                             f"so centre a pattern with cu={float(legs[leg]) / 2})")
        if not (r <= float(v) <= float(width) - r):
            raise ValueError(f"hole at v={v} is off the {width} mm width: v must be between {r} and {float(width) - r}")
        h = hs[leg]
        dirv = (math.cos(h), math.sin(h))
        nrm = (-math.sin(h), math.cos(h))
        um = float(u)
        if leg > 0 and dims != "mid":
            sgn = -1 if dims == "outside" else 1
            um += sgn * (t / 2) * math.tan(math.radians(abs(angles[leg - 1])) / 2)
        px, py = pts[leg][0] + dirv[0] * um, pts[leg][1] + dirv[1] * um
        base = cq.Vector(px - nrm[0] * 2 * t, py - nrm[1] * 2 * t, float(v))
        cyl = cq.Solid.makeCylinder(float(d) / 2, 4 * t, base, cq.Vector(nrm[0], nrm[1], 0))
        solid = solid.cut(cq.Workplane("XY").add(cyl))

    flat = 0.0
    for i, L in enumerate(mid):
        L2 = L
        if i > 0:
            L2 -= rm * math.tan(math.radians(abs(angles[i - 1])) / 2)
        if i < len(angles):
            L2 -= rm * math.tan(math.radians(abs(angles[i])) / 2)
        flat += L2
    for a in angles:
        flat += math.radians(abs(a)) * (ri + k_factor * t)
    PART_INFO.update({
        "kind": "bent sheet metal",
        "thickness_mm": t,
        "inner_bend_radius_mm": ri,
        "k_factor": k_factor,
        "flat_blank_mm": [round(flat, 2), float(width)],
        "flat_note": "K-factor estimate; check against your press brake's bend table",
    })
    return solid


# ---------------------------------------------------------------- named shapes
def l_bracket(leg_a, leg_b, width, thickness, inner_radius=None, holes=None, dims="outside"):
    """L / angle: leg 0 = leg_a (along +X), leg 1 = leg_b (up +Y)."""
    return bent_bracket([leg_a, leg_b], [90], width, thickness, inner_radius, dims, holes=holes)


def z_bracket(bottom_flange, web, top_flange, width, thickness, inner_radius=None, holes=None, dims="outside"):
    """Z: leg 0 = bottom flange, leg 1 = web, leg 2 = top flange (pointing the other way)."""
    return bent_bracket([bottom_flange, web, top_flange], [90, -90], width, thickness, inner_radius, dims, holes=holes)


def u_channel(side_a, base, side_b, length, thickness, inner_radius=None, holes=None, dims="outside"):
    """U / channel: leg 0 = side_a, leg 1 = base, leg 2 = side_b; `length` = extrusion along Z."""
    return bent_bracket([side_a, base, side_b], [90, 90], length, thickness, inner_radius, dims, holes=holes)


def hat_channel(flange_a, side_a, top, side_b, flange_b, length, thickness, inner_radius=None, holes=None, dims="outside"):
    """Hat / omega: legs 0..4 = flange, side, top, side, flange."""
    return bent_bracket([flange_a, side_a, top, side_b, flange_b], [-90, 90, 90, -90],
                        length, thickness, inner_radius, dims, holes=holes)


# ---------------------------------------------------------------- plates
def corner_holes(length, width, edge_distance):
    """(x, y) of 4 holes, `edge_distance` from both edges of a plate centred on the origin."""
    x, y = length / 2 - edge_distance, width / 2 - edge_distance
    return [(-x, -y), (x, -y), (x, y), (-x, y)]


def _hole_tuples(holes, hole_d=None):
    """Accept [(x, y, d)], [(x, y)] + hole_d, or tuples that were unpacked by mistake."""
    out, flat = [], []
    for h in holes or []:
        if isinstance(h, (int, float)):
            flat.append(float(h))
            if len(flat) == 3:
                out.append(tuple(flat)); flat = []
            continue
        h = tuple(h)
        if len(h) == 2 and hole_d:
            h = (h[0], h[1], hole_d)
        if len(h) != 3:
            raise ValueError(f"each hole must be (x, y, diameter), got {h}")
        out.append(tuple(float(v) for v in h))
    if flat:
        raise ValueError(f"loose numbers in holes: {flat}; each hole must be a tuple (x, y, diameter)")
    return out


def plate(length, width, thickness, corner_radius=0.0, holes=None, hole_d=None, bore=0.0):
    """Flat rectangular plate centred on the origin in XY, bottom at z=0.
    holes: list of (x, y, d) or (x, y) with hole_d, measured from the plate centre.
    bore: diameter of a centre hole (0 = none)."""
    p = cq.Workplane("XY").rect(float(length), float(width)).extrude(float(thickness))
    if corner_radius:
        p = p.edges("|Z").fillet(float(corner_radius))
    holes = _hole_tuples(holes, hole_d) + ([(0.0, 0.0, float(bore))] if bore else [])
    for x, y, d in holes:
        r = float(d) / 2
        if abs(x) > length / 2 - r or abs(y) > width / 2 - r:
            raise ValueError(f"hole at ({x}, {y}) is off the plate: the plate is CENTRED on the origin, so x must be "
                             f"between {-(length / 2 - r)} and {length / 2 - r} and y between {-(width / 2 - r)} and "
                             f"{width / 2 - r}. Use centre 0 for symmetric patterns, e.g. smlib.spaced(n, pitch, 0).")
        p = p.cut(cq.Workplane("XY").workplane(offset=-1).center(x, y).circle(float(d) / 2).extrude(float(thickness) + 2))
    return p


def drill(body, points, d, depth=None, seat_d=0.0, seat_depth=0.0):
    """Round holes along Z at [(x, y), ...]: right through, or `depth` deep from the top. seat_d / seat_depth: a wider
    counterbore or bearing seat from the top."""
    b = body.val().BoundingBox()
    if len(points) == 2 and not hasattr(points[0], "__len__"):
        points = [points]                      # one bare (x, y)
    pts = [tuple(float(v) for v in p[:2]) for p in points]
    def rods(dia, deep):
        z = b.zmin - 1 if deep is None else b.zmax - float(deep)
        return cq.Workplane("XY").workplane(offset=z).pushPoints(pts).circle(float(dia) / 2).extrude(b.zmax + 1 - z)
    body = body.cut(rods(d, depth))
    return body.cut(rods(seat_d, seat_depth)) if seat_d and seat_depth else body


def pocket(body, length, width, depth, x=0.0, y=0.0, corner_radius=0.0):
    """Rectangular pocket cut from the top, length along X, centred at (x, y)."""
    b = body.val().BoundingBox()
    c = cq.Workplane("XY").workplane(offset=b.zmax - float(depth)).center(float(x), float(y)).rect(float(length), float(width)).extrude(float(depth) + 1)
    return body.cut(c.edges("|Z").fillet(float(corner_radius)) if corner_radius else c)


def hex_bar(across_flats, length, bore=0.0):
    """Hexagon bar along Z from z=0 (nut, standoff), with an optional hole right through."""
    p = cq.Workplane("XY").polygon(6, float(across_flats) / math.cos(math.pi / 6)).extrude(float(length))
    return drill(p, [(0, 0)], bore) if bore else p


def turned(sections, bore=0.0, chamfer=0.0, keyway=None):
    """Turned part along Z from z=0: sections = [(diameter, length), ...] one on top of the other, a hole of
    diameter `bore` right through, a chamfer on the outer edge of both ends, and keyway = (width, depth) cut into the bore over the full length."""
    z, p = 0.0, None
    for d, length in sections:
        c = cq.Workplane("XY").workplane(offset=z).circle(float(d) / 2).extrude(float(length))
        p = c if p is None else p.union(c)
        z += float(length)
    if chamfer:
        for end in ("<Z", ">Z"):
            p = p.faces(end).edges().chamfer(float(chamfer))
    if bore:
        p = p.cut(cq.Workplane("XY").workplane(offset=-1).circle(float(bore) / 2).extrude(z + 2))
    if keyway and bore:
        w, deep = (float(v) for v in keyway)
        p = p.cut(cq.Workplane("XY").box(float(bore) / 2 + deep, w, z + 2, centered=(False, True, False)).translate((0, 0, -1)))
    return p


def round_plate(diameter, thickness, bore=0.0, pcd=0.0, n_holes=0, hole_d=0.0, start_angle=0.0,
                chamfer=0.0):
    """Disc / flange plate on the origin, bottom at z=0: centre bore, n holes on a pitch circle,
    optional chamfer on the outer top edge."""
    p = cq.Workplane("XY").circle(float(diameter) / 2).extrude(float(thickness))
    if chamfer:
        p = p.faces(">Z").edges(cq.selectors.RadiusNthSelector(-1)).chamfer(float(chamfer))
    if bore:
        p = p.cut(cq.Workplane("XY").workplane(offset=-1).circle(float(bore) / 2).extrude(float(thickness) + 2))
    if n_holes:
        pts = [(pcd / 2 * math.cos(math.radians(start_angle + 360 * i / n_holes)),
                pcd / 2 * math.sin(math.radians(start_angle + 360 * i / n_holes))) for i in range(n_holes)]
        cut = cq.Workplane("XY").workplane(offset=-1).pushPoints(pts).circle(float(hole_d) / 2).extrude(float(thickness) + 2)
        p = p.cut(cut)
    return p
