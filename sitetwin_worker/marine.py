"""The scene for marine works: a jetty, pier or quay rebuilt over the water, stage by stage.

A building site sits on land behind hoarding, with a tower crane and a gate. A jetty does
not: the water is all round it, the old deck is there on its piles, and the work is done from
the land behind it (the fill or the rock mound) with crawler cranes, piling rigs, excavators
and pumps that come along the jetty from the shore. So:

* Google's real surroundings stay as they are (the sea, the rock mound, the rest of the jetty,
  the shore); only what stands above the water where the model is (the old deck that the
  model rebuilds) is taken out of them. Nothing is laid over the sea: no site pad, no hoarding
  in the water, no roads, cars or buildings rebuilt near the site (the streets are the shore's).
* The model's own ground (the fill and rock slope after the works, from its sections) is the
  ground under and behind the deck; what is under water is seen through it, as it is.
* The old deck is there at the start and is broken out piece by piece (stage "remove"); the
  piles that stay get jackets (stage "repair"); new piles are driven, caps and stitches are cast
  one after another, precast units are set by a crawler crane that travels along the land side
  to each lift, and the fenders and bollards are fitted last.
* Plant stands on the land side only, at its level; people stand only on what is built (or on
  the land), never on the water.
"""

from __future__ import annotations

import math
import os
import random
from pathlib import Path
from typing import Any

import numpy as np

from . import equipment as E
from . import logistics as L
from . import materials as M
from . import scene as S
from .model import Element, footprint
from .sequence import Timeline, plant_windows


# ---- plant that a building site does not have --------------------------------------------

def crawler_crane(boom: float = 42.0):
    """A lattice-boom crawler crane (a 100 t class): returns (base, upper, boom, hook block).
    The upper works slew about z on the base; the boom luffs about y at its foot; the hook
    block hangs from the boom tip (move it in world terms)."""
    base = E._build("crawler_base", [
        ("box", "dark_metal", (0, -2.6, 0.6), (8.0, 1.1, 1.2), 0),
        ("box", "dark_metal", (0, 2.6, 0.6), (8.0, 1.1, 1.2), 0),
        ("box", "dark_metal", (0, 0, 1.1), (3.2, 4.2, 0.6), 0),
    ])
    upper = E._build("crawler_upper", [
        ("box", "crane_yellow", (-1.2, 0, 2.1), (6.4, 3.4, 1.6), 0),          # house
        ("box", "concrete", (-4.6, 0, 2.6), (1.6, 3.4, 2.2), 0),              # counterweight
        ("box", "crane_yellow", (1.6, 1.4, 3.1), (1.8, 1.1, 1.9), 0),          # cab
        ("box", "cab_glass", (2.52, 1.4, 3.2), (0.04, 0.9, 1.2), 0),
        ("box", "crane_yellow", (-2.4, 0, 4.6), (0.4, 0.4, 4.0), 0, 0.25),    # A-frame (gantry)
    ], parent=base)
    upper.location = (0, 0, 1.4)
    parts: list = []
    w = 1.6
    _boom_lattice(parts, boom, w)
    parts.append(("box", "crane_yellow", (boom + 0.4, 0, 0), (1.0, 1.2, 0.8), 0))     # boom head
    boom_obj = E._build("crawler_boom", parts, parent=upper)
    boom_obj.location = (1.8, 0, 2.4)
    block = E._build("crawler_block", [("box", "drum_orange", (0, 0, -0.4), (0.6, 0.4, 0.8), 0),
                                       ("cyl", "dark_metal", (0, 0, -1.0), (0.18, 0.18, 0.4), 0)])
    line = E._build("crawler_line", [("cyl8", "dark_metal", (0, 0, -0.5), (0.04, 0.04, 1.0), 0)])
    return base, upper, boom_obj, block, line


def _boom_lattice(parts: list, length: float, w: float, member: float = 0.14, panel: float = 2.0) -> None:
    """A square lattice boom along +x from its foot: four chords, cross members and diagonals,
    tapering a little to the head."""
    n = max(2, int(round(length / panel)))
    for dy in (-w / 2, w / 2):
        for dz in (-w / 2, w / 2):
            parts.append(("box", "crane_yellow", (length / 2, dy * 0.85, dz * 0.85), (length, member, member), 0))
    for i in range(n + 1):
        x = i * length / n
        parts.append(("box", "crane_yellow", (x, 0, w / 2 * 0.85), (member * 0.7, w * 0.85, member * 0.7), 0))
        parts.append(("box", "crane_yellow", (x, 0, -w / 2 * 0.85), (member * 0.7, w * 0.85, member * 0.7), 0))
        parts.append(("box", "crane_yellow", (x, w / 2 * 0.85, 0), (member * 0.7, member * 0.7, w * 0.85), 0))
        parts.append(("box", "crane_yellow", (x, -w / 2 * 0.85, 0), (member * 0.7, member * 0.7, w * 0.85), 0))
        if i < n:
            seg = length / n
            d = math.hypot(seg, w * 0.85)
            a = math.atan2(w * 0.85, seg) * (1 if i % 2 else -1)
            for dz in (-w / 2 * 0.85, w / 2 * 0.85):
                parts.append(("box", "crane_yellow", (x + seg / 2, 0, dz), (d, member * 0.5, member * 0.5), a))
            for dy in (-w / 2 * 0.85, w / 2 * 0.85):
                parts.append(("box", "crane_yellow", (x + seg / 2, dy, 0), (d, member * 0.5, member * 0.5), 0, -a))


def workboat():
    """A small steel work boat with a wheelhouse, at the waterline."""
    return E._build("workboat", [
        ("box", "steel_red", (0, 0, 0.1), (11.0, 3.8, 1.2), 0),
        ("box", "truck_white", (-1.5, 0, 1.2), (3.2, 3.0, 1.2), 0),
        ("box", "truck_white", (-1.5, 0, 2.4), (2.6, 2.6, 1.2), 0),
        ("box", "cab_glass", (0.1, 0, 2.5), (0.04, 2.2, 0.7), 0),
        ("box", "dark_metal", (3.4, 0, 0.75), (3.0, 3.2, 0.1), 0),
    ])


# ---- the water, and the model's ground -------------------------------------------------

