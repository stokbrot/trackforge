"""Stage 'trace': prepares the scene for the USER to draw the road on the aerial image (collection TF_Trace):

  EdgeLeft    (blue)   the left asphalt edge in driving direction   -> position, exact widths, crossfall
  EdgeRight   (red)    the right asphalt edge, same direction          (DEFAULT: draw these two)
  Centerline  (white)  fallback only: the road's centre line. Created from build/route_hint.json
                       (tf route ...) if it exists, as a rough guide - ignored once both edges are drawn.
  MarkCenter  (yellow) optional: only where the real road HAS a centre line

The centre of the road is calculated as the middle of EdgeLeft/EdgeRight.
Existing curves are never overwritten (unless opts {"reset": true})."""
import json

import bpy
import numpy as np

from .common import collection, log

SPECS = [("Centerline", (1.0, 1.0, 1.0, 1)), ("EdgeLeft", (0.2, 0.5, 1.0, 1)), ("EdgeRight", (1.0, 0.25, 0.2, 1)),
         ("MarkCenter", (1.0, 0.85, 0.1, 1))]


def _curve(name, pts, color, coll, cyclic=False):
    cd = bpy.data.curves.new(name, "CURVE"); cd.dimensions = "3D"
    sp = cd.splines.new("POLY"); sp.points.add(len(pts) - 1)
    for p, q in zip(sp.points, pts):
        p.co = (q[0], q[1], q[2], 1)
    sp.use_cyclic_u = cyclic
    o = bpy.data.objects.new(name, cd); o.color = color; o.show_in_front = True
    coll.objects.link(o)
    return o


def run(ctx, opts):
    coll = collection("TF_Trace")
    if opts.get("reset"):
        for o in list(coll.objects):
            bpy.data.objects.remove(o)
    have = {o.name.split(".")[0] for o in coll.objects}
    G = ctx.grid("dem")
    made = []
    hint = ctx.build / "route_hint.json"
    if "Centerline" not in have and hint.exists():
        h = json.loads(hint.read_text())
        P = np.array(h["points"], float)
        # thin out to ~1 point per 8 m (easier to edit), keep bends
        keep = [0]
        for i in range(1, len(P) - 1):
            if np.hypot(*(P[i] - P[keep[-1]])) > 8:
                keep.append(i)
        keep.append(len(P) - 1)
        P = P[keep]
        Z = G.sample(P[:, 0], P[:, 1]) + 0.4
        _curve("Centerline", np.c_[P, Z], SPECS[0][1], coll, cyclic=bool(h.get("closed")))
        made.append(f"Centerline from OSM route ({len(P)} points, {h.get('length_m', 0):.0f} m)")
    # placeholders for the optional curves: one point at the start (or the terrain centre)
    if "Centerline" in have or made:
        c = next(o for o in coll.objects if o.name.startswith("Centerline"))
        p0 = c.data.splines[0].points[0].co
        start = (p0[0], p0[1])
    else:
        x0, y0, x1, y1 = G.bounds(); start = ((x0 + x1) / 2, (y0 + y1) / 2)
        if opts.get("start"):
            start = tuple(opts["start"])
    for name, color in SPECS:
        if name in have or any(m.startswith(name) for m in made):
            continue
        if name == "Centerline" and made:
            continue
        z = float(G.sample([start[0]], [start[1]])[0]) + 0.4
        _curve(name, [(start[0], start[1] + {"EdgeLeft": 3, "EdgeRight": -3}.get(name, 0), z)], color, coll)
        made.append(name + " (1 point - draw it)")
    # viewport: top view, orthographic, on the start
    for scr in bpy.data.screens:
        for area in scr.areas:
            if area.type == "VIEW_3D":
                sp = area.spaces.active
                sp.shading.type = "MATERIAL"; sp.shading.color_type = "OBJECT"; sp.clip_end = 30000
                r = sp.region_3d
                r.view_perspective = "ORTHO"; r.view_rotation = (1, 0, 0, 0)
                r.view_location = (start[0], start[1], 0); r.view_distance = 150
    ts = bpy.context.scene.tool_settings
    ts.use_snap = True
    try:
        ts.snap_elements = {"FACE_PROJECT"}
    except TypeError:
        pass
    log("trace curves: " + ", ".join(made or ["all exist already"]))
    return {"made": made, "start": start, "how": "docs/tracing.md"}