def build_water(around: tuple[float, float, float, float], z: float, clear: bool = False) -> None:
    """The sea where Google's surface was cut away (it shows only through the cut). ``clear``:
    the sea itself, a little clear, over a sea bed, so piles are seen going down into it."""
    x0, y0, x1, y1 = around
    S._mesh("sea_under", [(x0, y0, z), (x1, y0, z), (x1, y1, z), (x0, y1, z)], [(0, 1, 2, 3)],
            M.get("sea_clear" if clear else "water"))
    if clear:
        d = z - 7.0
        S._mesh("sea_bed", [(x0, y0, d), (x1, y0, d), (x1, y1, d), (x0, y1, d)], [(0, 1, 2, 3)], M.get("sea_bed"))


def build_ground(ground: list[Element], keep: tuple[float, float, float, float]) -> list:
    """The model's ground after the works, cut to ``keep`` (beyond it Google's is the ground):
    the breakwater as TritoMoor draws a rock mound, its slopes in blocks of two tones of armour
    stone and its crest lighter."""
    import bmesh
    import bpy
    x0, y0, x1, y1 = keep
    out = []
    for e in ground:
        bm = bmesh.new()
        vs = [bm.verts.new(tuple(map(float, v))) for v in e.verts]
        for f in e.faces:
            try:
                bm.faces.new([vs[i] for i in f])
            except ValueError:
                pass
        for co, no in (((x0, 0, 0), (-1, 0, 0)), ((x1, 0, 0), (1, 0, 0)), ((0, y0, 0), (0, -1, 0)), ((0, y1, 0), (0, 1, 0))):
            geom = bm.verts[:] + bm.edges[:] + bm.faces[:]
            res = bmesh.ops.bisect_plane(bm, geom=geom, dist=1e-4, plane_co=co, plane_no=no, clear_outer=True)
            del res
        if not bm.faces:
            bm.free()
            continue
        # cut into blocks of about 9 m along and across, so its slopes read in two tones of stone
        # as TritoMoor draws a rock mound
        lo, hi = e.lo, e.hi
        for axis, (a0, a1) in ((0, (lo[0], hi[0])), (1, (lo[1], hi[1]))):
            k = math.floor(a0 / 9.0) + 1
            while k * 9.0 < a1:
                co = [0.0, 0.0, 0.0]
                no = [0.0, 0.0, 0.0]
                co[axis], no[axis] = k * 9.0, 1.0
                geom = bm.verts[:] + bm.edges[:] + bm.faces[:]
                bmesh.ops.bisect_plane(bm, geom=geom, dist=1e-4, plane_co=co, plane_no=no)
                k += 1
        me = bpy.data.meshes.new("ground_" + e.guid)
        bm.to_mesh(me)
        bm.free()
        for m in ("armour_a", "armour_b", "armour_top"):
            me.materials.append(M.get(m))
        for p in me.polygons:
            c = p.center
            if abs(p.normal.z) > 0.92 and c.z > 0.8:
                p.material_index = 2                        # the crest, lighter
            else:
                p.material_index = int((math.floor(c.x / 9.0) + math.floor(c.y / 9.0)) % 2)
        o = bpy.data.objects.new("ground_model", me)
        bpy.context.scene.collection.objects.link(o)
        out.append(o)
    return out


def ground_level(ground: list[Element], x: float, y: float, default: float) -> float:
    """The top of the model's ground at a point (the highest of its faces over it), or ``default``."""
    best = None
    for e in ground:
        if not (e.lo[0] <= x <= e.hi[0] and e.lo[1] <= y <= e.hi[1]):
            continue
        tri = e.verts[e.faces]                                  # (m, 3, 3)
        a, b, c = tri[:, 0], tri[:, 1], tri[:, 2]
        d = (b[:, 1] - c[:, 1]) * (a[:, 0] - c[:, 0]) + (c[:, 0] - b[:, 0]) * (a[:, 1] - c[:, 1])
        ok = np.abs(d) > 1e-9
        d = np.where(ok, d, 1.0)
        w1 = ((b[:, 1] - c[:, 1]) * (x - c[:, 0]) + (c[:, 0] - b[:, 0]) * (y - c[:, 1])) / d
        w2 = ((c[:, 1] - a[:, 1]) * (x - c[:, 0]) + (a[:, 0] - c[:, 0]) * (y - c[:, 1])) / d
        w3 = 1 - w1 - w2
        hit = ok & (w1 >= -1e-6) & (w2 >= -1e-6) & (w3 >= -1e-6)
        if hit.any():
            z = float(np.max((w1 * a[:, 2] + w2 * b[:, 2] + w3 * c[:, 2])[hit]))
            best = z if best is None else max(best, z)
    return default if best is None else best


# ---- the model, stage by stage ------------------------------------------------------------

def _remove(obj, a: int, b: int, tl: Timeline) -> None:
    """Broken out: there from the start, it sinks to nothing between a and b, then is gone."""
    obj.scale = (1, 1, 1)
    obj.keyframe_insert("scale", frame=a)
    obj.scale = (1, 1, 0.02)
    obj.keyframe_insert("scale", frame=b)
    S._visible(obj, None, b + 1, tl.frames)


def _drive(obj, e: Element, a: int, b: int, tl: Timeline) -> None:
    """A pile driven in: it stands its full length above its place, and goes down into it."""
    length = float(e.hi[2] - e.lo[2])
    rise = min(length, 18.0)
    z = obj.location[2]
    obj.location = (obj.location[0], obj.location[1], z + rise)
    obj.keyframe_insert("location", frame=a)
    obj.location = (obj.location[0], obj.location[1], z)
    obj.keyframe_insert("location", frame=b)
    S._visible(obj, a, None, tl.frames)


def _lower(obj, a: int, b: int, tl: Timeline, drop: float = 4.0) -> None:
    """Set by the crane: it comes down the last few metres into its place."""
    x, y, z = obj.location
    obj.location = (x, y, z + drop)
    obj.keyframe_insert("location", frame=a)
    obj.location = (x, y, z)
    obj.keyframe_insert("location", frame=b)
    S._visible(obj, a, None, tl.frames)


def _jacket(e: Element, a: int, b: int, tl: Timeline, sea: float) -> None:
    """A pile repair: a concrete jacket round the pile through the splash zone, cast in a form."""
    lo, hi = e.lo, e.hi
    top = float(hi[2]) - 0.15
    bot = max(float(lo[2]), sea - 1.5)
    if top - bot < 0.5:
        return
    pad = 0.12
    jacket = S._box("jacket_" + e.guid, (lo[0] - pad, lo[1] - pad, bot), (hi[0] + pad, hi[1] + pad, top),
                    M.get("concrete_fresh"))
    form = S._box("jacketform_" + e.guid, (lo[0] - pad - 0.05, lo[1] - pad - 0.05, bot),
                  (hi[0] + pad + 0.05, hi[1] + pad + 0.05, top), M.get("formwork"))
    mid = (a + b) // 2
    S._visible(form, a, mid + 2, tl.frames)
    S._visible(jacket, mid, None, tl.frames)


def build_model(elements: list[Element], tl: Timeline, sea: float) -> dict[str, Any]:
    objs = {}
    for e in elements:
        if e.how == "ground":
            continue
        lo, hi = e.lo, e.hi
        base = np.array([(lo[0] + hi[0]) / 2, (lo[1] + hi[1]) / 2, lo[2]], dtype=np.float32)
        mat = M.get("concrete_old") if e.how in ("remove", "repair") else (
            M.get("rock") if e.how == "fill" and float(hi[2]) < sea + 0.3 else
            M.get("gravel") if e.how == "fill" else M.for_element(e.kind))
        if e.how == "fit" and "IFCBUILDINGELEMENTPROXY" in e.kind:
            mat = M.get("steel")
        obj = S._mesh("el_" + e.guid, e.verts - base, e.faces, mat)
        obj.location = tuple(map(float, base))
        objs[e.guid] = obj
        if e.guid in tl.removed:
            a, b = tl.removed[e.guid]
            _remove(obj, a, b, tl)
            continue
        a, b, how = tl.appear.get(e.guid, (0, 0, "exist"))
        if how in ("exist", "repair"):
            if ("repair:" + e.guid) in tl.removed:
                ra, rb = tl.removed["repair:" + e.guid]
                _jacket(e, ra, rb, tl, sea)
            continue
        if how == "grow":
            a = S._cast(e, obj, a, b, tl)
            S._visible(obj, a, None, tl.frames)
        elif how == "drive":
            _drive(obj, e, a, b, tl)
        elif how == "lift":
            _lower(obj, a, b, tl)
        else:
            obj.scale = (0.9, 0.9, 0.9)
            obj.keyframe_insert("scale", frame=a)
            obj.scale = (1, 1, 1)
            obj.keyframe_insert("scale", frame=b)
            S._visible(obj, a, None, tl.frames)
    return objs


# ---- plant ------------------------------------------------------------------------------

def land_line(built: list[Element], ground: list[Element], sea: float) -> tuple[float, float, int]:
    """Where plant works from: the land side of the structure (where the model's ground is
    above the sea), as (x of the working line, its level, which side: -1 west / +1 east).
    The structure's long axis is taken as y."""
    fp = footprint(built)
    x0, y0, x1, y1 = fp
    ym = (y0 + y1) / 2
    best = None
    for side, x in ((-1, x0 + 6.0), (1, x1 - 6.0)):
        z = ground_level(ground, x, ym, sea - 5.0)
        if best is None or z > best[1]:
            best = (side, z, x)
    side, z, x = best
    return x, max(z, sea + 0.8), side


def build_plant(elements: list[Element], tl: Timeline, line: tuple[float, float, int], objs: dict,
                rng: random.Random, sea: float) -> list[L.Machine]:
    """All plant works from the land at the root and then from the new deck, never from the
    breakwater: the structure is built end-on, bay by bay (see sequence.plan_staged), and for
    each bay the plant stands behind it, on the bay finished before it (or the land at the root
    for the first). The crawler crane lifts, breaks out and drives the new piles with a hammer on
    its hook, from the deck's sea-side lane; the excavator, pump, mixer and flatbed keep to its
    land-side lane. A work boat does the pile repairs from the water. Returns the machines' ways
    (for keeping people clear)."""
    import bpy
    by = {e.guid: e for e in elements}
    machines: list[L.Machine] = []
    built = [e for e in elements if e.how != "ground"]
    ground = [e for e in elements if e.how == "ground"]
    lx, lz, side = line
    out = -side
    fp = footprint(built)
    y_lo, y_hi = float(min(e.lo[1] for e in built)), float(max(e.hi[1] for e in built))
    deck = [e for e in built if e.how in ("cast", "lift") and e.hi[2] > sea + 1.0]
    dx0 = float(min(e.lo[0] for e in deck)) if deck else fp[0]
    dx1 = float(max(e.hi[0] for e in deck)) if deck else fp[2]
    xm = (dx0 + dx1) / 2
    sea_lane = (xm + 2.0, dx1 - 4.0) if out > 0 else (dx0 + 4.0, xm - 2.0)
    land_x = (dx0 + xm) / 2 if out > 0 else (xm + dx1) / 2
    land = bpy.data.objects.get("land")

    def surface(x: float, y: float) -> float:
        """What plant stands on there: the new deck's top, the model's ground, or the land."""
        z = ground_level(ground, x, y, sea - 50.0)
        for e in deck:
            if e.lo[0] <= x <= e.hi[0] and e.lo[1] <= y <= e.hi[1]:
                z = max(z, float(e.hi[2]))
        if land is not None:
            hit, loc, *_ = land.ray_cast((x, y, 200.0), (0.0, 0.0, -1.0))
            if hit:
                z = max(z, float(loc.z))
        return z if z > sea - 49.0 else sea + 2.5

    # the bays, from the steps' captions ("Bay i of N")
    def bay(st) -> tuple[int, int]:
        lab = st.storey
        if lab.startswith("Bay "):
            i, n = lab[4:].split(" \u00b7 ")[0].split(" of ")
            return int(i) - 1, int(n)
        return 0, 1

    def stand(st) -> tuple[float, float]:
        """The y range plant stands in for a step: the last 20 m before its bay."""
        i, n = bay(st)
        start = y_lo + (y_hi - y_lo) * i / n
        return start - 22.0, start - 5.0

    def front(step, f: int) -> tuple[float, float, float] | None:
        """The element being worked on in a step at frame f: (x, y, top)."""
        cur = None
        for g in step.guids:
            if g in tl.removed:
                a, b = tl.removed[g]
            elif g in tl.appear:
                a, b, _ = tl.appear[g]
            elif ("repair:" + g) in tl.removed:
                a, b = tl.removed["repair:" + g]
            else:
                continue
            if a <= f:
                cur = by[g]
        if cur is None:
            return None
        c = cur.centre
        return float(c[0]), float(c[1]), float(cur.hi[2])

    def park(obj, st, x: float, y: float, hdg: float, kind: str, r: float):
        z = surface(x, y)
        keys = [(st.start, x, y, hdg, z), (st.end, x, y, hdg, z)]
        S._visible(obj, st.start, st.end, tl.frames)
        S._apply_keys(obj, keys)
        machines.append(L.Machine(kind, r, keys))

    # --- the crawler crane: in the sea-side lane behind the bay, slewing to each lift
    cr_steps = [st for st in tl.steps if "crawler_crane" in st.plant]
    if cr_steps:
        s, e = cr_steps[0].start, cr_steps[-1].end
        real = E._asset("crawler_crane", 40.0)
        hammer = E._build("pile_hammer", [("cyl", "dark_metal", (0, 0, 0), (1.1, 1.1, 5.0), 0),
                                           ("box", "drum_orange", (0, 0, 2.2), (1.4, 1.4, 0.6), 0)])
        hammer.location = (0, 0, -500)
        hammer.keyframe_insert("location", frame=0)
        piling = [st for st in cr_steps if st.how == "drive"]
        line_obj = E._build("crawler_line", [("cyl8", "dark_metal", (0, 0, -0.5), (0.04, 0.04, 1.0), 0)])
        block = E._build("crawler_block", [("box", "drum_orange", (0, 0, -0.4), (0.6, 0.4, 0.8), 0),
                                           ("cyl", "dark_metal", (0, 0, -1.0), (0.18, 0.18, 0.4), 0)])
        if real is not None:
            tip = _tip(real)
            reach, tip_h, parts = max(8.0, tip[0]), tip[1], None
            body = real
        else:
            boom_len = 42.0
            base, upper, boom, _b, _l = crawler_crane(boom_len)
            for o in (_b, _l):
                bpy.data.objects.remove(o)
            reach, tip_h, parts = boom_len * 0.8, 0.0, (upper, boom)
            body = base
        print(f"  crawler crane: reach {reach:.1f} m, from the root and the new deck")
        for o in (body, line_obj, block):
            S._visible(o, s, e, tl.frames)
        keys, prev_h, last, pos = [], None, None, None
        cur = cr_steps[0]
        for f in range(s, e + 1, 3):
            cur = next((t for t in cr_steps if t.start <= f < t.end), cur)
            y0, y1 = stand(cur)
            tgt = front(cur, f) if cur.start <= f < cur.end else None
            tgt = tgt or last or (xm, y1 + 15.0, sea + 3.0)
            last = tgt

            def err(px, py):
                d = math.hypot(tgt[0] - px, tgt[1] - py)
                return abs(d - reach) if real is not None else max(0.0, d - reach)

            ok = pos is not None and y0 <= pos[1] <= y1 and err(*pos) < 2.5
            if not ok:
                best = None
                for px in np.linspace(sea_lane[0], sea_lane[1], 6):
                    for py in np.arange(y0, y1 + 0.1, 2.0):
                        sc = err(px, py) + 0.05 * (abs(py - pos[1]) + abs(px - pos[0]) if pos else 0.0)
                        if best is None or sc < best[0]:
                            best = (sc, float(px), float(py))
                pos = (best[1], best[2])
            cx, cy = pos
            cz = surface(cx, cy)
            dx, dy = tgt[0] - cx, tgt[1] - cy
            h = math.atan2(dy, dx)
            h = h if prev_h is None else L.unwrap(prev_h, h)
            prev_h = h
            if parts is None:
                keys.append((f, cx, cy, h, cz))
                r = reach
                tip_z = cz + tip_h
            else:
                keys.append((f, cx, cy, 0.0, cz))
                upper, boom = parts
                r = min(boom_len * 0.92, max(14.0, math.hypot(dx, dy)))
                luff = math.acos(min(1.0, (r - 1.8) / boom_len))
                upper.rotation_euler = (0, 0, h)
                upper.keyframe_insert("rotation_euler", frame=f)
                boom.rotation_euler = (0, -luff, 0)
                boom.keyframe_insert("rotation_euler", frame=f)
                tip_z = cz + 3.8 + math.sin(luff) * boom_len
            hx, hy = cx + math.cos(h) * r, cy + math.sin(h) * r
            drive_now = any(p.start <= f < p.end for p in piling)
            hook_z = max(tgt[2] + (6.5 if drive_now else 3.5), cz + 2.0)
            block.location = (hx, hy, hook_z + 1.0)
            block.keyframe_insert("location", frame=f)
            hammer.location = (hx, hy, hook_z - 2.0 if drive_now else -500)
            hammer.keyframe_insert("location", frame=f)
            line_obj.location = (hx, hy, tip_z)
            line_obj.scale = (1, 1, max(1.0, tip_z - hook_z - 1.0))
            line_obj.keyframe_insert("location", frame=f)
            line_obj.keyframe_insert("scale", frame=f)
        S._apply_keys(body, keys)
        for o in (block, line_obj, hammer) + (tuple(parts) if parts else ()):
            S._linear(o)
        S._constant_jumps(hammer)
        machines.append(L.Machine("crawler_crane", 5.0, keys))

    # --- the land-side lane: the excavator at the bay's edge, the pump with a mixer behind it,
    # the flatbed further back with the precast
    for st in tl.steps:
        y0, y1 = stand(st)
        if "excavator" in st.plant:
            park(E.excavator(), st, land_x, y1, math.pi / 2, "excavator", 3.5)
        if "concrete_pump" in st.plant:
            park(E.concrete_pump(), st, land_x, y1 - 1.0, math.pi / 2, "concrete_pump", 6.0)
            park(E.mixer_truck(), st, land_x, y1 - 12.0, math.pi / 2, "mixer_truck", 5.0)
        if "flatbed_truck" in st.plant:
            yb = y1 - 9.0 if "excavator" in st.plant else y1 - 4.0
            park(E.flatbed_truck(), st, land_x, yb, math.pi / 2, "flatbed_truck", 7.0)

    # --- work boat at the pile repairs, on the open side of the deck
    for st in tl.steps:
        if "workboat" not in st.plant:
            continue
        boat = workboat()
        S._visible(boat, st.start, st.end, tl.frames)
        xs = [float(by[g].centre[0]) for g in st.guids]
        wx = (max(xs) + 6.0) if out > 0 else (min(xs) - 6.0)
        keys = []
        for f in range(st.start, st.end + 1, 8):
            tgt = front(st, f)
            y = min(y_hi - 4.0, max(y_lo + 4.0, tgt[1] if tgt else y_lo + 10))
            keys.append((f, wx, y, math.pi / 2, sea - 0.4))
        S._apply_keys(boat, keys)
    return machines


# ---- life round the works: boats on the water, lorries on the land -------------------------

def _wake(boat, length: float = 26.0) -> None:
    """A boat's white wake: a V of churned water opening behind it (two thin strips on the
    water, parented to the boat so they follow it)."""
    import bpy
    w = 1.6
    verts = [(-5.0, -w, 0.0), (-5.0, w, 0.0), (-5.0 - length, w + length * 0.2, 0.0), (-5.0 - length, w + length * 0.2 - 2.5, 0.0),
             (-5.0 - length, -w - length * 0.2 + 2.5, 0.0), (-5.0 - length, -w - length * 0.2, 0.0),
             (-5.0 - length * 0.8, 0.9, 0.0), (-5.0 - length * 0.8, -0.9, 0.0)]
    faces = [(0, 1, 3, 2)[::-1], (0, 5, 4, 1)[::-1], (0, 1, 6, 7)]
    me = bpy.data.meshes.new("wake")
    me.from_pydata(verts, [], [(1, 2, 3, 6), (0, 7, 4, 5), (0, 1, 6, 7)])
    me.materials.append(M.get("wake"))
    ob = bpy.data.objects.new("wake", me)
    bpy.context.scene.collection.objects.link(ob)
    ob.parent = boat
    ob.location = (0.0, 0.0, 0.45)


def build_traffic(fp, line: tuple[float, float, int], tl: Timeline, sea: float, rng: random.Random,
                  surface=None) -> list[L.Machine]:
    """A port is never still: work boats and a supply barge cross the open water off the berth
    face, each with its wake, round and round through the film; delivery lorries come down the
    land to the root of the works and go back. Boats keep well off the structure; lorries stay
    on the land, off the deck, so they never meet the crews."""
    x0, y0, x1, y1 = fp
    # out on the open water beyond the breakwater, in the middle distance: on the berth-face side
    # they passed right under the camera and behind the captions
    out = line[2]
    edge = (x1 if out > 0 else x0) + out * 40.0
    frames = tl.frames
    made: list[L.Machine] = []
    near = y0 + 0.45 * (y1 - y0)                         # off the berth face, away from the root's shore
    span = (y1 - near) + 450.0
    for k in range(4):
        boat = workboat()
        if k == 3:
            boat.scale = (2.4, 2.0, 1.0)                    # the supply barge: longer, broader, slower
        off = 20.0 + k * 32.0 + rng.uniform(-6, 6)
        x = edge + out * off
        speed = (0.9 if k == 3 else 1.6 + 0.3 * k) * (span / max(1, frames))
        heading = 1 if k % 2 == 0 else -1
        start = rng.uniform(0, span)
        keys = []
        step = max(1, frames // 60)
        for f in range(1, frames + step, step):
            d = (start + speed * f * 6.0) % span            # six passes or so a film
            y = (near + d) if heading > 0 else (y1 + 450.0 - d)
            keys.append((f, x, y, math.pi / 2 if heading > 0 else -math.pi / 2, sea - 0.4))
        S._apply_keys(boat, keys)
        # the jump back to the start is a cut, not a dash across the frame
        for fc in S._curves(boat):
            if fc.data_path in ("location", "rotation_euler"):
                pts = fc.keyframe_points
                for i in range(len(pts) - 1):
                    if abs(pts[i + 1].co[1] - pts[i].co[1]) > span / 2:
                        pts[i].interpolation = "CONSTANT"
        _wake(boat, 30.0 if k == 3 else 24.0)
    # lorries: from the land behind the root to the root of the works, and back
    lx = (x0 + x1) / 2
    root = y0 if abs(line[1]) >= 0 else y0
    for k in range(2):
        truck = E.flatbed_truck() if k == 0 else E.mixer_truck()
        keys = []
        period = max(48, frames // 9)
        for f in range(1, frames + 1, max(1, period // 8)):
            t = ((f + k * period / 2) % period) / period          # 0..1: in, wait, out
            reach = min(1.0, t * 2.4) if t < 0.5 else max(0.0, 1.0 - (t - 0.5) * 2.4)
            y = root - 160.0 + reach * 145.0
            x = lx + (6.0 if k else -6.0)
            z = surface(x, y) if surface else sea + 2.5
            keys.append((f, x, y, math.pi / 2 if t < 0.5 else -math.pi / 2, z))
        S._apply_keys(truck, keys)
        made.append(L.Machine("lorry", 7.0, keys))
    return made


def build_closeups(people: list, tl: Timeline, side: int, sea: float, every: float = 12.0,
                   hold: float = 3.0, fps: int = 24) -> list[tuple[int, int, str]]:
    """Close-ups of the crew at work: every ``every`` seconds of film, ``hold`` seconds from a
    still camera (it never moves: a camera that travels made the site seem to turn) about 50 m
    off where the crew is working through that whole hold, looking down at them, so people,
    their gear and the plant beside them read. A close-up is only cut in when the camera really
    sees them: from a few places round the water side, the one is taken that sees most of the
    crew (a ray to each person's chest, the person inside the picture and above the captions)
    with nothing tall in front (the crane's cab or boom, a pile of stone) anywhere in the view.
    When no place sees at least two people, the film stays on the wide shot. Returns the cuts
    (first frame, last frame, camera name); the wide camera has the rest."""
    import bpy
    from mathutils import Vector
    sc = bpy.context.scene
    cuts: list[tuple[int, int, str]] = []
    period, length = int(every * fps), int(hold * fps)
    out = -side                                             # the water side
    curves = {w.name: [fc for fc in S._curves(w) if fc.data_path == "location"] for w in people}
    # (across, along, up) from the crew: straight off the water side, and swung either way
    spots = [(36.0, 26.0, 20.0), (40.0, 0.0, 20.0), (36.0, -26.0, 20.0),
             (24.0, 36.0, 22.0), (24.0, -36.0, 22.0)]
    f = period
    while f + length < tl.frames - fps:
        # people who stand on the site through the whole hold (one who arrives or leaves half
        # way would pop in or out of a still shot)
        # read off their keys rather than setting the frame each time: setting a frame
        # re-evaluates the whole scene, seconds each with the surroundings in
        seen = []
        for fr in range(f, f + length, 6):
            seen.append({n: v for n, v in ((w.name, _at(w, fr, curves)) for w in people)
                         if v.z > -100})
        names = set.intersection(*(set(x) for x in seen))
        # ... and stand still in one place through it
        names = {n for n in names if all((x[n] - seen[0][n]).length < 0.3 for x in seen)}
        sc.frame_set(f + length // 2)
        here = [seen[0][n] for n in names]
        if here:
            # the biggest group: people working far from the rest are left out of the aim
            mx = sorted(v.x for v in here)[len(here) // 2]
            my = sorted(v.y for v in here)[len(here) // 2]
            here = [v for v in here if abs(v.x - mx) < 30 and abs(v.y - my) < 30]
        best = None
        if len(here) >= 2:
            cx = sum(v.x for v in here) / len(here)
            cy = sum(v.y for v in here) / len(here)
            cz = sum(v.z for v in here) / len(here)
            target = Vector((cx, cy, cz + 1.0))
            dg = bpy.context.evaluated_depsgraph_get()
            tx, ty = 18.0 / 35.0, 18.0 / 35.0 * 9 / 16    # lens 35 on a 36 mm, 16:9 frame
            for (ac, al, up) in spots:
                eye = Vector((cx + out * ac, cy + al, max(cz, sea) + up))
                fwd = (target - eye).normalized()
                right = fwd.cross(Vector((0, 0, 1))).normalized()
                upv = right.cross(fwd)
                d = (target - eye).length

                def framed(v):
                    # inside the picture and above the caption band and credits (bottom 25%)
                    r = v - eye
                    z = r.dot(fwd)
                    if z <= 1:
                        return False
                    x, y = r.dot(right) / z / tx, r.dot(upv) / z / ty
                    return abs(x) < 0.88 and -0.48 < y < 0.88

                n_seen = sum(1 for v in here if framed(v + Vector((0, 0, 1.0)))
                             and _clear(sc, dg, eye, v + Vector((0, 0, 1.3)), 1.5))
                # anything tall standing in front of the work anywhere in the picture (a crane's
                # cab, its boom, a stone pile): a ray across the frame that stops well short of
                # the work, above the deck
                blocked = 0
                for i in (-0.8, -0.4, 0.0, 0.4, 0.8):
                    for j in (-0.4, 0.0, 0.4, 0.8):
                        dirn = (fwd + right * (i * tx) + upv * (j * ty)).normalized()
                        hit, loc, *_ = sc.ray_cast(dg, eye, dirn, distance=d * 1.5)
                        if hit and (loc - eye).length < d * 0.85 and loc.z > cz + 2.5:
                            blocked += 1
                score = n_seen * 10 - blocked * 8
                if os.environ.get("SITETWIN_DEBUG_CUTS"):
                    print(f"  cut {f}: {len(here)} steady, spot {ac:.0f}/{al:.0f}: seen {n_seen}, blocked {blocked}")
                if n_seen >= 2 and blocked <= 1 and (best is None or score > best[0]):
                    best = (score, eye, target)
        if os.environ.get("SITETWIN_DEBUG_CUTS") and len(here) < 2:
            print(f"  cut {f}: {len(names)} on site through it, {len(here)} together")
        if best:
            cam_data = bpy.data.cameras.new(f"closeup_{f}")
            cam_data.lens = 35
            cam_data.clip_end = 20000
            cam = bpy.data.objects.new(f"closeup_{f}", cam_data)
            sc.collection.objects.link(cam)
            cam.location = best[1]
            aim = bpy.data.objects.new(f"closeup_target_{f}", None)
            sc.collection.objects.link(aim)
            aim.location = best[2]
            c = cam.constraints.new("TRACK_TO")
            c.target = aim
            c.track_axis = "TRACK_NEGATIVE_Z"
            c.up_axis = "UP_Y"
            cuts.append((f, f + length - 1, cam.name))
        f += period
    sc.frame_set(1)
    print(f"  close-ups: {len(cuts)} cut in")
    return cuts


def _at(obj, frame: int, curves: dict):
    """Where a person (an unparented object keyed on its location) stands at a frame."""
    from mathutils import Vector
    v = Vector(obj.location)
    for fc in curves.get(obj.name, []):
        v[fc.array_index] = fc.evaluate(frame)
    if obj.parent is not None:
        return obj.parent.matrix_world @ v
    return v


def _clear(sc, dg, eye, point, slack: float) -> bool:
    """True when nothing stands between the eye and a point more than ``slack`` metres short of
    it (the person's own body, or the deck right at the target, is fine)."""
    d = point - eye
    dist = d.length
    hit, loc, *_ = sc.ray_cast(dg, eye, d.normalized(), distance=dist)
    return not hit or (loc - eye).length > dist - slack


def _tip(root) -> tuple[float, float]:
    """A real crane model's boom tip, as (forward distance, height) from its origin: the
    furthest-forward point of its top fifth."""
    pts = []
    for c in root.children:
        if c.type == "MESH":
            for v in c.data.vertices:
                pts.append((v.co.x, v.co.z))
    if not pts:
        return 30.0, 35.0
    top = max(z for _, z in pts)
    high = [(x, z) for x, z in pts if z > top * 0.8]
    x, z = max(high)
    return float(x), float(z)


# ---- people -----------------------------------------------------------------------------

def build_crews(elements: list[Element], tl: Timeline, line: tuple[float, float, int],
                machines: list[L.Machine], rng: random.Random) -> list:
    """Each stage's crew where its work is: on what is already built round the element being
    worked on (never on the water, never on the breakwater), clear of the machines."""
    by = {e.guid: e for e in elements}
    lx, lz, side = line
    pool = max((st.crew for st in tl.steps), default=0)
    people = [E.worker("hivis" if k % 3 else "hivis_yellow", seed=k) for k in range(pool)]
    for w in people:
        w.location = (0, 0, -500)
        w.keyframe_insert("location", frame=0)

    def standing(g: str, f: int) -> bool:
        if g in tl.removed:
            return f < tl.removed[g][0]
        a, b, how = tl.appear.get(g, (0, 0, "exist"))
        return how in ("exist", "repair") or b <= f

    # a surface a person can be on: a slab, shell or beam of some size, not a lone pile cap out
    # in the water with no way to it
    flat = [e for e in elements if e.how not in ("ground", "fill") and (e.hi[0] - e.lo[0]) > 1.0
            and (e.hi[1] - e.lo[1]) > 1.0 and (e.hi[2] - e.lo[2]) < 2.6 and e.hi[2] > 1.0
            and (e.hi[0] - e.lo[0]) * (e.hi[1] - e.lo[1]) >= 6.0]

    kept: dict[int, tuple] = {}                             # person -> (spot, surface guid)
    facing: dict[int, tuple] = {}                           # person -> (spot, heading)
    for st in tl.steps:
        chunk = max(12, (st.end - st.start) // 4)
        for f0 in range(st.start, st.end, chunk):
            f1 = min(st.end, f0 + chunk)
            mid = (f0 + f1) // 2
            work = None
            for g in st.guids:
                a = tl.removed.get(g, tl.removed.get("repair:" + g, tl.appear.get(g, (0, 0))[:2]))[0]
                if a <= mid:
                    work = by[g]
            cy = float(work.centre[1]) if work is not None else float(np.mean([by[g].centre[1] for g in st.guids]))
            # surfaces to stand on near the work: built tops within 10 m of it, then the land
            ok = [e for e in flat if standing(e.guid, f0) and standing(e.guid, f1)
                  and not (work is not None and e.guid == work.guid)]
            tops = [e for e in ok if abs(float(e.centre[1]) - cy) < 10.0]
            if not tops:                                    # nothing near yet: the nearest built
                tops = sorted(ok, key=lambda e: abs(float(e.centre[1]) - cy))[:6]
            spots = []
            for k in range(len(people)):
                if k >= st.crew:
                    break
                # a person stays where they stand while that place is still by the work and
                # clear of the machines: people who jump about every half second read as a flicker
                was = kept.get(k)
                if was is not None and abs(was[0][1] - cy) < 25.0 and any(e.guid == was[1] for e in ok) \
                        and L.clear_spot(was[0], f0, f1, machines, gap=2.0) \
                        and all(math.dist(was[0][:2], q[:2]) > 1.0 for q in spots):
                    spots.append(was[0])
                    continue
                kept.pop(k, None)
                for _ in range(20):
                    # never on the breakwater: only on what is built (the plant is on barges)
                    if not tops:
                        break
                    e = rng.choice(tops)
                    x = rng.uniform(float(e.lo[0]) + 0.4, float(e.hi[0]) - 0.4)
                    y = rng.uniform(float(e.lo[1]) + 0.4, float(e.hi[1]) - 0.4)
                    p = (x, y, float(e.hi[2]))
                    if L.clear_spot(p, f0, f1, machines, gap=2.0) and all(math.dist(p[:2], q[:2]) > 1.0 for q in spots):
                        spots.append(p)
                        kept[k] = (p, e.guid)
                        break
            for k, w in enumerate(people):
                if k < len(spots):
                    if facing.get(k, (None,))[0] != spots[k]:
                        facing[k] = (spots[k], rng.uniform(-math.pi, math.pi))
                    w.location = spots[k]
                    w.rotation_euler = (0, 0, facing[k][1])
                    w.keyframe_insert("location", frame=f0)
                    w.keyframe_insert("rotation_euler", frame=f0)
                    w.keyframe_insert("location", frame=max(f0 + 1, f1 - 1))
                else:
                    w.location = (0, 0, -500)
                    w.keyframe_insert("location", frame=f0)
    for w in people:
        w.location = (0, 0, -500)
        w.keyframe_insert("location", frame=tl.build_end)
        S._constant_jumps(w)
    return people


# ---- camera ---------------------------------------------------------------------------------

def build_camera(fp, top: float, tl: Timeline, side: int, sea: float):
    """A camera held still, as a time-lapse camera on a mast would be: out on the open water off
    the berth face, toward the head, looking back across all of it to its root and the shore
    behind, so the whole structure is in the picture and the land fills what is behind it."""
    import bpy
    x0, y0, x1, y1 = fp
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    length = max(x1 - x0, y1 - y0)
    target = bpy.data.objects.new("cam_target", None)
    bpy.context.scene.collection.objects.link(target)
    target.location = (cx, cy - length * 0.25, sea + 1.0)
    cam_data = bpy.data.cameras.new("camera")
    cam_data.lens = 33                                      # close enough that the crews and lorries read
    cam_data.clip_end = 20000
    cam = bpy.data.objects.new("camera", cam_data)
    bpy.context.scene.collection.objects.link(cam)
    open_x = x1 if side < 0 else x0                         # the water side
    cam.location = (open_x - side * length * 0.7, y1 + length * 0.55, sea + length * 0.5)
    c = cam.constraints.new("TRACK_TO")
    c.target = target
    c.track_axis = "TRACK_NEGATIVE_Z"
    c.up_axis = "UP_Y"
    bpy.context.scene.camera = cam
    return cam


#: the crest width of the breakwater the works lie against (TritoMoor's default is 12 m)
BW_WIDTH = 10.0


# ---- the whole scene --------------------------------------------------------------------------

def build(elements: list[Element], tl: Timeline, env_folder: Path, manifest: dict[str, Any],
          opts: "S.Options", out_dir: Path, sea: float = 0.0) -> dict[str, Any]:
    import bpy
    bpy.ops.wm.read_factory_settings(use_empty=True)
    M.reset()
    M.SEA_Z = sea - 0.12                                  # the water's surface (build_water): waterlines on stone and piles
    E._library.clear()
    rng = random.Random(7)

    ground = [e for e in elements if e.how == "ground"]
    built = [e for e in elements if e.how != "ground"]
    fp = footprint(built)
    top = float(max(e.hi[2] for e in built))
    keep_out = (fp[0] - 1.5, fp[1] - 1.5, fp[2] + 1.5, fp[3] + 1.5)
    g = S.Ground(manifest, env_folder, keep_out)
    before_env = set(bpy.data.objects)
    has_google = bool(manifest.get("google")) and not manifest.get("modelled")
    got = None
    around = None
    if manifest.get("modelled"):
        from . import surroundings
        # the breakwater beside the deck is the land the photograph shows there, drawn as a rock
        # mound (surroundings.heights); the model's own ground (the sea bed and slopes under the
        # deck, mostly under water) is kept only inside the works
        # the land runs right up to the deck's edges (under them), so no gap shows between them
        # (on the land side only: the model's ground lies there)
        west = bool(ground) and float(np.mean([e.centre[0] for e in ground])) < (fp[0] + fp[2]) / 2
        tuck = (fp[0] + 2.0, fp[2]) if west else (fp[0], fp[2] - 2.0)
        around = surroundings.build(manifest, env_folder, sea, (tuck[0], tuck[1], fp[1], fp[3]))
        around.pop("ground", None)
        # the breakwater the works lie against, as TritoMoor draws it: a rock mound along the
        # deck's land side from the shore, turning round the deck's head and ending in a round
        # head off the corner of the berth face
        bx = fp[0] - (BW_WIDTH / 2 + 1.0) if west else fp[2] + (BW_WIDTH / 2 + 1.0)
        yh = fp[3] + BW_WIDTH / 2 + 2.0
        xe = fp[2] - 8.0 if west else fp[0] + 8.0
        around["breakwater_blocks"] = surroundings.rock_mound(
            [(bx, fp[1] - 15.0), (bx, yh), (xe, yh)], BW_WIDTH, sea + surroundings.BREAKWATER_CREST,
            sea - surroundings.BED, free=(False, True))
        reach_ = BW_WIDTH / 2 + 1.5 * (surroundings.BREAKWATER_CREST + surroundings.BED)
        around["breakwater_box"] = (min(bx, xe) - reach_, fp[1], max(bx, xe) + reach_, yh + reach_)
        print("  modelled surroundings:", around)
    elif has_google:
        # the shore's own streets stay as Google has them: nothing is rebuilt near a site at sea
        quiet = {k: v for k, v in manifest.items() if k != "osm"}
        got = S.build_google(g, quiet, env_folder, keep_out, None, None, flat=0.0, cut_above=0.6)
        manifest.update({k: v for k, v in quiet.items() if k.startswith("_")})
        manifest.pop("_street", None)
    if around is not None:
        pass
    elif got:
        S.build_base(g, min(-3.0, got[1] - 3.0), float(manifest["google"].get("horizon", g.radius)))
    else:
        S.build_terrain(g, manifest, env_folder)
    if manifest.get("survey"):
        # the drone survey in place of the surroundings it covers (its water cut away: the sea
        # below shows through)
        from . import survey as SV
        SV.add_to_scene(manifest, keep_out, [o for o in bpy.data.objects if o not in before_env], sea=sea)
    # under Google's sea everywhere: it shows where the old deck was cut out and through any
    # hole in Google's mesh, so the sea never shows white
    reach = (25000.0 if around is not None else
             float((manifest.get("google") or {}).get("horizon", g.radius)) if got else 60.0)
    build_water((-reach, -reach, reach, reach) if (got or around is not None) else
                (keep_out[0] - 40, keep_out[1] - 40, keep_out[2] + 40, keep_out[3] + 40), sea - 0.12,
                clear=around is not None)
    build_ground(ground, keep_out)
    objs = build_model(elements, tl, sea)
    line = land_line(built, ground, sea)
    machines = build_plant(elements, tl, line, objs, rng, sea)
    if around is not None:
        land = bpy.data.objects.get("land")

        def on_land(x: float, y: float) -> float:
            if land is not None:
                hit, loc, *_ = land.ray_cast((x, y, 300.0), (0.0, 0.0, -1.0))
                if hit:
                    return float(loc.z)
            return sea + 2.5
        machines += build_traffic(fp, line, tl, sea, rng, on_land)
    people = build_crews(elements, tl, line, machines, rng)
    clashes = S.check_clearance(people, machines, tl.frames)
    if around is not None:
        # one steady late-morning light (SITETWIN_MARINE_HOUR, solar time): the camera looks back
        # south to the shore; at nine the sun was so low the land sat in blue sky-shade; the sun of
        # midday (south) would shine straight into it off the water; at nine it comes from the
        # east-south-east, from the side, and the light no longer swings through the film
        import datetime as _dt
        when = (opts.when or _dt.datetime.now()).replace(hour=int(opts.hour or os.environ.get("SITETWIN_MARINE_HOUR", "11")), minute=0)
        elev, az = S.build_light(manifest["lat"], manifest["lon"], when, 0, opts.fps)
    else:
        elev, az = S.build_light(manifest["lat"], manifest["lon"], opts.when, tl.frames, opts.fps)
    # the camera takes in the breakwater too, round head and all
    view = fp
    if around is not None and around.get("breakwater_box"):
        b = around["breakwater_box"]
        view = (min(fp[0], b[0]), min(fp[1], b[1]), max(fp[2], b[2]), max(fp[3], b[3]))
    wide = build_camera(view, top, tl, line[2], sea)
    cuts = build_closeups(people, tl, line[2], sea, fps=opts.fps) if opts.closeups and people else []
    if cuts:
        # Blender's own camera switching: a marker at each cut binds the camera from there on
        for a, b, name in cuts:
            m = bpy.context.scene.timeline_markers.new(f"close {a}", frame=a)
            m.camera = bpy.data.objects[name]
            back = bpy.context.scene.timeline_markers.new(f"wide {b + 1}", frame=b + 1)
            back.camera = wide
    S._all_constant_hides()
    S.configure_render(opts, tl.frames, out_dir)
    return {"setting": "marine", "clashes_removed": clashes, "google": got is not None, "modelled": around, "land_line": line,
            "sun": [round(elev, 1), round(az, 1)], "top": top, "footprint": fp,
            "cuts": cuts}
